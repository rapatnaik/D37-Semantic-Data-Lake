"""CLI/artifact and notebook acceptance with real Docker, fake HTTP replies."""
from io import BytesIO
from io import StringIO
from contextlib import redirect_stderr, redirect_stdout
import importlib
import json
import os
import ssl
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import URLError


def reply(request, **kwargs):
    payload = json.loads(request.data)
    prompt = json.loads(payload['messages'][-1]['content'])
    phase, context = prompt['phase'], prompt['context']
    if phase == 'investigate':
        content = {'actions': [], 'recommendations': ['Confirm the units with the data owner.']}
    elif phase == 'semantics':
        content_tasks = {cid for cid, task in context.get('content_tasks', {}).items() if task['evidence']}
        content = {'components': [{'component_id': c['component_id'],
            'measured_facts': [], 'documented_claims': [],
            'hypotheses': ['The supplied excerpt is a test document.'] if c['component_id'] in content_tasks else [],
            **({'content_evidence': [1]} if c['component_id'] in content_tasks else {}),
            'column_descriptions': [{'column': name, 'meaning': 'A value in the test dataset.',
                                     'evidence': 'The header and sample values identify this field.'}
                                    for name in context['column_tasks'].get(c['component_id'], {})]}
            for c in context['inventory']['components']]}
    elif phase == 'critique':
        content = {'judgment': 'Coverage is explicitly reported.', 'concerns': [], 'acceptable': True}
    else:
        raise AssertionError('Unexpected model phase: ' + phase)
    return BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(content)}}]}).encode())


class PipelineAcceptance(unittest.TestCase):
    def test_default_progress_is_compact_and_verbose_retains_file_details(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index in range(6):
                (root / f'input_{index}.csv').write_text('id\n1\n2\n')
            compact, detailed = StringIO(), StringIO()
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=reply), redirect_stdout(StringIO()):
                with redirect_stderr(compact):
                    self.assertEqual(cli.main([str(root)]), 0)
                with redirect_stderr(detailed):
                    self.assertEqual(cli.main([str(root), '--fresh', '--verbose']), 0)
            self.assertNotIn('input_0.csv', compact.getvalue())
            self.assertLess(len(compact.getvalue().splitlines()), 20)
            self.assertIn('input_0.csv', detailed.getvalue())
            self.assertIn('table.inspect:', detailed.getvalue())

    def test_certificate_failure_is_short_and_not_retried(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'a.csv').write_text('id\n1\n')
            output, messages = StringIO(), StringIO()
            error = URLError(ssl.SSLCertVerificationError(1, 'CERTIFICATE_VERIFY_FAILED'))
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=error) as http, redirect_stdout(output), redirect_stderr(messages):
                self.assertEqual(cli.main([str(root)]), 1)
            self.assertEqual(http.call_count, 1)
            self.assertEqual(len(output.getvalue().splitlines()), 2)
            self.assertEqual(output.getvalue().count('Report:'), 1)
            self.assertIn('certificate could not be verified', output.getvalue())
            self.assertNotIn('URLError', output.getvalue())
            self.assertNotIn('Finished:', messages.getvalue())

    def test_exhausted_model_timeout_reports_its_phase(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'a.csv').write_text('id\n1\n')
            output = StringIO()
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=TimeoutError('provider timeout')) as http, redirect_stdout(output), redirect_stderr(StringIO()):
                self.assertEqual(cli.main([str(root), '--json', '--model-timeout', '1']), 1)
            result = json.loads(output.getvalue())
            self.assertEqual(result['failed_phase'], 'investigate')
            self.assertEqual(http.call_count, 2)
            self.assertIn('2 attempt(s)', result['errors'][0])
            manifest = json.loads((root / 'analysis/manifest.json').read_text())
            self.assertEqual(manifest['model_requests'], 2)
            self.assertEqual((root / 'a.csv').read_text(), 'id\n1\n')

    def test_transient_timeout_retries_with_visible_progress(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        phases = []
        def timeout_once(request, **kwargs):
            phase = json.loads(json.loads(request.data)['messages'][-1]['content'])['phase']
            phases.append(phase)
            if phase == 'semantics' and phases.count('semantics') == 1:
                raise TimeoutError('synthetic provider timeout')
            return reply(request, **kwargs)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'a.csv').write_text('id\n1\n2\n')
            output, messages = StringIO(), StringIO()
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=timeout_once), redirect_stderr(messages), redirect_stdout(output):
                self.assertEqual(cli.main([str(root), '--json', '--model-timeout', '1']), 0)
            self.assertEqual(json.loads(output.getvalue())['status'], 'complete')
            self.assertEqual(phases, ['investigate', 'semantics', 'semantics', 'critique'])
            self.assertIn('Request timed out (timeout 1s); retrying (1/1)', messages.getvalue())
            self.assertIn('Semantics:', messages.getvalue())
            self.assertIn('Replay:', messages.getvalue())
            manifest = json.loads((root / 'analysis/manifest.json').read_text())
            self.assertEqual(manifest['model_requests'], 4)

    def test_semantic_batches_overlap_and_keep_their_request_numbers(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        overlap = threading.Barrier(2)
        def parallel_reply(request, **kwargs):
            prompt = json.loads(json.loads(request.data)['messages'][-1]['content'])
            if prompt['phase'] == 'semantics':
                overlap.wait(timeout=10)
            return reply(request, **kwargs)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index in range(9):
                (root / f'note_{index}.txt').write_text(f'Document {index}')
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=parallel_reply), redirect_stderr(StringIO()), redirect_stdout(StringIO()):
                self.assertEqual(cli.main([str(root), '--json']), 0)
            logs = [json.loads(p.read_text()) for p in (root / 'analysis/logs').glob('model-*.json')]
            batches = [event for event in logs if event['phase'] == 'semantics']
            self.assertEqual(sorted(event['request_number'] for event in batches), [2, 3])
            self.assertEqual(sorted(len(event['response']['components']) for event in batches), [1, 8])
            self.assertEqual(len(list((root / 'analysis/semantics').glob('*.json'))), 9)

    def test_long_model_wait_emits_a_heartbeat(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        def slow_reply(request, **kwargs):
            phase = json.loads(json.loads(request.data)['messages'][-1]['content'])['phase']
            if phase == 'investigate':
                time.sleep(10.1)
            return reply(request, **kwargs)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'a.csv').write_text('id\n1\n')
            messages = StringIO()
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=slow_reply), redirect_stderr(messages):
                self.assertEqual(cli.main([str(root), '--verbose']), 0)
            self.assertIn('Still working', messages.getvalue())

    def test_generated_cleaning_cannot_publish_unapproved_values(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        def bad_cleaning(request, **kwargs):
            prompt = json.loads(json.loads(request.data)['messages'][-1]['content'])
            if prompt['phase'] not in {'investigate', 'repair'}:
                return reply(request, **kwargs)
            component = prompt['context']['inventory']['components'][0]
            content = {'actions': [{'python': "import pandas as pd\nfrom pathlib import Path\nframe=pd.read_csv(next(Path('/inputs').iterdir()),dtype='string',keep_default_na=False)\nframe.loc[0,'value']='999'\nframe.to_parquet('/outputs/cleaned.parquet',index=False)",
                'question': 'Write a lossless normalized copy', 'input_ids': component['source_ids'],
                'parameters': {'seed': 7, 'cleaning': {'component_id': component['component_id'],
                    'operations': [], 'output': 'cleaned.parquet'}},
                'expected_outputs': ['application/vnd.apache.parquet'], 'evidence': []}], 'recommendations': []}
            return BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(content)}}]}).encode())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = 'id,value\n001,4\n002,8\n'
            (root / 'a.csv').write_text(original)
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=bad_cleaning):
                self.assertNotEqual(cli.main([str(root)]), 0)
            manifest = json.loads((root / 'analysis/manifest.json').read_text())
            self.assertEqual(manifest['status'], 'partial')
            self.assertTrue(any('validated policy' in error for error in manifest['errors']))
            self.assertEqual(list((root / 'analysis/cleaned').glob('generated-*.parquet')), [])
            self.assertEqual((root / 'a.csv').read_text(), original)
            attempts = [json.loads(p.read_text()) for p in (root / 'analysis/logs').glob('execution-*.json')]
            self.assertEqual(len(attempts), 3)
            self.assertTrue(all(attempt['status'] == 'failed' for attempt in attempts))

    def test_interruption_resumes_saved_model_work_and_request_budget(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        phases = []
        interrupted = False
        def interrupt_once(request, **kwargs):
            nonlocal interrupted
            phase = json.loads(json.loads(request.data)['messages'][-1]['content'])['phase']
            phases.append(phase)
            if phase == 'semantics' and not interrupted:
                interrupted = True
                raise KeyboardInterrupt('synthetic interruption at HTTP boundary')
            return reply(request, **kwargs)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'a.csv').write_text('id\n1\n2\n')
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=interrupt_once):
                self.assertEqual(cli.main([str(root)]), 130)
                pending = json.loads((root / 'analysis/manifest.json').read_text())
                self.assertEqual(pending['status'], 'running')
                self.assertEqual(pending['model_requests'], 2)
                self.assertEqual(cli.main([str(root)]), 0)
            self.assertEqual(phases, ['investigate', 'semantics', 'semantics', 'critique'])
            manifest = json.loads((root / 'analysis/manifest.json').read_text())
            self.assertEqual(manifest['model_requests'], 4)
            self.assertTrue(list((root / 'analysis/history').iterdir()))

    def test_mixed_cli_replay_resume_and_changed_input(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        replay = importlib.import_module('agents.investigator.replay')
        from PIL import Image
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'patients.csv').write_text('id,age\n1,20\n2,\n')
            (root / 'notes.md').write_text('A small study; units have not been documented.')
            Image.new('L', (3, 2), 10).save(root / 'scan.png')
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=reply) as http:
                self.assertEqual(cli.main([str(root)]), 0)
                calls = http.call_count
                analysis = root / 'analysis'
                required = ['pyproject.toml', 'uv.lock', 'notebook.py', 'report.md', 'manifest.json',
                    'inventory.json', 'cleaned', 'metadata', 'semantics', 'results', 'plots',
                    'code', 'evaluation', 'logs', 'history']
                self.assertTrue(all((analysis / name).exists() for name in required))
                manifest = json.loads((analysis / 'manifest.json').read_text())
                self.assertEqual(manifest['status'], 'complete')
                self.assertTrue(json.loads((analysis / 'evaluation/checks.json').read_text())['passed'])
                self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()})
                self.assertEqual(cli.main([str(root)]), 0)
                self.assertEqual(http.call_count, calls)
                comparison = replay.replay(analysis, dataset_root=root, output_root=root / 'replayed')
                self.assertTrue(comparison['passed'], comparison)
                self.assertEqual(http.call_count, calls)
                evaluation = importlib.import_module('agents.investigator.evaluation')
                semantic_path = next((analysis / 'semantics').glob('*.json'))
                original_semantics = semantic_path.read_bytes()
                unsupported = json.loads(original_semantics)
                component_id = unsupported['component_id']
                evidence = next(r for r in manifest['results'] if r['component_id'] == component_id)
                unsupported['measured_facts'] = [{'result_id': evidence['result_id'],
                    'pointer': '/measurements/invented_measurement', 'value': 'unsupported claim'}]
                semantic_path.write_text(json.dumps(unsupported))
                saved = semantic_path.read_bytes()
                audit = evaluation.evaluate(analysis, dataset_root=root)
                self.assertFalse(next(c for c in audit['checks'] if c['check'] == 'semantic_evidence')['passed'])
                self.assertEqual(semantic_path.read_bytes(), saved)
                semantic_path.write_bytes(original_semantics)
                # Compare against an intentionally incorrect saved cleaned table.
                import pandas as pd
                cleaned = next((analysis / 'cleaned').glob('*.parquet'))
                original_cleaned = cleaned.read_bytes()
                frame = pd.read_parquet(cleaned)
                frame.iloc[0, 0] = 'incorrect'
                frame.to_parquet(cleaned, index=False)
                mismatch = replay.replay(analysis, dataset_root=root, output_root=root / 'mismatched-replay')
                self.assertFalse(mismatch['passed'])
                self.assertEqual(pd.read_parquet(cleaned).iloc[0, 0], 'incorrect')
                cleaned.write_bytes(original_cleaned)
                self.assertEqual(http.call_count, calls)
                (root / 'patients.csv').write_text('id,age\n1,20\n2,\n3,30\n')
                self.assertEqual(cli.main([str(root)]), 0)
                self.assertGreater(http.call_count, calls)
                self.assertTrue(list((analysis / 'history').iterdir()))
                inventory = json.loads((analysis / 'inventory.json').read_text())
                self.assertFalse(any(s['relative_path'].startswith('analysis/') for s in inventory['sources']))
                previous_run = json.loads((analysis / 'manifest.json').read_text())['run_id']
                self.assertEqual(cli.main([str(root), '--seconds', '901']), 0)
                self.assertNotEqual(json.loads((analysis / 'manifest.json').read_text())['run_id'], previous_run)
                # Audit corrupted finalized metadata without another model call.
                calls = http.call_count
                metadata_path = next((analysis / 'metadata').glob('*.json'))
                corrupted = json.loads(metadata_path.read_text())
                corrupted['row_count'] = 999
                metadata_path.write_text(json.dumps(corrupted))
                self.assertNotEqual(cli.main([str(root), '--seconds', '901']), 0)
                self.assertEqual(http.call_count, calls)
                self.assertEqual(json.loads(metadata_path.read_text())['row_count'], 999)
                self.assertFalse(json.loads((analysis / 'evaluation/checks.json').read_text())['passed'])

    def test_documented_cleaning_and_generated_analysis_are_replayed(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        import pandas as pd
        def selected_reply(request, **kwargs):
            prompt = json.loads(json.loads(request.data)['messages'][-1]['content'])
            if prompt['phase'] != 'investigate':
                return reply(request, **kwargs)
            context = prompt['context']
            component = next(c for c in context['inventory']['components'] if c['kind'] == 'table')
            evidence_id = next(iter(context['documented_transformations']))
            content = {'actions': [
                {'tool': 'table.transform', 'component_id': component['component_id'], 'parameters': {
                    'operations': [{'operation': 'replace_missing', 'column': 'value', 'values': [-999],
                                    'evidence_id': evidence_id}]}},
                {'python': "import pandas as pd\nfrom pathlib import Path\nsource = next(p for p in Path('/inputs').iterdir() if p.suffix == '.csv')\nframe = pd.read_csv(source, dtype='string', keep_default_na=False)\nframe.loc[frame['value'] == '-999', 'value'] = pd.NA\nframe.to_parquet('/outputs/cleaned.parquet', index=False)\nPath('/outputs/statistic.json').write_text('{\"count\":2}')",
                 'question': 'Save a deterministic analysis statistic', 'input_ids': component['source_ids'],
                 'parameters': {'seed': 7, 'cleaning': {'component_id': component['component_id'],
                     'operations': [{'operation': 'replace_missing', 'column': 'value', 'values': [-999], 'evidence_id': evidence_id}],
                     'output': 'cleaned.parquet'}},
                 'expected_outputs': ['application/json', 'application/vnd.apache.parquet'], 'evidence': []}],
                'recommendations': []}
            return BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(content)}}]}).encode())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = 'id,value\n001,-999\n002,4\n'
            (root / 'a.csv').write_text(original)
            (root / 'dictionary.txt').write_text('D37_MISSING_CODES: {"source":"a.csv","column":"value","values":[-999]}')
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=selected_reply):
                self.assertEqual(cli.main([str(root)]), 0)
            manifest = json.loads((root / 'analysis/manifest.json').read_text())
            job = next(j for j in manifest['jobs'] if j.get('tool') == 'table.transform')
            artifact = next(a for a in job['artifacts'] if a['relative_path'].endswith('.parquet'))
            frame = pd.read_parquet(root / 'analysis' / artifact['relative_path'])
            self.assertEqual(frame['id'].tolist(), ['001', '002'])
            self.assertTrue(pd.isna(frame['value'][0]))
            self.assertEqual(frame['value'][1], '4')
            self.assertEqual(job['result']['measurements']['changes'][0]['changed_count'], 1)
            self.assertEqual((root / 'a.csv').read_text(), original)
            self.assertTrue(any(j['kind'] == 'python' for j in manifest['jobs']))
            generated = next(j for j in manifest['jobs'] if j['kind'] == 'python')
            self.assertEqual(generated['result']['method'], 'generated.python.cleaning')
            cleaned = next(a for a in generated['artifacts'] if a['relative_path'].startswith('cleaned/'))
            self.assertEqual(pd.read_parquet(root / 'analysis' / cleaned['relative_path'])['id'].tolist(), ['001', '002'])

    def test_generated_execution_repairs_stop_after_two(self):
        cli = importlib.import_module('agents.investigator.cli')
        model = importlib.import_module('agents.investigator.model')
        calls = []
        def failure_reply(request, **kwargs):
            prompt = json.loads(json.loads(request.data)['messages'][-1]['content'])
            phase = prompt['phase']
            calls.append(phase)
            if phase in {'investigate', 'repair'}:
                source_id = prompt['context']['inventory']['sources'][0]['source_id']
                content = {'actions': [{'python': 'raise RuntimeError("fixture failure")',
                    'question': 'exercise repair limit', 'input_ids': [source_id],
                    'parameters': {'seed': 0}, 'expected_outputs': ['application/json'], 'evidence': []}],
                    'recommendations': []}
                return BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(content)}}]}).encode())
            return reply(request, **kwargs)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'a.csv').write_text('id\n1\n')
            with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch.object(model, 'urlopen', side_effect=failure_reply):
                self.assertNotEqual(cli.main([str(root)]), 0)
            self.assertEqual(calls.count('repair'), 2)
            manifest = json.loads((root / 'analysis/manifest.json').read_text())
            self.assertNotEqual(manifest['status'], 'complete')


if __name__ == '__main__':
    unittest.main()
