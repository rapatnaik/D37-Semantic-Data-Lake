"""Self-contained, locked replay project generation."""
import mimetypes
import os
from pathlib import Path
import shutil

from .io import fingerprint, read_json, sha256
from .report import write_report
from .tools import VERSION

DIRECTORIES = ('cleaned', 'metadata', 'semantics', 'results', 'plots', 'code', 'evaluation', 'logs', 'history')


def export_runtime(analysis):
    analysis = Path(analysis)
    package = Path(__file__).parent
    runtime = package / 'runtime'
    for directory in DIRECTORIES:
        (analysis / directory).mkdir(parents=True, exist_ok=True)
    for name in ('pyproject.toml', 'uv.lock'):
        shutil.copyfile(runtime / name, analysis / name)
    target = analysis / 'code/runtime/agents/investigator'
    target.mkdir(parents=True, exist_ok=True)
    (target.parent / '__init__.py').write_text('')
    for module in package.glob('*.py'):
        shutil.copyfile(module, target / module.name)
    shutil.copytree(runtime, target / 'runtime', dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('.venv', '__pycache__'))
    (analysis / 'notebook.py').write_text('''import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")

@app.cell
def _():
    import json
    import os
    import sys
    from pathlib import Path
    import marimo as mo
    project = Path(__file__).resolve().parent
    sys.path.insert(0, str(project / "code/runtime"))
    from agents.investigator.replay import replay
    return json, os, project, mo, replay

@app.cell
def _(mo):
    mo.md("""# Dataset analysis replay
    Original inputs are referenced, never copied. Their SHA-256 hashes are checked
    before execution. Saved measurements, normalized copies, and plots rerun in
    Docker into a separate temporary directory. No model calls are made.
    Set D37_DATASET_ROOT to relocate the original inputs. The exact runtime image
    ID recorded in manifest.json must be available locally.
    """)
    return

@app.cell
def _(json, mo, project):
    saved_report = (project / "report.md").read_text()
    saved_critique = json.loads((project / "evaluation/critique.json").read_text())
    mo.vstack([mo.md(saved_report), mo.md("## Saved model judgment"), saved_critique])
    return

@app.cell
def _(os, project, replay):
    comparison = replay(project, dataset_root=os.environ.get("D37_DATASET_ROOT"))
    if not comparison["passed"]:
        raise RuntimeError("Replay mismatch; inspect " + comparison["output_root"])
    comparison
    return

if __name__ == "__main__":
    app.run()
''', encoding='utf-8')


def artifact_records(analysis, inventory, jobs, code_version):
    owners = {a['relative_path']: job for job in jobs for a in job.get('artifacts', [])}
    media_types = {a['relative_path']: a['media_type'] for job in jobs for a in job.get('artifacts', [])}
    artifact_ids = {a['relative_path']: a['artifact_id'] for job in jobs
                    for a in job.get('result', {}).get('artifacts', [])}
    fingerprints = {s.source_id: s.sha256 for s in inventory.sources}
    components = {c.component_id: c.source_ids for c in inventory.components}
    records = []
    paths = []
    for directory, dirs, files in os.walk(analysis, followlinks=False):
        dirs[:] = [name for name in dirs if not name.startswith('.') and name not in {'history', '__pycache__', 'logs'}]
        paths.extend(Path(directory) / name for name in files)
    for path in sorted(paths):
        relative = path.relative_to(analysis).as_posix()
        if not path.is_file() or path.is_symlink() or any(part.startswith('.') or part == '__pycache__'
                                                         for part in Path(relative).parts):
            continue
        if relative == 'manifest.json' or relative.startswith(('history/', 'logs/')):
            continue
        job = owners.get(relative)
        directory = path.parent.name
        if job:
            ids = list(job['source_ids'])
            if job.get('tool', '').startswith('image.'):
                ids.extend(item['source']['source_id'] for readings in job.get('evidence', {}).values()
                           for item in readings)
        elif directory == 'metadata' and path.stem in components:
            result = read_json(path)['tool_result']
            ids = list(result['inputs'])
            for measurement in result['measurements'].get('images', [result['measurements']]):
                ids.extend(item['source']['source_id'] for axis in measurement.get('calibration', {}).values()
                           for item in axis['readings'])
        elif directory == 'semantics' and path.stem in components:
            ids = list(components[path.stem])
            ids.extend(claim['source_id'] for claim in read_json(path)['documented_claims'])
        elif directory == 'results':
            # Workers may have published files whose jobs have not yet been recorded.
            continue
        else:
            ids = list(fingerprints)
        ids = list(dict.fromkeys(ids))
        records.append({'artifact_id': artifact_ids.get(relative, 'artifact_' + fingerprint(relative)),
            'relative_path': relative, 'sha256': sha256(path),
            'media_type': media_types.get(relative) or mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
            'inputs': ids, 'source_fingerprints': {sid: fingerprints[sid] for sid in ids if fingerprints[sid] is not None},
            'code_version': code_version, 'tool_version': VERSION if job and job['kind'] == 'tool' else '1',
            'parameters': job['parameters'] if job else {},
            'coverage': job.get('result', {}).get('coverage') if job else None,
            'status': job.get('result', {}).get('status', 'complete') if job else 'complete'})
    return records
