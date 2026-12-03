"""Batch coordinator: measurements, bounded investigation, artifacts, evaluation."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
import ast
from dataclasses import asdict, replace
from datetime import datetime, timezone
import importlib.metadata
from multiprocessing import get_context
import fcntl
import os
from pathlib import Path
import platform
import shutil
import time
import tempfile
import threading
import uuid

from .archives import unpack_dataset_zips
from .calibration import documented_sizes
from .contracts import AnalysisRequest, ArtifactRef, ComponentRef, Coverage, ToolResult
from .discovery import _id, discover
from .evaluation import evaluate
from .execution import IMAGE, execute, prerequisites
from .io import contained, fingerprint, read_json, save_json, sha256
from .medpix import medpix_evidence, table_semantics
from .model import Budget, Limits, NRPModel, evidence_catalog, transient_error, validate_semantics
from .model_context import column_tasks, content_profile, content_tasks, semantic_batches
from .project import artifact_records, export_runtime, write_report
from .policy import documented_missing_codes
from .progress import Progress
from .replay import compare_artifact, replay, verify_sources
from .tools import ExecutionContext, PARAMETERS, TOOLS, run_tool


def code_fingerprint():
    root = Path(__file__).parent
    paths = sorted(root.glob('*.py')) + sorted((root / 'runtime').glob('*'))
    return fingerprint({p.relative_to(root).as_posix(): sha256(p) for p in paths if p.is_file()})


def environment_fingerprint():
    versions = {}
    for name in ('numpy', 'pandas', 'pillow', 'tifffile', 'pypdf', 'python-docx', 'openpyxl', 'pyarrow', 'matplotlib', 'marimo'):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return {'python': platform.python_version(), 'platform': platform.platform(), 'libraries': versions}


def _initial_tool(component):
    return {'table': 'table.inspect', 'images': 'image.inspect', 'documents': 'document.extract'}.get(component.kind)


def _work(name, component, sources, parameters, dataset_root, output_root, evidence=None):
    return run_tool(name, component=component, sources=sources, parameters=parameters,
                    context=ExecutionContext(Path(dataset_root), Path(output_root), evidence or {}))


def _bounded_call(function, timeout, *args, **kwargs):
    worker = ProcessPoolExecutor(max_workers=1, mp_context=get_context('spawn'))
    try:
        return worker.submit(function, *args, **kwargs).result(timeout=timeout)
    finally:
        for process in list((worker._processes or {}).values()):
            if process.is_alive():
                process.terminate()
        worker.shutdown(wait=True, cancel_futures=True)


def _sheet_names(path):
    import pandas as pd
    with pd.ExcelFile(path) as book:
        return book.sheet_names


def _expand_sheets(inventory, root, budget):
    components = []
    known = {s.source_id: s for s in inventory.sources}
    for component in inventory.components:
        source = known[component.source_ids[0]]
        if source.format == 'xlsx' and source.size_bytes <= 256 * 1024 * 1024:
            try:
                names = _bounded_call(_sheet_names, budget.remaining(), contained(root, source.relative_path, must_exist=True))
                for sheet in names:
                    components.append(ComponentRef(_id('component_', [source.source_id, {'sheet': sheet}]),
                                                   'table', [source.source_id], {'sheet': sheet}))
                continue
            except Exception:
                pass  # The normal reader reports an explicit failed result.
        components.append(component)
    inventory.components = components
    inventory.validate()


def run(dataset_root, *, model=None, limits=None, model_name='gpt-oss', resume=True, image=IMAGE, progress=None):
    progress = progress or Progress()
    root = Path(dataset_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Dataset path must be a directory')
    limits = limits or Limits()
    limits.__post_init__()
    budget = Budget(limits)
    config = {'limits': asdict(limits), 'model': model_name,
              'reasoning_effort': os.environ.get('NRP_REASONING_EFFORT'),
              'endpoint': os.environ.get('D37_NRP_ENDPOINT', 'https://ellm.nrp-nautilus.io/v1/chat/completions')}
    analysis = root / 'analysis'
    if analysis.is_symlink():
        raise ValueError('analysis/ must not be a symlink')
    analysis.mkdir(exist_ok=True)
    # OS locks release automatically on interruption, including SIGKILL.
    lock_path = analysis / '.writer.lock'
    descriptor = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('Another d37-agent writer is active') from error
        for directory, dirs, files in os.walk(analysis, followlinks=False):
            dirs[:] = [name for name in dirs if not name.startswith('.')]
            if any((Path(directory) / name).is_symlink() for name in dirs + [n for n in files if not n.startswith('.')]):
                raise ValueError('Existing analysis outputs must not contain symlinks')
        deadline = budget.started + limits.seconds - limits.evaluation_seconds
        with progress.waiting('discovery', f'Scanning and fingerprinting {root}'):
            extracted_zips = unpack_dataset_zips(root, deadline=deadline)
            if extracted_zips:
                progress.emit('discovery', f'Prepared {len(extracted_zips)} ZIP archives')
            inventory = discover(root, deadline=deadline, image_sample_size=limits.image_sample_size,
                                 extracted_zips=extracted_zips)
            _expand_sheets(inventory, root, budget)
        progress.emit('discovery', f'Found {len(inventory.sources)} files and {len(inventory.components)} components')
        return _run_locked(root, analysis, inventory, model or NRPModel(model_name), limits,
                           budget, config, resume, image, progress)
    finally:
        os.close(descriptor)


def _run_locked(root, analysis, inventory, model, limits, budget, config, resume, image, progress):
    with progress.waiting('setup', 'Checking Docker runtime and credentials', detail=True):
        image_id, docker_error = prerequisites(image)
    code_version = code_fingerprint()
    environment = environment_fingerprint()
    source_state = {s.source_id: [s.size_bytes, s.mtime_ns] if s.sampled_out else s.sha256
                    for s in inventory.sources}
    run_key = fingerprint({'sources': source_state,
                           'config': config, 'code': code_version, 'environment': environment, 'image': image_id})
    previous = read_json(analysis / 'manifest.json') if (analysis / 'manifest.json').exists() else None
    finalized = previous and (previous['status'] in {'complete', 'partial', 'unsupported'}
                              or (previous['status'] == 'failed' and previous.get('evaluation_failed')))
    if resume and finalized and previous['fingerprint'] == run_key:
        # A failed deterministic evaluation is returned as-is, never repaired
        # automatically by rerunning the model on resume.
        try:
            verify_sources(analysis, dataset_root=root)
            if all(sha256(contained(analysis, a['relative_path'], must_exist=True)) == a['sha256']
                   for a in previous.get('artifacts', [])):
                progress.emit('resume', f"Reusing saved {previous['status']} run; no new model requests")
                return previous
        except (ValueError, OSError):
            pass
        # Corruption is an evaluation failure, not permission to regenerate or
        # reinterpret finalized work. Explicit --no-resume requests a new run.
        audit = analysis / 'history' / (previous['run_id'] + '-audit-' + uuid.uuid4().hex[:8])
        audit.mkdir(parents=True)
        shutil.copyfile(analysis / 'manifest.json', audit / 'manifest.json')
        checks = evaluate(analysis, dataset_root=root)
        save_json(analysis / 'evaluation/checks.json', checks)
        previous['status'] = 'failed'
        previous['evaluation_failed'] = True
        previous['errors'].append('Saved artifact verification failed; no automatic revision was attempted.')
        write_report(analysis, previous, checks, read_json(analysis / 'evaluation/critique.json')
                     if (analysis / 'evaluation/critique.json').exists() else {})
        save_json(analysis / 'manifest.json', previous)
        return previous
    old_root = None
    if previous:
        progress.emit('resume', 'Preserving the previous run in analysis/history/', detail=True)
        old_root = analysis / 'history' / previous['run_id']
        old_root.mkdir(parents=True, exist_ok=False)
        for entry in list(analysis.iterdir()):
            if entry.name not in {'history', '.writer.lock', '.venv'}:
                shutil.move(str(entry), old_root / entry.name)
        if resume and previous['fingerprint'] == run_key and previous['status'] in {'running', 'evaluating', 'failed'}:
            budget.requests = previous.get('model_requests', 0)
            budget.started -= previous.get('elapsed_seconds', 0)
    export_runtime(analysis)
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:10]
    manifest = {'schema_version': '1.0', 'run_id': run_id, 'fingerprint': run_key,
        'status': 'running', 'dataset_root': str(root), 'code_version': code_version,
        'environment': environment, 'config': config, 'image_id': image_id,
        'source_fingerprints': {s.source_id: s.sha256 for s in inventory.sources},
        'jobs': [], 'results': [], 'artifacts': [], 'recommendations': [], 'errors': [], 'model_requests': 0}
    save_json(analysis / 'inventory.json', inventory.to_dict())
    last_checkpoint = time.monotonic()
    def checkpoint():
        nonlocal last_checkpoint
        manifest['model_requests'] = budget.requests
        manifest['elapsed_seconds'] = time.monotonic() - budget.started
        manifest['artifacts'] = artifact_records(analysis, inventory, manifest['jobs'], code_version)
        save_json(analysis / 'manifest.json', manifest)
        last_checkpoint = time.monotonic()
    checkpoint()
    if docker_error or not os.environ.get('NRP_KEY'):
        manifest['failed_phase'] = 'setup'
        manifest['status'] = 'failed'
        manifest['errors'] = ([docker_error] if docker_error else []) + ([] if os.environ.get('NRP_KEY') else ['Set NRP_KEY for NRP model access.'])
        write_report(analysis, manifest, {}, {})
        checkpoint()
        return manifest
    results = {}
    source_map = {s.source_id: s for s in inventory.sources}
    component_map = {c.component_id: c for c in inventory.components}
    request_lock = threading.Lock()
    def ask(phase, context, *, evaluation=False, label='', validate=None):
        request_key = fingerprint([phase, context, config['model'], code_version])
        relative = 'logs/model-' + request_key + '.json'
        if old_root and resume and previous['fingerprint'] == run_key and (old_root / relative).exists():
            event = read_json(old_root / relative)
            if 'response' in event:
                save_json(analysis / relative, event)
                try:
                    if validate:
                        validate(event['response'])
                except ValueError:
                    pass
                else:
                    progress.emit(phase, 'Reusing the saved model response')
                    return event['response']
        retry_context = context
        for attempt in range(limits.model_retries + 1):
            with request_lock:
                timeout = min(budget.request(evaluation=evaluation), limits.model_timeout)
                request_number = budget.requests
                checkpoint()
            try:
                with progress.waiting(phase, f'Asking {config["model"]}{label} (request {request_number}/{limits.model_requests}, timeout {timeout:.0f}s)'):
                    response = model.complete(phase=phase, context=retry_context, timeout=timeout)
                    if validate:
                        validate(response)
                progress.emit(phase, 'Response received', detail=True)
                break
            except Exception as error:
                event = {'phase': phase, 'context': retry_context, 'error': str(error),
                         'request_number': request_number, 'attempt': attempt + 1}
                if hasattr(error, 'model_reply'):
                    event['model_reply'] = error.model_reply
                save_json(analysis / f'logs/model-{request_key}-attempt-{attempt + 1}.json', event)
                save_json(analysis / relative, event)
                invalid_response = validate is not None and isinstance(error, ValueError)
                if invalid_response:
                    retry_context = {**context, 'previous_response_error': str(error)}
                if (not invalid_response and not transient_error(error)) or attempt == limits.model_retries:
                    if isinstance(getattr(error, 'reason', error), TimeoutError):
                        raise TimeoutError(f'NRP {phase} request timed out after {attempt + 1} attempt(s). '
                                           'Completed work is saved; rerun d37_agent to resume.') from error
                    raise
                cause = (f'Request timed out (timeout {timeout:.0f}s)'
                         if isinstance(getattr(error, 'reason', error), TimeoutError) else 'Invalid model JSON' if hasattr(error, 'model_reply') else 'Transient connection failure')
                if invalid_response:
                    cause = str(error)
                progress.emit(phase, f'{cause}{label}; retrying ({attempt + 1}/{limits.model_retries})')
        event = {'phase': phase, 'context': retry_context, 'response': response,
                 'request_number': request_number, 'model': config['model']}
        save_json(analysis / relative, event)
        with request_lock:
            checkpoint()
        return response
    def context():
        return {'inventory': inventory.to_dict(), 'results': sorted(results.values(), key=lambda r: r['result_id']),
                'recommendations': manifest['recommendations'],
                'evidence_catalog': evidence_catalog(results),
                'documented_transformations': documented_missing_codes(results, inventory),
                'tool_parameters': {name: sorted(values) for name, values in PARAMETERS.items()}}
    def record_tool(name, component, parameters, result, evidence=None, *, defer_checkpoint=False):
        result.validate_references(inventory)
        result_data = result.to_dict()
        label = ', '.join(source_map[i].relative_path for i in component.source_ids)
        progress.emit('measurements', f'{name}: {label} — {result.status}', detail=True)
        results[result.result_id] = result_data
        manifest['results'].append(result_data)
        manifest['jobs'].append({'kind': 'tool', 'tool': name, 'component': component.to_dict(),
            'source_ids': component.source_ids, 'parameters': parameters, 'evidence': evidence or {},
            'result': result_data, 'artifacts': [a.to_dict() for a in result.artifacts]})
        # Preserve the CSV metadata profile shape consumed by the legacy semantic agent.
        metadata_path = analysis / 'metadata' / (component.component_id + '.json')
        existing = read_json(metadata_path) if metadata_path.exists() else None
        has_cleaned_profile = existing and existing['tool_result']['method'] in {'table.transform', 'generated.python.cleaning'} and existing['tool_result']['status'] == 'complete'
        preserve_cleaned = has_cleaned_profile and (name != 'table.transform' or result.status != 'complete')
        preserve_profile = (existing and name.startswith(('image.', 'document.'))
                            and bool(existing['tool_result']['measurements']))
        if name not in {'table.sample', 'table.plot', 'table.relationships'} and not preserve_cleaned and not preserve_profile:
            save_json(metadata_path, {
            'dataset': source_map[component.source_ids[0]].relative_path,
            'column_count': len(result.measurements.get('columns', {})),
            'row_count': result.measurements.get('row_count'),
            'columns': result.measurements.get('columns', {}),
            'potential_keys': result.measurements.get('candidate_keys', []),
                'normalized_artifact_id': next((a.artifact_id for a in result.artifacts
                    if a.media_type == 'application/vnd.apache.parquet'), None),
                'tool_result': result_data})
        if not defer_checkpoint or time.monotonic() - last_checkpoint >= 10:
            checkpoint()
    def local_tool(name, component, parameters, evidence=None):
        with progress.waiting('tools', f'Running {name} on {source_map[component.source_ids[0]].relative_path}', detail=True):
            return _bounded_call(_work, budget.remaining(), name, component,
                                 [source_map[i] for i in component.source_ids], parameters, str(root), str(analysis), evidence)
    try:
        progress.emit('measurements', f'Profiling components with up to {limits.local_workers} workers', detail=True)
        pool = ProcessPoolExecutor(max_workers=limits.local_workers, mp_context=get_context('spawn'))
        futures = {}
        old_hashes = {a['relative_path']: a['sha256'] for a in previous.get('artifacts', [])} if previous else {}

        def schedule(tool, component, evidence=None):
            parameters = dict(component.selector)
            cached = None
            if (resume and old_root and previous['code_version'] == code_version
                and previous['environment'] == environment and previous['config'] == config
                and previous['image_id'] == image_id):
                for job in previous.get('jobs', []):
                    if (job['kind'] == 'tool' and job['tool'] == tool and job['component'] == component.to_dict()
                        and job.get('evidence', {}) == (evidence or {})
                        and all(previous['source_fingerprints'].get(i) == source_map[i].sha256 for i in component.source_ids)
                        and job['result']['status'] == 'complete'):
                        cached = job
                        break
            if cached and all((old_root / a['relative_path']).is_file()
                              and sha256(old_root / a['relative_path']) == old_hashes.get(a['relative_path'])
                              for a in cached['artifacts']):
                for item in cached['artifacts']:
                    target = contained(analysis, item['relative_path'])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(old_root / item['relative_path'], target)
                record_tool(tool, component, parameters, ToolResult.from_dict(cached['result']), evidence, defer_checkpoint=True)
            else:
                future = pool.submit(_work, tool, component, [source_map[i] for i in component.source_ids],
                                     parameters, str(root), str(analysis), evidence)
                futures[future] = (tool, component, parameters, evidence)

        def collect():
            for future in as_completed(futures, timeout=budget.remaining()):
                tool, component, parameters, evidence = futures[future]
                record_tool(tool, component, parameters, future.result(), evidence, defer_checkpoint=True)
            futures.clear()

        try:
            images = []
            has_documents = any(c.kind == 'documents' for c in inventory.components)
            for component in inventory.components:
                tool = _initial_tool(component)
                if tool is None:
                    progress.emit('measurements', f'Unsupported input retained: {source_map[component.source_ids[0]].relative_path}', detail=True)
                    result = ToolResult('result_' + fingerprint(component.to_dict()), component.component_id,
                        'unsupported', component.source_ids, 'discovery.unsupported', {},
                        Coverage('none', 'files', 0, len(component.source_ids), 'unsupported format'), {},
                        limitations=['Unsupported input retained in inventory; no decoding performed.'])
                    results[result.result_id] = result.to_dict()
                    manifest['results'].append(result.to_dict())
                elif tool == 'image.inspect' and has_documents:
                    images.append(component)
                else:
                    schedule(tool, component)
            with progress.waiting('measurements', 'Measuring supported files'):
                collect()
                calibration_docs = documented_sizes(results.values(), inventory)
                for component in images:
                    schedule('image.inspect', component, {sid: calibration_docs[sid]
                             for sid in component.source_ids if sid in calibration_docs})
                collect()
                checkpoint()
        finally:
            # A stuck trusted format reader must not keep a budget-expired run alive.
            for process in list((pool._processes or {}).values()):
                if process.is_alive():
                    process.terminate()
            pool.shutdown(wait=True, cancel_futures=True)
        attention = sum(r['status'] != 'complete' for r in manifest['results'])
        progress.emit('measurements', f"{len(inventory.components)} components checked; {attention} need attention")
        # Normalized copies are separate derivative artifacts; originals stay untouched.
        with progress.waiting('cleaning', 'Writing normalized tables'):
            for component in inventory.components:
                if component.kind == 'table' and any(r['component_id'] == component.component_id and r['status'] == 'complete' for r in results.values()):
                    parameters = dict(component.selector)
                    result = local_tool('table.write', component, parameters)
                    record_tool('table.write', component, parameters, result)
        investigation = ask('investigate', context())
        actions = _validate_actions(investigation, component_map, {sid: s for sid, s in source_map.items() if not s.sampled_out}, results)
        manifest['recommendations'] += investigation['recommendations']
        for action in actions:
            budget.remaining()
            if 'tool' in action:
                component = component_map[action['component_id']]
                if action['tool'] == 'table.relationships':
                    target_id = action['parameters'].get('target_component_id')
                    target = component_map.get(target_id)
                    if not target or target.kind != 'table' or component.kind != 'table':
                        raise ValueError('Relationships require a target table component')
                    ids = list(dict.fromkeys(component.source_ids + target.source_ids))
                    component = ComponentRef(_id('component_', [ids, action['parameters']]), 'table', ids)
                    inventory.components.append(component)
                    component_map[component.component_id] = component
                    save_json(analysis / 'inventory.json', inventory.to_dict())
                evidence = {key: value for key, value in documented_missing_codes(results, inventory).items()
                            if value['target_source_id'] in component.source_ids}
                if action['tool'].startswith('image.'):
                    evidence = {sid: calibration_docs[sid] for sid in component.source_ids if sid in calibration_docs}
                result = local_tool(action['tool'], component, action['parameters'], evidence)
                record_tool(action['tool'], component, action['parameters'], result, evidence)
            else:
                generated = _generated(action, inventory, root, analysis, manifest, budget, ask, context, progress)
                if generated is not None:
                    results[generated.result_id] = generated.to_dict()
                    if generated.method == 'generated.python.cleaning':
                        save_json(analysis / 'metadata' / (generated.component_id + '.json'), {
                            'dataset': source_map[component_map[generated.component_id].source_ids[0]].relative_path,
                            'row_count': generated.measurements['row_count'],
                            'column_count': len(generated.measurements['columns']),
                            'columns': generated.measurements['columns'],
                            'potential_keys': generated.measurements['candidate_keys'],
                            'normalized_artifact_id': next(a.artifact_id for a in generated.artifacts
                                if a.media_type == 'application/vnd.apache.parquet' and a.relative_path.startswith('cleaned/')),
                            'tool_result': generated.to_dict()})
                checkpoint()
        evidence_rows = medpix_evidence(root, inventory)
        if evidence_rows:
            manifest['medpix_evidence'] = evidence_rows
        semantic = {'components': []}
        batches = list(semantic_batches(context()))
        requested = {c['component_id'] for batch in batches for c in batch['inventory']['components']}
        for component in inventory.components:
            cid = component.component_id
            if cid not in requested:
                entry = {'component_id': cid, 'measured_facts': [], 'documented_claims': [], 'hypotheses': []}
                save_json(analysis / 'semantics' / (cid + '.json'), entry)
                semantic['components'].append(entry)

        def interpret(index):
            batch = batches[index]
            components = [component_map[c['component_id']] for c in batch['inventory']['components']]
            label = f' for batch {index + 1}/{len(batches)}' if len(batches) > 1 else ''
            required = column_tasks(batch['results'])

            def validate(reply):
                validated = validate_semantics(reply, replace(inventory, components=components), results)
                for component in validated['components']:
                    described = {entry['column'] for entry in component.get('column_descriptions', [])}
                    missing = set(required.get(component['component_id'], {})) - described
                    if missing:
                        raise ValueError('Semantic response omitted column descriptions for ' + ', '.join(sorted(missing)))
                    cid = component['component_id']
                    if component_map[cid].kind in {'images', 'documents'} and cid not in batch['content_tasks']:
                        if component['hypotheses'] or component.get('content_evidence'):
                            raise ValueError('Only the designated component may summarize an image or document group')
                content_profile(batch['content_tasks'], validated['components'])

            if evidence_rows and all(c.kind == 'table' and c.component_id in required and
                                     len(c.source_ids) == 1 for c in components):
                reply = {'components': [table_semantics(source_map[c.source_ids[0]].relative_path,
                            c.component_id, required[c.component_id]) for c in components]}
                validate(reply)
            elif evidence_rows and len(components) == 1 and batch['content_tasks'] and (
                    task := next(iter(batch['content_tasks'].values())))['evidence'] and task['group'] in {
                        'images.extracted/images', 'splitted_dataset.extracted/splitted_dataset'}:
                summary = ('PNG files are identified by filename stem. The MedPix evidence table measures '
                           'their links to source descriptions and recorded modality labels.'
                           if task['kind'] == 'image.inspect' else
                           'The README describes the intended split design. The MedPix evidence table reports '
                           'the observed modality and location-category differences across splits. The quoted balance statement is the authors’ design claim; see the measured percentage-point ranges for its empirical assessment.')
                reply = {'components': [dict(component_id=components[0].component_id, measured_facts=[],
                            documented_claims=[], hypotheses=[summary], content_evidence=[1])]}
                validate(reply)
            else:
                if evidence_rows:
                    batch = {**batch, 'medpix_evidence': evidence_rows,
                             'summary_guidance': 'Attribute split design to the README. Use measured proportions for observed distributions. Image modality and subject labels come from linked descriptions.'}
                reply = ask('semantics', batch, label=label, validate=validate)
            validated = reply['components']
            # Publish complete JSON documents after the whole batch validates.
            with request_lock:
                for component in validated:
                    save_json(analysis / 'semantics' / (component['component_id'] + '.json'), component)
                checkpoint()
            return validated

        if limits.model_concurrency == 1 or len(batches) == 1:
            for index in range(len(batches)):
                semantic['components'].extend(interpret(index))
        else:
            with ThreadPoolExecutor(max_workers=limits.model_concurrency) as pool:
                # Submit one wave at a time so an error cannot launch the rest of the run.
                for start in range(0, len(batches), limits.model_concurrency):
                    stop = min(start + limits.model_concurrency, len(batches))
                    for components in pool.map(interpret, range(start, stop)):
                        semantic['components'].extend(components)
        validate_semantics(semantic, inventory, results)
        tasks = content_tasks(inventory.to_dict(), list(results.values()))
        save_json(analysis / 'content.json', content_profile(tasks, semantic['components']))
        # Finalized content is evaluated; a failure is recorded without a model repair.
        manifest['status'] = 'evaluating'
        progress.emit('artifacts', 'Saved metadata, interpretations, and replay recipes', detail=True)
        checkpoint()
        reproduction = replay(analysis, dataset_root=root, timeout=limits.execution_seconds,
            total_timeout=max(1, budget.remaining(evaluation=True) - min(60, limits.evaluation_seconds // 2)), progress=progress)
        save_json(analysis / 'evaluation/reproduction.json', reproduction)
        checkpoint()
        try:
            with progress.waiting('evaluation', 'Checking source preservation, metadata, evidence, and artifacts'):
                checks = _bounded_call(evaluate,
                    max(.1, budget.remaining(evaluation=True) - min(30, limits.evaluation_seconds // 4)),
                    analysis, dataset_root=root, reproduction=reproduction)
        except TimeoutError:
            checks = {'passed': False, 'checks': [{'check': 'evaluation_budget', 'passed': False,
                'detail': 'Deterministic evaluation time budget exhausted'}], 'automatic_revision': False}
        manifest['evaluation_failed'] = not checks['passed']
        progress.emit('evaluation', 'Deterministic checks passed' if checks['passed'] else 'Deterministic checks failed; no automatic revision', detail=True)
        save_json(analysis / 'evaluation/checks.json', checks)
        critique_context = {'inventory': inventory.to_dict(), 'metadata': list(results.values()),
                            'semantics': semantic, 'deterministic_evaluation': checks}
        try:
            if evidence_rows:
                write_report(analysis, manifest, checks, {})
                critique_context = {'report_markdown': (analysis / 'report.md').read_text(),
                                    'deterministic_evaluation': checks,
                                    'review_scope': 'Review the investigator’s accuracy against the supplied measurements and named checks. Distinguish claims made by the report from source quotations that the report tests. Assess how the report handles any discrepancy. Identify material errors or omissions, citing the relevant report statement.'}
            critique = ask('critique', critique_context, evaluation=True)
            if (set(critique) != {'judgment', 'concerns', 'acceptable'} or not isinstance(critique['judgment'], str)
                or not isinstance(critique['concerns'], list) or not all(isinstance(x, str) for x in critique['concerns'])
                or type(critique['acceptable']) is not bool):
                raise ValueError('Invalid fresh critique response')
        except Exception:
            critique = {'judgment': 'The model review was unavailable. See the model request logs for details.',
                        'concerns': [], 'acceptable': None}
        critique['label'] = 'model judgment, not independent ground truth'
        save_json(analysis / 'evaluation/critique.json', critique)
        incomplete = any(
            r['status'] != 'complete'
            and not (r['status'] == 'unsupported' and r['method'] == 'discovery.unsupported'
                     and r['inputs'] and all(
                         Path(source_map[sid].relative_path).suffix.lower() == '.m' for sid in r['inputs']))
            for r in manifest['results']
        ) or bool(manifest['errors'])
        unsupported = not manifest['results'] or all(r['status'] == 'unsupported' for r in manifest['results'])
        manifest['status'] = ('failed' if not checks['passed'] else 'unsupported' if unsupported else
                              'partial' if incomplete else 'complete')
        write_report(analysis, manifest, checks, critique)
    except KeyboardInterrupt:
        checkpoint()
        raise
    except Exception as error:
        manifest['failed_phase'] = progress.stage
        manifest['status'] = 'failed'
        manifest['errors'].append(f'{type(error).__name__}: {error}')
        checks = {'passed': False, 'checks': [{'check': 'pipeline_completion', 'passed': False, 'detail': str(error)}],
                  'automatic_revision': False}
        save_json(analysis / 'evaluation/checks.json', checks)
        write_report(analysis, manifest, checks, {})
    checkpoint()
    progress.emit('finished', f"Run {manifest['status']}; report saved to {analysis / 'report.md'}", detail=True)
    return manifest


def _validate_actions(response, components, sources, results):
    if set(response) != {'actions', 'recommendations'} or not isinstance(response['actions'], list):
        raise ValueError('Investigation must contain actions and recommendations')
    if not isinstance(response['recommendations'], list) or not all(isinstance(r, str) for r in response['recommendations']):
        raise ValueError('Recommendations must be strings')
    if len(response['actions']) > 20:
        raise ValueError('Too many model actions')
    for action in response['actions']:
        if not isinstance(action, dict):
            raise ValueError('Actions must be objects')
        if 'tool' in action:
            if set(action) != {'tool', 'component_id', 'parameters'} or action['tool'] not in TOOLS:
                raise ValueError('Invalid tool action')
            if action['component_id'] not in components or not isinstance(action['parameters'], dict):
                raise ValueError('Invalid component/parameters')
        else:
            if set(action) != {'python', 'question', 'input_ids', 'parameters', 'expected_outputs', 'evidence'}:
                raise ValueError('Invalid generated Python action')
            AnalysisRequest(action['question'], action['python'], action['input_ids'], action['parameters'], action['expected_outputs'])
            if not set(action['input_ids']) <= sources.keys() or not isinstance(action['evidence'], list) or not set(action['evidence']) <= results.keys():
                raise ValueError('Unknown generated-code source or evidence references')
            if type(action['parameters'].get('seed')) is not int:
                raise ValueError('Generated code must declare an integer seed')
            cleaning = action['parameters'].get('cleaning')
            if cleaning is not None:
                if (not isinstance(cleaning, dict) or set(cleaning) != {'component_id', 'operations', 'output'}
                    or cleaning['component_id'] not in components
                    or components[cleaning['component_id']].kind != 'table'
                    or not isinstance(cleaning['operations'], list)):
                    raise ValueError('Generated cleaning requires a table, operations, and output path')
                ArtifactRef('cleaning-output', cleaning['output'], 'application/vnd.apache.parquet')
                if not cleaning['output'].endswith('.parquet') or 'application/vnd.apache.parquet' not in action['expected_outputs']:
                    raise ValueError('Generated cleaned copies must declare Parquet output')
                if not set(components[cleaning['component_id']].source_ids) <= set(action['input_ids']):
                    raise ValueError('Generated cleaning must select the original table inputs')
            if any(word in action['python'] for word in ('pip install', 'uv add', 'conda install', 'ensurepip')):
                raise ValueError('Agent-directed package installation is prohibited')
            if len(action['python'].encode()) > 64000:
                raise ValueError('Generated program exceeds the code-size bound')
            try:
                syntax = ast.parse(action['python'])
            except SyntaxError:
                continue  # Syntax errors execute in Docker and can receive repairs.
            for node in ast.walk(syntax):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    modules = ([a.name for a in node.names] if isinstance(node, ast.Import)
                               else [node.module or ''])
                    if any(name.split('.')[0] in {'pip', 'ensurepip', 'venv'} for name in modules):
                        raise ValueError('Agent-directed package installation is prohibited')
                if isinstance(node, ast.Call):
                    words = set(' '.join(child.value for child in ast.walk(node)
                        if isinstance(child, ast.Constant) and isinstance(child.value, str)).split())
                    if words & {'pip', 'pip3', 'conda', 'uv'} and words & {'install', 'add'}:
                        raise ValueError('Agent-directed package installation is prohibited')
    return response['actions']


def _generated(action, inventory, root, analysis, manifest, budget, ask, context, progress):
    for attempt in range(3):
        key = fingerprint([action, attempt])
        relative = 'code/generated-' + key + '.py'
        seed = action['parameters']['seed']
        # The saved code contains the seed, so execution and replay use identical setup.
        code = f'import random\nrandom.seed({seed!r})\nimport numpy as np\nnp.random.seed({seed!r})\n' + action['python']
        (analysis / relative).write_text(code, encoding='utf-8')
        request = AnalysisRequest(action['question'], code, action['input_ids'], action['parameters'], action['expected_outputs'])
        prefix = 'results/custom-' + key
        with progress.waiting('execution', f'Running generated Python in Docker (attempt {attempt + 1}/3)'):
            result = execute(request, inventory=inventory, dataset_root=root, output_root=analysis / prefix,
                             timeout=min(budget.limits.execution_seconds, max(1, int(budget.remaining()))), image=manifest['image_id'])
        progress.emit('execution', f"Docker execution {result['status']}")
        cleaning = action['parameters'].get('cleaning')
        expected = None
        cleaning_evidence = {}
        if result['status'] == 'complete' and cleaning is not None:
            try:
                component = next(c for c in inventory.components if c.component_id == cleaning['component_id'])
                selected = [s for i in component.source_ids for s in inventory.sources if s.source_id == i]
                cleaning_evidence = {k: v for k, v in context()['documented_transformations'].items()
                                     if v['target_source_id'] in component.source_ids}
                with tempfile.TemporaryDirectory(prefix='d37-cleaning-policy-') as temporary:
                    expected = _bounded_call(_work, budget.remaining(), 'table.transform', component, selected,
                        {**component.selector, 'operations': cleaning['operations']}, str(root), temporary, cleaning_evidence)
                    if expected.status != 'complete':
                        raise ValueError('Unapproved cleaning policy: ' + '; '.join(expected.limitations))
                    artifact = next(a for a in expected.artifacts if a.media_type == 'application/vnd.apache.parquet')
                    produced = contained(analysis / prefix, cleaning['output'], must_exist=True)
                    if not compare_artifact(Path(temporary) / artifact.relative_path, produced, artifact.media_type):
                        raise ValueError('Generated cleaning disagrees with the validated policy; values were not published')
            except (OSError, ValueError, StopIteration) as error:
                result = {**result, 'status': 'failed', 'error': str(error), 'artifacts': []}
                shutil.rmtree(analysis / prefix, ignore_errors=True)
        save_json(analysis / 'logs' / ('execution-' + key + '.json'), result)
        if result['status'] == 'complete':
            artifacts = [{**item, 'execution_path': item['relative_path'],
                          'relative_path': prefix + '/' + item['relative_path']} for item in result['artifacts']]
            if expected is not None:
                normalized = 'cleaned/generated-' + key + '.parquet'
                os.replace(analysis / prefix / cleaning['output'], analysis / normalized)
                for artifact in artifacts:
                    if artifact['execution_path'] == cleaning['output']:
                        artifact['relative_path'] = normalized
            outputs = {}
            for item in artifacts[:10]:
                path = analysis / item['relative_path']
                outputs[item['execution_path']] = (read_json(path) if item['media_type'] == 'application/json'
                    and path.stat().st_size <= 64000 else {'sha256': item['sha256'], 'media_type': item['media_type']})
            component = (next(c for c in inventory.components if c.component_id == cleaning['component_id'])
                         if cleaning else next(c for c in inventory.components if action['input_ids'][0] in c.source_ids))
            measured = ToolResult('result_' + key, component.component_id, 'complete', action['input_ids'],
                'generated.python.cleaning' if expected else 'generated.python', action['parameters'],
                expected.coverage if expected else Coverage('sample', 'files', len(action['input_ids']), len(inventory.sources),
                         'selected inputs mounted; within-file coverage not established', seed),
                {**(expected.measurements if expected else {}), 'outputs': outputs, 'code_sha256': sha256(analysis / relative)},
                [ArtifactRef('artifact_' + key + '_' + str(i), item['relative_path'], item['media_type'])
                 for i, item in enumerate(artifacts)],
                limitations=['Generated-code outputs are reproducible computations, not independently verified ground truth.'])
            measured.validate_references(inventory)
            manifest['results'].append(measured.to_dict())
            manifest['jobs'].append({'kind': 'python', 'code_path': relative, 'code_sha256': sha256(analysis / relative),
                'question': action['question'], 'source_ids': action['input_ids'], 'parameters': action['parameters'],
                'expected_outputs': action['expected_outputs'], 'evidence': action['evidence'], 'artifacts': artifacts,
                'result': measured.to_dict(), 'cleaning': cleaning, 'cleaning_evidence': cleaning_evidence})
            return measured
        if attempt == 2:
            manifest['errors'].append('Generated execution failed after two repairs: ' + result['error'])
            return
        repair = ask('repair', {**context(), 'failed_action': action, 'error': result['error'], 'attempt': attempt + 1})
        actions = _validate_actions(repair, {c.component_id: c for c in inventory.components},
                                    {s.source_id: s for s in inventory.sources},
                                    {r['result_id']: r for r in manifest['results']})
        if len(actions) != 1 or 'python' not in actions[0]:
            raise ValueError('Execution repair must contain exactly one generated Python action')
        if any(actions[0][field] != action[field] for field in ('input_ids', 'parameters', 'expected_outputs')):
            raise ValueError('Execution repairs must preserve selected inputs, parameters, and output types')
        action = actions[0]
