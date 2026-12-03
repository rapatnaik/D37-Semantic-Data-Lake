"""Saved recipes rerun through Docker without model calls or final-output writes."""
import json
from pathlib import Path
import tempfile
import time

from .contracts import AnalysisRequest, Inventory
from .execution import execute
from .io import contained, read_json, save_json, sha256
from .progress import Progress


def verify_sources(analysis, *, dataset_root):
    inventory = Inventory.from_dict(read_json(Path(analysis) / 'inventory.json'))
    for source in inventory.sources:
        try:
            path = contained(dataset_root, source.relative_path, must_exist=True)
            if source.sampled_out:
                stat = path.stat()
                if (stat.st_size, stat.st_mtime_ns) != (source.size_bytes, source.mtime_ns):
                    raise ValueError('Unsampled image metadata changed: ' + source.relative_path)
            elif source.sha256 is None or sha256(path) != source.sha256:
                raise ValueError('Source fingerprint changed: ' + source.relative_path)
        except (OSError, ValueError) as error:
            raise ValueError('Missing or changed source: ' + source.relative_path) from error
    return inventory


def tool_program(job, inventory):
    """Use the bundled trusted tool module, never the repository checkout."""
    sources = {s.source_id: s for s in inventory.sources}
    selected = []
    for source_id in job['source_ids']:
        source = sources[source_id].to_dict()
        source['relative_path'] = source_id + Path(source['relative_path']).suffix
        selected.append(source)
    payload = {'component': job['component'], 'sources': selected,
               'parameters': job['parameters'], 'evidence': job.get('evidence', {}), 'tool': job['tool']}
    return (
        'import sys, json\nfrom pathlib import Path\n'
        "sys.path.insert(0, '/program/runtime')\n"
        'from agents.investigator.tools import run_tool, ExecutionContext\n'
        'from agents.investigator.contracts import SourceRef, ComponentRef\n'
        'payload = json.loads(' + repr(json.dumps(payload)) + ')\n'
        "result = run_tool(payload['tool'], component=ComponentRef.from_dict(payload['component']), "
        "sources=[SourceRef.from_dict(s) for s in payload['sources']], parameters=payload['parameters'], "
        "context=ExecutionContext(Path('/inputs'), Path('/outputs'), payload['evidence']))\n"
        "Path('/outputs/tool_result.json').write_text(result.to_json())\n"
    )


def compare_artifact(expected, actual, media):
    if not actual.is_file():
        return False
    if media == 'application/vnd.apache.parquet':
        import pandas as pd
        try:
            pd.testing.assert_frame_equal(pd.read_parquet(expected), pd.read_parquet(actual), check_exact=True)
            return True
        except (AssertionError, OSError, ValueError):
            return False
    if media == 'application/json':
        return read_json(expected) == read_json(actual)
    return sha256(expected) == sha256(actual)


def replay(analysis, *, dataset_root=None, output_root=None, timeout=120, total_timeout=900, progress=None):
    progress = progress or Progress()
    deadline = time.monotonic() + total_timeout
    analysis = Path(analysis).resolve(strict=True)
    manifest = read_json(analysis / 'manifest.json')
    dataset_root = Path(dataset_root or manifest['dataset_root']).resolve(strict=True)
    with progress.waiting('replay', 'Verifying original source hashes'):
        inventory = verify_sources(analysis, dataset_root=dataset_root)
    output_root = Path(output_root or tempfile.mkdtemp(prefix='d37-replay-')).resolve()
    if output_root == analysis or output_root.is_relative_to(analysis) or analysis.is_relative_to(output_root):
        raise ValueError('Replay must use a separate output directory')
    if output_root.exists() and any(output_root.iterdir()):
        raise ValueError('Replay output must be empty; finalized outputs are never overwritten')
    output_root.mkdir(parents=True, exist_ok=True)
    (output_root / '.d37-replay').write_text('Generated replay outputs; exclude from input discovery.\n')
    checks = [{'check': 'source_hashes', 'passed': True, 'sources': len(inventory.sources)}]
    with progress.waiting('replay', f'Reproducing {len(manifest["jobs"])} saved steps'):
        for index, job in enumerate(manifest['jobs']):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                checks.append({'check': 'replay_budget', 'passed': False, 'detail': 'Replay time budget exhausted'})
                break
            destination = output_root / f'job-{index:04d}'
            if job['kind'] == 'tool':
                code = tool_program(job, inventory)
                request = AnalysisRequest('Replay ' + job['tool'], code, job['source_ids'],
                                          {'seed': job['parameters'].get('seed', 0)},
                                          ['application/json', 'text/plain', 'image/png', 'application/vnd.apache.parquet'])
            else:
                code_path = contained(analysis, job['code_path'], must_exist=True)
                if sha256(code_path) != job['code_sha256']:
                    raise ValueError('Saved generated code hash changed')
                request = AnalysisRequest(job['question'], code_path.read_text(), job['source_ids'],
                                          job['parameters'], job['expected_outputs'])
            label = job.get('tool', 'generated Python')
            with progress.waiting('replay', f'[{index + 1}/{len(manifest["jobs"])}] Rerunning {label} in Docker', detail=True):
                result = execute(request, inventory=inventory, dataset_root=dataset_root,
                                 output_root=destination, image=manifest['image_id'], timeout=min(timeout, remaining))
            checks.append({'job': index, 'check': 'execution', 'passed': result['status'] == 'complete',
                           'detail': result.get('error')})
            if result['status'] != 'complete':
                continue
            for item in job['artifacts']:
                expected = contained(analysis, item['relative_path'], must_exist=True)
                actual = contained(destination, item.get('execution_path', item['relative_path']))
                try:
                    passed = compare_artifact(expected, actual, item['media_type'])
                except (OSError, ValueError):
                    passed = False
                checks.append({'job': index, 'check': 'artifact', 'path': item['relative_path'], 'passed': passed})
            if job['kind'] == 'tool':
                replayed_result = read_json(destination / 'tool_result.json')
                checks.append({'job': index, 'check': 'measurements',
                               'passed': replayed_result == job['result']})
    result = {'passed': all(c['passed'] for c in checks) and bool(checks),
              'checks': checks, 'output_root': str(output_root), 'model_calls': 0}
    save_json(output_root / 'comparison.json', result)
    progress.emit('replay', 'Saved outputs matched' if result['passed'] else 'Reproduction found failures or differences')
    return result
