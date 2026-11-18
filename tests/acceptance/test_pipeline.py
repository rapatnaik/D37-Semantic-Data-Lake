"""Acceptance boundaries for d37-agent. No implementation substitutes or xfails.

Run with Python 3.11+: python3 -m unittest discover -s tests/acceptance -v
Docker tests are a separate, explicitly selected suite, never silently skipped.
"""

import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agents.investigator.discovery import discover


ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cli(root, *args, env=None):
    environment = dict(os.environ, PYTHONPATH=str(ROOT))
    environment.pop('NRP_KEY', None)
    environment['D37_CONFIG_FILE'] = str(Path(root) / '.d37-unconfigured-test.json')
    environment.update(env or {})
    return subprocess.run(
        [sys.executable, '-m', 'agents.investigator', *map(str, args)],
        cwd=root, env=environment, capture_output=True, text=True, timeout=60,
    )


class DiscoveryAcceptance(unittest.TestCase):
    def test_analysis_is_excluded_and_sources_are_fingerprinted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'patients.csv'
            source.write_text('id,age\n1,20\n2,\n')
            (root / 'analysis').mkdir()
            (root / 'analysis' / 'old.csv').write_text('not an input')
            inventory = discover(root)
            self.assertEqual([s.relative_path for s in inventory.sources], ['patients.csv'])
            self.assertEqual(inventory.sources[0].sha256, digest(source))


class ToolAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def measure(self, name, content, tool='table.inspect', parameters=None):
        path = self.root / name
        path.write_bytes(content)
        before = path.read_bytes()
        inventory = discover(self.root)
        source = next(s for s in inventory.sources if s.relative_path == name)
        component = next(c for c in inventory.components if source.source_id in c.source_ids)
        tools = importlib.import_module('agents.investigator.tools')
        result = tools.run_tool(
            tool, component=component, sources=[source], parameters=parameters or {},
            context=tools.ExecutionContext(dataset_root=self.root, output_root=self.root / 'analysis'),
        )
        result.validate_references(inventory)
        self.assertEqual(path.read_bytes(), before)
        return result

    def test_csv_measures_missingness_duplicates_and_candidate_keys(self):
        result = self.measure('patients.csv', b'id,age\n1,20\n2,\n2,\n')
        self.assertEqual(result.status, 'complete')
        self.assertEqual(result.measurements['row_count'], 3)
        self.assertEqual(result.measurements['columns']['age']['null_count'], 2)
        self.assertEqual(result.measurements['duplicate_row_count'], 1)
        self.assertNotIn('id', result.measurements['candidate_keys'])
        self.assertEqual((result.coverage.mode, result.coverage.examined), ('full', 3))

    def test_tsv_and_json_record_formats(self):
        fixtures = {
            'values.tsv': b'id\tvalue\n1\t4\n2\t\n',
            'values.json': b'[{"id":1,"value":4},{"id":2,"value":null}]',
            'values.jsonl': b'{"id":1,"value":4}\n{"id":2,"value":null}\n',
        }
        for name, content in fixtures.items():
            with self.subTest(format=name):
                result = self.measure(name, content)
                self.assertEqual(result.status, 'complete')
                self.assertEqual(result.measurements['row_count'], 2)
                self.assertEqual(result.measurements['columns']['value']['null_count'], 1)
                self.assertIn('id', result.measurements['candidate_keys'])

    def test_corrupt_table_is_explicit_failure(self):
        result = self.measure('bad.jsonl', b'{"id":1}\n{broken}\n')
        self.assertEqual(result.status, 'failed')
        self.assertTrue(result.limitations)

    def test_document_extraction_is_a_derivative_with_references(self):
        for name in ('notes.txt', 'notes.md'):
            with self.subTest(format=name):
                result = self.measure(name, b'# Study\nTwo patients.\n', 'document.extract')
                self.assertEqual(result.status, 'complete')
                self.assertEqual(result.measurements['character_count'], 22)
                self.assertTrue(result.measurements['sections'])
                self.assertTrue(result.artifacts)
                text = self.root / 'analysis' / result.artifacts[0].relative_path
                self.assertIn('Two patients.', text.read_text())
                self.assertEqual(result.parameters['derivative'], 'extracted_text')

    def test_native_microscopy_is_retained_as_unsupported(self):
        result = self.measure('scan.lif', b'unsupported microscopy', 'image.inspect')
        self.assertEqual(result.status, 'unsupported')
        self.assertTrue(result.limitations)
        self.assertEqual(result.coverage.mode, 'none')

    def test_undocumented_value_replacement_is_rejected(self):
        result = self.measure('codes.csv', b'id,value\n1,-999\n', 'table.transform', {
            'operations': [{'operation': 'replace_missing', 'column': 'value', 'values': [-999]}],
        })
        self.assertEqual(result.status, 'failed')
        self.assertFalse(result.artifacts)
        self.assertTrue(any('evidence' in item.lower() for item in result.limitations))


class CLIAcceptance(unittest.TestCase):
    def test_help_identifies_the_batch_cli(self):
        result = cli(ROOT, '--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('d37-agent', result.stdout)
        self.assertIn('dataset', result.stdout.lower())

    def test_missing_prerequisites_cannot_report_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'patients.csv'
            source.write_text('id,age\n1,20\n')
            before = digest(source)
            result = cli(root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('NRP_KEY', result.stdout + result.stderr)
            self.assertEqual(digest(source), before)
            manifest = root / 'analysis' / 'manifest.json'
            if manifest.exists():
                self.assertNotEqual(json.loads(manifest.read_text())['status'], 'complete')

    def test_selected_path_does_not_write_to_calling_directory(self):
        with tempfile.TemporaryDirectory() as caller, tempfile.TemporaryDirectory() as dataset:
            (Path(dataset) / 'notes.txt').write_text('A study.')
            result = cli(caller, dataset)
            self.assertIn('NRP_KEY', result.stdout + result.stderr)
            self.assertFalse((Path(caller) / 'analysis').exists())


class EvaluationAcceptance(unittest.TestCase):
    def test_metadata_and_claim_corruption_fail_without_revision(self):
        evaluation = importlib.import_module('agents.investigator.evaluation')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'patients.csv'
            source.write_text('id\n1\n2\n')
            analysis = root / 'analysis'
            analysis.mkdir()
            inventory = discover(root)
            (analysis / 'inventory.json').write_text(inventory.to_json())
            (analysis / 'metadata').mkdir()
            metadata = analysis / 'metadata' / 'patients.json'
            metadata.write_text(json.dumps({'row_count': 99, 'columns': {'id': {}}}))
            (analysis / 'semantics').mkdir()
            semantics = analysis / 'semantics' / 'patients.json'
            semantics.write_text(json.dumps({'measured_facts': [
                {'claim': 'All patients have disease', 'evidence': ['nonexistent-result']},
            ], 'documented_claims': [], 'hypotheses': []}))
            (analysis / 'manifest.json').write_text(json.dumps({
                'status': 'complete', 'sources': [s.to_dict() for s in inventory.sources],
                'artifacts': [], 'results': [],
            }))
            before = {p: p.read_bytes() for p in analysis.rglob('*') if p.is_file()}
            result = evaluation.evaluate(analysis, dataset_root=root)
            self.assertFalse(result['passed'])
            self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_replay_detects_changed_sources_before_execution(self):
        replay = importlib.import_module('agents.investigator.replay')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'patients.csv'
            source.write_text('id\n1\n')
            inventory = discover(root)
            analysis = root / 'analysis'
            analysis.mkdir()
            (analysis / 'inventory.json').write_text(inventory.to_json())
            source.write_text('id\n2\n')
            with self.assertRaisesRegex(ValueError, 'changed|hash|fingerprint'):
                replay.verify_sources(analysis, dataset_root=root)


if __name__ == '__main__':
    unittest.main()
