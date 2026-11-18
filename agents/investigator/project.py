"""Self-contained, locked replay project generation."""
import mimetypes
import os
from pathlib import Path
import shutil

from .io import fingerprint, read_json, sha256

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
        ids = job['source_ids'] if job else [s.source_id for s in inventory.sources]
        records.append({'artifact_id': artifact_ids.get(relative, 'artifact_' + fingerprint(relative)),
            'relative_path': relative, 'sha256': sha256(path),
            'media_type': media_types.get(relative) or mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
            'inputs': ids, 'source_fingerprints': {s.source_id: s.sha256 for s in inventory.sources if s.source_id in ids},
            'code_version': code_version, 'tool_version': '1', 'parameters': job['parameters'] if job else {},
            'coverage': job.get('result', {}).get('coverage') if job else None,
            'status': job.get('result', {}).get('status', 'complete') if job else 'complete'})
    return records


def write_report(analysis, manifest, checks, critique):
    inventory = read_json(Path(analysis) / 'inventory.json')
    sources = {s['source_id']: s['relative_path'] for s in inventory['sources']}
    lines = ['# Dataset investigation', '', 'Status: **' + manifest['status'] + '**', '',
             'Run: `' + manifest['run_id'] + '`', '',
             'Original inputs are referenced by path and SHA-256. Normalized tables and extracted text are derivatives.', '',
             '## Coverage', '']
    for result in manifest.get('results', []):
        label = ', '.join(sources.get(i, i) for i in result['inputs'])
        lines.append('- ' + label + ': ' + result['status'] + ' — ' + result['method'])
        lines.extend('  - ' + item for item in result['limitations'])
        measurement = result['measurements']
        if 'row_count' in measurement:
            lines.append(f"  - {measurement['row_count']} rows; {measurement.get('duplicate_row_count', 0)} duplicate rows.")
            for column, profile in measurement.get('columns', {}).items():
                lines.append(f"  - `{column}`: {profile['dtype']}; {profile['null_count']} null/blank values; {profile['unique_count']} distinct non-null values.")
        if 'width' in measurement:
            lines.append(f"  - {measurement['width']} × {measurement['height']}; {measurement['channels']} channels; {measurement['frame_count']} frames.")
        if 'character_count' in measurement:
            lines.append(f"  - {measurement['character_count']} extracted characters; {measurement['word_count']} words.")
        for change in measurement.get('changes', []):
            lines.append(f"  - Transformation `{change['operation']['operation']}`: {change['changed_count']} changed values.")
    lines += ['', '## Saved interpretations', '']
    for path in sorted((Path(analysis) / 'semantics').glob('*.json')):
        semantic = read_json(path)
        for claim in semantic.get('documented_claims', []):
            lines.append('- Documented claim (' + sources.get(claim['source_id'], claim['source_id'])
                         + ', ' + claim['reference'] + '): ' + claim['quote'])
        for hypothesis in semantic.get('hypotheses', []):
            lines.append('- Hypothesis: ' + hypothesis)
    lines += ['', '## Recommendations', ''] + ['- ' + value for value in manifest.get('recommendations', [])]
    lines += ['', '## Deterministic evaluation', '']
    lines += ['- ' + c['check'] + ': ' + ('passed' if c['passed'] else 'FAILED: ' + c.get('detail', ''))
              for c in checks.get('checks', [])]
    lines += ['', '## Fresh model critique', '', 'Model judgment; not independent ground truth.', '',
              critique.get('judgment', 'Critique unavailable.'), '']
    lines += ['- ' + concern for concern in critique.get('concerns', [])]
    lines += ['', '## Limitations', '', 'No OCR or native microscopy decoding. Associations and uncertain changes remain recommendations.',
              'Replay verifies saved transformations and artifacts; it does not regenerate semantic interpretations.', '']
    lines.extend('- ' + error for error in manifest.get('errors', []))
    (Path(analysis) / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
