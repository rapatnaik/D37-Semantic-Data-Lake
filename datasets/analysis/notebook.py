import marimo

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
