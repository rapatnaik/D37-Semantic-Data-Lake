"""Docker-only generated-code execution and bounded artifact publication."""
import json
import base64
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import time
import uuid

from .io import contained, sha256
from .contracts import ArtifactRef

IMAGE = 'd37-agent-runtime:1'
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
MEDIA = {'.json': 'application/json', '.csv': 'text/csv', '.tsv': 'text/tab-separated-values',
         '.parquet': 'application/vnd.apache.parquet', '.png': 'image/png', '.txt': 'text/plain'}


def docker_environment():
    # Docker connection configuration only. Never forward host credentials into containers.
    return {k: v for k, v in os.environ.items() if k in {
        'PATH', 'HOME', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG',
        'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH', 'TMPDIR'}}


def prerequisites(image=IMAGE):
    try:
        result = subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'],
                                capture_output=True, text=True, timeout=10, env=docker_environment())
        if result.returncode:
            return None, 'Docker daemon unavailable; start Docker Desktop.'
        inspect = subprocess.run(['docker', 'image', 'inspect', image, '--format', '{{.Id}}'],
                                 capture_output=True, text=True, timeout=10, env=docker_environment())
        if inspect.returncode:
            return None, 'Pinned runtime image missing; run d37-agent --build-runtime.'
        return inspect.stdout.strip(), None
    except (OSError, subprocess.TimeoutExpired):
        return None, 'Docker executable/daemon unavailable.'


def build_runtime():
    runtime = Path(__file__).parent / 'runtime'
    subprocess.run(['docker', 'build', '-t', IMAGE, str(runtime)], check=True,
                   env=docker_environment(), timeout=600)
    image, error = prerequisites()
    if error:
        raise RuntimeError(error)
    return image


def _validate(path, media):
    if media == 'application/json':
        with path.open() as handle:
            json.load(handle, parse_constant=lambda x: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
    elif media == 'application/vnd.apache.parquet':
        import pyarrow.parquet as pq
        pq.read_metadata(path)
    elif media == 'image/png':
        from PIL import Image
        with Image.open(path) as image:
            image.verify()
    else:
        path.read_text(encoding='utf-8')


def execute(request, *, inventory, dataset_root, output_root, timeout=120,
            image=IMAGE, max_artifact_bytes=MAX_ARTIFACT_BYTES):
    request.validate()
    known = {s.source_id: s for s in inventory.sources}
    if not set(request.input_ids) <= known.keys():
        raise ValueError('Generated request references unknown source IDs')
    if not 0 < timeout <= 900:
        raise ValueError('Invalid execution timeout')
    image_id, error = prerequisites(image)
    if error:
        return {'status': 'failed', 'error': error, 'artifacts': [], 'log': ''}
    output_root = Path(output_root)
    if output_root.is_symlink() or (output_root.exists() and any(output_root.iterdir())):
        raise ValueError('Execution requires a dedicated empty output directory')
    output_root.parent.mkdir(parents=True, exist_ok=True)
    name = 'd37-' + uuid.uuid4().hex
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='d37-execution-') as temporary:
        stage = Path(temporary)
        program = stage / 'program'
        program.mkdir()
        runtime = program / 'runtime' / 'agents' / 'investigator'
        runtime.mkdir(parents=True)
        (runtime.parent / '__init__.py').write_text('')
        for module in Path(__file__).parent.glob('*.py'):
            shutil.copyfile(module, runtime / module.name)
        code_path = program / 'job.py'
        code_path.write_text(request.code, encoding='utf-8')
        code_path.chmod(0o444)
        (program / 'runner.py').write_text(
            "import json, runpy, time, traceback\n"
            "from pathlib import Path\n"
            "status = {'exit_code': 0}\n"
            "try:\n    runpy.run_path('/program/job.py', run_name='__main__')\n"
            "except BaseException as error:\n"
            "    if not isinstance(error, SystemExit) or error.code not in (None, 0):\n"
            "        traceback.print_exc()\n        status = {'exit_code': 1}\n"
            "Path('/tmp/d37-status.json').write_text(json.dumps(status))\n"
            "while True:\n    time.sleep(1)\n", encoding='utf-8')
        (program / 'collect.py').write_text('''import base64, json, os, stat, sys
from pathlib import Path
root = Path('/outputs')
records = []
total = 0
for directory, dirs, files in os.walk(root, followlinks=False):
    for name in dirs + files:
        path = Path(directory) / name
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode) or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise ValueError('Nonregular artifact or symlink refused')
    for name in sorted(files):
        path = Path(directory) / name
        if path.stat().st_nlink != 1:
            raise ValueError('Hardlinked artifact refused')
        total += path.stat().st_size
        if total > 64 * 1024 * 1024 or len(records) >= 1000:
            raise ValueError('Artifact publication bound exceeded')
        data = path.read_bytes()
        records.append({'path': path.relative_to(root).as_posix(),
                        'data': base64.b64encode(data).decode('ascii')})
json.dump(records, sys.stdout)
''', encoding='utf-8')
        stage.chmod(0o755)
        program.chmod(0o755)
        # Use a bounded tmpfs for writes, then docker cp after execution. No host
        # output mount exists, so symlink attacks cannot write to the host.
        command = ['docker', 'create', '--name', name, '--network', 'none', '--read-only',
                   '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                   '--pids-limit', '64', '--memory', '1g', '--memory-swap', '1g', '--cpus', '1',
                   '--user', '65534:65534', '--ulimit', 'nofile=128:128',
                   '--env', 'PYTHONHASHSEED=0', '--env', 'OMP_NUM_THREADS=1', '--env', 'OPENBLAS_NUM_THREADS=1',
                   '--log-driver', 'local', '--log-opt', 'max-size=1m', '--log-opt', 'max-file=1',
                   '--log-opt', 'compress=false',
                   '--tmpfs', '/tmp:rw,noexec,nosuid,size=64m,mode=1777',
                   '--tmpfs', '/outputs:rw,noexec,nosuid,size=64m,mode=1777',
                   '--entrypoint', 'python',
                   '--mount', f'type=bind,src={program},dst=/program,readonly']
        for source_id in request.input_ids:
            source = known[source_id]
            path = contained(dataset_root, source.relative_path, must_exist=True)
            if ',' in str(path):
                raise ValueError('Docker bind paths containing commas are unsupported')
            if source.sha256 is None or sha256(path) != source.sha256:
                raise ValueError('Source hash changed before execution')
            command += ['--mount', f'type=bind,src={path},dst=/inputs/{source_id}{path.suffix},readonly']
        command += [image_id, '-I', '/program/runner.py']
        artifacts = []
        try:
            created = subprocess.run(command, capture_output=True, text=True, timeout=min(timeout, 15), env=docker_environment())
            if created.returncode:
                raise RuntimeError('Docker create failed: ' + created.stderr[:2000])
            # stdout may be hostile/unbounded. Keep it in Docker's capped logs;
            # wait itself only prints an exit code.
            started = subprocess.run(['docker', 'start', name], capture_output=True, text=True,
                                     timeout=min(timeout, 15), env=docker_environment())
            if started.returncode:
                raise RuntimeError('Docker start failed: ' + started.stderr[:3000])
            while True:
                remaining = timeout - (time.monotonic() - start)
                if remaining <= 0:
                    raise subprocess.TimeoutExpired('generated Python', timeout)
                status = subprocess.run(['docker', 'exec', name, 'cat', '/tmp/d37-status.json'],
                                        capture_output=True, text=True, timeout=min(5, remaining),
                                        env=docker_environment())
                if status.returncode == 0:
                    break
                running = subprocess.run(['docker', 'inspect', '--format', '{{.State.Running}}', name],
                                         capture_output=True, text=True, timeout=min(5, remaining),
                                         env=docker_environment())
                if running.stdout.strip() != 'true':
                    raise RuntimeError('Container terminated before completion (resource limit or execution failure)')
                time.sleep(.2)
            logs = subprocess.run(['docker', 'logs', '--tail', '200', name], capture_output=True,
                                  timeout=10, env=docker_environment())
            log = (logs.stdout + logs.stderr)[-64000:].decode('utf-8', errors='replace')
            if json.loads(status.stdout).get('exit_code') != 0:
                raise RuntimeError('Generated code exited unsuccessfully: ' + log[-4000:])
            # Keep the container alive while copying the bounded tmpfs, then
            # remove it in finally. No writable host directory is mounted.
            copied = stage / 'published'
            copied.mkdir()
            # docker cp does not reliably expose tmpfs mounts. A read-only trusted
            # collector validates file kinds before streaming bounded bytes.
            copied_result = subprocess.run(['docker', 'exec', name, 'python', '-I', '/program/collect.py'],
                                           capture_output=True, timeout=15, env=docker_environment())
            if copied_result.returncode:
                raise RuntimeError('Cannot collect execution outputs: ' + copied_result.stderr[:1000].decode(errors='replace'))
            for record in json.loads(copied_result.stdout):
                path = contained(copied, record['path'])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(base64.b64decode(record['data'], validate=True))
            total = 0
            validated = []
            for path in sorted(copied.rglob('*')):
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode):
                    continue
                if not stat.S_ISREG(mode) or path.is_symlink() or path.stat().st_nlink != 1:
                    raise ValueError('Only regular, unlinked output artifacts may be published')
                media = MEDIA.get(path.suffix.lower())
                if media not in request.expected_outputs:
                    raise ValueError('Undeclared artifact type: ' + path.suffix)
                relative = path.relative_to(copied).as_posix()
                ArtifactRef('publication-validation', relative, media)
                if any(part.startswith('.') for part in Path(relative).parts):
                    raise ValueError('Hidden execution artifacts are not permitted')
                total += path.stat().st_size
                if total > max_artifact_bytes:
                    raise ValueError('Artifact size bound exceeded')
                _validate(path, media)
                validated.append((path, media))
            if not validated:
                raise ValueError('Generated code produced no declared artifacts')
            with tempfile.TemporaryDirectory(prefix='.d37-publication-', dir=output_root.parent) as publication:
                staged = Path(publication) / 'artifacts'
                staged.mkdir()
                for path, media in validated:
                    relative = path.relative_to(copied).as_posix()
                    target = contained(staged, relative)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
                    artifacts.append({'relative_path': relative, 'media_type': media, 'sha256': sha256(target)})
                if output_root.exists():
                    output_root.rmdir()  # Refuses nonempty targets; never overwrites existing artifacts.
                os.replace(staged, output_root)
            return {'status': 'complete', 'artifacts': artifacts, 'log': log,
                    'image_id': image_id, 'elapsed_seconds': time.monotonic() - start}
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            return {'status': 'failed', 'error': 'Execution timeout' if isinstance(error, subprocess.TimeoutExpired)
                    else str(error), 'artifacts': [], 'log': str(error)[-4000:], 'image_id': image_id}
        finally:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True,
                           timeout=15, env=docker_environment())
