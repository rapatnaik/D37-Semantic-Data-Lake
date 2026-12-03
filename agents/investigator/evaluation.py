"""Read-only deterministic audit. Failures never trigger an automatic revision."""
from pathlib import Path
import tempfile

from .calibration import documented_sizes
from .contracts import Inventory, ToolResult
from .io import contained, read_json, sha256
from .medpix import medpix_evidence
from .model import validate_semantics
from .model_context import content_profile, content_tasks
from .policy import documented_missing_codes
from .replay import compare_artifact, verify_sources
from .tools import ExecutionContext, parquet_matches, profile_table, read_table, run_tool, transform_table


def evaluate(analysis, *, dataset_root=None, reproduction=None):
    analysis = Path(analysis)
    checks = []
    def check(name, function):
        try:
            function()
            checks.append({'check': name, 'passed': True})
        except Exception as error:
            checks.append({'check': name, 'passed': False, 'detail': f'{type(error).__name__}: {error}'})
    def require(condition, message):
        if not condition:
            raise ValueError(message)
    try:
        manifest = read_json(analysis / 'manifest.json')
        inventory = Inventory.from_dict(read_json(analysis / 'inventory.json'))
    except Exception as error:
        return {'passed': False, 'checks': [{'check': 'project_structure', 'passed': False, 'detail': str(error)}]}
    dataset_root = Path(dataset_root or manifest.get('dataset_root', analysis.parent))
    if 'medpix_evidence' in manifest:
        check('medpix_cross_file_evidence', lambda: require(
            medpix_evidence(dataset_root, inventory) == manifest['medpix_evidence'],
            'MedPix evidence differs from source records'))
    check('source_preservation', lambda: verify_sources(analysis, dataset_root=dataset_root))
    check('manifest_contract', lambda: require(
        {'jobs', 'artifacts', 'image_id', 'config', 'run_id', 'fingerprint', 'source_fingerprints'} <= manifest.keys(),
        'Missing manifest provenance fields'))
    source_ids = {s.source_id for s in inventory.sources}
    results = {}
    def metadata():
        for value in manifest.get('results', []):
            result = ToolResult.from_dict(value)
            result.validate_references(inventory)
            results[result.result_id] = result.to_dict()
        for path in sorted((analysis / 'metadata').glob('*.json')):
            value = read_json(path)
            result = ToolResult.from_dict(value['tool_result'])
            result.validate_references(inventory)
            results[result.result_id] = result.to_dict()
            require(value['row_count'] == result.measurements.get('row_count'), 'Metadata row count inconsistent')
            require(value['columns'] == result.measurements.get('columns', {}), 'Metadata columns inconsistent')
            require(value.get('column_count', len(value['columns'])) == len(value['columns']), 'Metadata column count inconsistent')
            if value.get('normalized_artifact_id'):
                require(any(a.artifact_id == value['normalized_artifact_id']
                            and a.media_type == 'application/vnd.apache.parquet' for a in result.artifacts),
                        'Metadata references an unknown normalized artifact')
        require(bool(results) or not inventory.components, 'Missing metadata results')
        calibration_docs = documented_sizes(manifest.get('results', []), inventory)
        for job in manifest.get('jobs', []):
            if job['kind'] != 'tool':
                cleaning = job.get('cleaning')
                if cleaning:
                    component = next(c for c in inventory.components if c.component_id == cleaning['component_id'])
                    selected = [next(s for s in inventory.sources if s.source_id == i) for i in component.source_ids]
                    documented = documented_missing_codes(results, inventory)
                    evidence = job.get('cleaning_evidence', {})
                    require(all(documented.get(key) == value for key, value in evidence.items()),
                            'Generated cleaning has unsupported documentation')
                    with tempfile.TemporaryDirectory(prefix='d37-generated-audit-') as temporary:
                        expected = run_tool('table.transform', component=component, sources=selected,
                            parameters={**component.selector, 'operations': cleaning['operations']},
                            context=ExecutionContext(dataset_root, Path(temporary), evidence))
                        require(expected.status == 'complete', 'Unapproved generated cleaning policy')
                        for key, value in expected.measurements.items():
                            require(job['result']['measurements'].get(key) == value, 'Generated change accounting mismatch')
                        generated = next(a for a in job['artifacts'] if a['execution_path'] == cleaning['output'])
                        normalized = next(a for a in expected.artifacts if a.media_type == 'application/vnd.apache.parquet')
                        require(compare_artifact(Path(temporary) / normalized.relative_path,
                            analysis / generated['relative_path'], normalized.media_type), 'Generated cleaned values violate policy')
                continue
            result = ToolResult.from_dict(job['result'])
            result.validate_references(inventory)
            results[result.result_id] = result.to_dict()
            require(set(result.inputs) <= source_ids, 'Unknown result inputs')
            if result.status not in {'complete', 'partial'}:
                continue
            component = next(c for c in inventory.components if c.component_id == result.component_id)
            selected = [next(s for s in inventory.sources if s.source_id == i) for i in job['source_ids']]
            with tempfile.TemporaryDirectory(prefix='d37-audit-') as temporary:
                measured_result = run_tool(job['tool'], component=component, sources=selected,
                    parameters=job['parameters'], context=ExecutionContext(dataset_root, Path(temporary), job.get('evidence', {})))
                require(measured_result.to_dict() == result.to_dict(), 'Saved measurements disagree with original inputs')
                for artifact in result.artifacts:
                    require(compare_artifact(analysis / artifact.relative_path, Path(temporary) / artifact.relative_path,
                                             artifact.media_type), 'Artifact disagrees with measured values')
            if 'calibration' in result.measurements or 'images' in result.measurements:
                expected = {sid: calibration_docs[sid] for sid in job['source_ids'] if sid in calibration_docs}
                require(job.get('evidence', {}) == expected, 'Calibration evidence disagrees with source documentation')
            if result.method in {'table.inspect', 'table.write', 'table.transform'}:
                source = next(s for s in inventory.sources if s.source_id == job['source_ids'][0])
                frame = read_table(contained(dataset_root, source.relative_path, must_exist=True), job['parameters'])
                if result.method == 'table.transform':
                    known_evidence = documented_missing_codes(results, inventory)
                    require(all(known_evidence.get(key) == value for key, value in job.get('evidence', {}).items()),
                            'Transformation evidence disagrees with source documentation')
                    frame, changes = transform_table(frame, job['parameters'].get('operations', []), job.get('evidence', {}))
                    require(changes == result.measurements['changes'], 'Transformation accounting inconsistent')
                measured = profile_table(frame)
                for key, value in measured.items():
                    require(result.measurements.get(key) == value, 'Incorrect measured metadata: ' + key)
                for item in result.artifacts:
                    if item.media_type == 'application/vnd.apache.parquet':
                        require(parquet_matches(frame, analysis / item.relative_path,
                                                result.measurements.get('json_encoded_columns', [])),
                                f'Normalized values differ from {source.relative_path}')
    check('metadata_and_transformation_accounting', metadata)
    def semantics():
        files = sorted((analysis / 'semantics').glob('*.json'))
        require(bool(files), 'Missing semantic output')
        value = {'components': [read_json(path) for path in files]}
        validate_semantics(value, inventory, results)
        path = analysis / 'content.json'
        if path.is_file():
            tasks = content_tasks(inventory.to_dict(), list(results.values()))
            require(read_json(path) == content_profile(tasks, value['components']),
                    'Saved group summaries disagree with cited evidence')
    check('semantic_evidence', semantics)
    def artifacts():
        seen = set()
        for item in manifest.get('artifacts', []):
            path = contained(analysis, item['relative_path'], must_exist=True)
            require(path.is_file(), 'Artifact is not a file')
            require(sha256(path) == item['sha256'], 'Artifact fingerprint mismatch: ' + item['relative_path'])
            require(item['relative_path'] not in seen, 'Duplicate artifact path')
            seen.add(item['relative_path'])
            require(set(item['inputs']) <= source_ids, 'Artifact has unknown sources')
        require(bool(seen), 'No valid artifacts')
    check('artifact_validity_and_provenance', artifacts)
    def reproduced():
        value = reproduction if reproduction is not None else read_json(analysis / 'evaluation/reproduction.json')
        require(value.get('passed') is True and bool(value.get('checks')), 'Replay did not pass')
        require(value.get('model_calls') == 0, 'Replay made model calls')
    check('reproducibility', reproduced)
    return {'passed': all(c['passed'] for c in checks), 'checks': checks,
            'automatic_revision': False}
