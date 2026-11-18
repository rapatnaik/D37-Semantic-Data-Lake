# d37-agent

`d37-agent [dataset]` investigates a directory in batch mode; the default is the
current directory. Original files are referenced by relative path and SHA-256.
Outputs are written under `dataset/analysis/`.

## Setup

Use Python 3.12 or 3.13 for the investigator and standalone replay environment.
The standard-library discovery/contracts and legacy assignment entry points
retain their existing Python requirement. Start Docker Desktop or a local engine:

```sh
uv sync --locked --extra investigator
uv run --locked --extra investigator d37-agent --build-runtime
uv run --locked --extra investigator --env-file .env d37-agent /path/to/dataset
```

Set `NRP_KEY` through the environment or an explicitly selected env file. The
default model is `gpt-oss`, through the existing NRP endpoint. `--model` selects
another model. Optional `NRP_REASONING_EFFORT=low` is supported for models that
accept it. `D37_NRP_ENDPOINT` replaces the endpoint (HTTPS required except for
localhost tests). `NRP_CACHE_SALT` is forwarded when set and never saved.

Exit codes: 0 = `complete`, 2 = `partial` or `unsupported`, 1 = `failed`.
Missing libraries, credentials, Docker, exhausted budgets, failed execution and
failed evaluation cannot appear as a fully successful run. An adverse fresh
critique yields `partial` even when deterministic checks pass. Critique is model
judgment, not independent ground truth.

## Pipeline and artifacts

Discovery and initial measurements precede model-selected tools/generated Python,
final profiles and semantics, artifact generation, Docker reproduction, read-only
deterministic evaluation, and a fresh-context NRP critique. Failed evaluation
does not automatically revise finalized data, code, or interpretations.

```text
analysis/
  pyproject.toml, uv.lock       # pinned standalone environment
  notebook.py                  # executable marimo replay without model calls
  report.md                    # measurements, recommendations and evaluation
  manifest.json, inventory.json
  cleaned/                     # normalized Parquet derivatives
  metadata/                    # profiles with table compatibility wrapper
  semantics/                   # exact measured values, quoted claims, hypotheses
  results/                     # measurements, extracted text, custom outputs
  plots/                       # histograms and previews
  code/                        # generated code and bundled reusable runtime
  evaluation/                  # checks, replay comparison, fresh critique
  logs/                        # model contexts/replies, execution attempts
  history/                     # previous run records and artifacts
```

Hidden entries, `analysis/`, known credential/cache names, symlinks, and marked
replay outputs are excluded. Unsupported files remain inventoried. Filename
exclusions do not detect secrets embedded in arbitrary files; intentionally
select a dataset directory.

## Public tools

```python
result = run_tool(
    "table.inspect", component=component_ref, sources=source_refs,
    parameters={"sheet": "patients"},
    context=ExecutionContext(Path(dataset_root), Path(output_root)),
)
result.validate_references(inventory)
```

Import `run_tool` and `ExecutionContext` from `agents.investigator.tools`.
Operations return validated `ToolResult` objects with references, parameters,
coverage, measurements, artifacts, and explicit limitations. Unknown parameters
fail. Tools measure and transform without inventing dataset-specific policy.

| Tools | Behavior |
| --- | --- |
| `table.inspect` | CSV/TSV, Parquet, `.xlsx` sheets, JSON arrays/JSONL records; schema, missingness, distributions, duplicates, candidate keys |
| `table.sample` | Seeded bounded row sample with sampled coverage |
| `table.plot` | Numeric histogram with selected column and 1–100 bins |
| `table.relationships` | Candidate same-name column relationships; model actions select `target_component_id`; never joins |
| `table.write`, `table.transform` | Normalized Parquet, validated conversions, documented missing-code replacement, change records |
| `image.inspect`, `image.summary` | PNG/JPEG/TIFF dimensions, channels, frames, dtype and intensities; multi-source components support collection summaries |
| `image.preview` | Bounded preview derivative; original pixels stay unchanged |
| `document.extract` | TXT/Markdown, PDF pages, DOCX paragraphs/tables; section/page references and labeled text derivatives |

CSV/TSV normalization preserves lexical identifiers such as `001`, literal `NA`,
blank fields and blank records. Profiles count blanks without rewriting them.
Numeric parsing is a separate measurement from stored dtype. Malformed field
counts and duplicate headers fail instead of silently discarding data.
Normalized logical values are checked before publication.

Excel sheets become separate components. Image measurements default to 32 frames
(configurable to 128), 20 million pixels per frame, and a 256 MiB input file bound.
Bounds and omitted content appear in coverage/status. No OCR or native microscopy
decoding is supported. PDF reading-order uncertainty, empty/image-only pages,
page limits, and omitted DOCX drawings/headers are reported.

## Cleaning and generated code

Conversions must preserve values and significant string representations.
Imputations, deletions, outlier treatment, joins and ambiguous conversions remain
recommendations. Automatic missing-code replacement requires a declaration in
an extracted document, for example:

```text
D37_MISSING_CODES: {"source":"patients.csv","column":"age","values":[-999]}
```

The coordinator retains its source ID, reference, and exact quote, then supplies
a validated evidence ID to the model. Requested replacements must match it.
Free-form documentation supports recommendations until policy is stated
explicitly; the model cannot authorize changes by asserting evidence exists.

Generated Python supports larger analyses and separate `results/` artifacts.
For automatic cleaning it declares `parameters.cleaning` with `component_id`,
`operations`, and the output Parquet path. Its cleaned values must exactly match
an independently executed documented/lossless policy before publication under
`cleaned/`. The same policy governs both generated code and reusable tools.
Repairs preserve selected inputs, parameters, and declared output types.
Generated JSON values can be referenced as evidence with their code hash, seed,
source selection, and coverage limitations. Interpretations separate exact
measured values, documented quotations, and hypotheses.

Generated code runs only in Docker: selected inputs/programs are read-only;
network and host credentials are absent; no writable host directory is mounted.
Containers run as UID 65534, drop capabilities, use `no-new-privileges`, a read-only
root, one CPU, 1 GiB memory, 64 PIDs, bounded logs, and bounded tmpfs outputs.
A trusted collector rejects links/nonregular files and validates declared output
formats before publication. There is no host fallback. Package-install requests
are rejected and no install tool is exposed. The curated stack is pinned in
`runtime/uv.lock`, exported requirements contain hashes, and the base image is
digest-pinned. Execution allows the original attempt plus two repairs; code and
logs from every attempt remain saved.

## Resume and limits

Matching finalized runs are reused without model requests. Source hashes,
configuration, code, host library versions and Docker image identify matching
work. Changed runs are archived; unchanged measured components may be reused
after artifact verification. Atomic checkpoints and an OS lock support interrupted
writers. Saved valid model responses and spent requests/time remain accounted for.

Corrupted finalized outputs fail an audit without regeneration. Failed
deterministic evaluation remains failed on resume. `--no-resume` explicitly
requests a new run. Operational failures such as failed API calls or previously
absent credentials can resume matching work.

Defaults: 900 seconds, four local workers, one custom-code worker, two maximum
concurrent model calls, 30 total requests including critique. Evaluation reserves
120 seconds and one request. Configure limits with `--seconds`, `--local-workers`,
`--code-workers`, `--model-concurrency`, `--model-requests`,
`--evaluation-seconds`, and `--execution-seconds`; concurrency cannot exceed the
documented maxima.

## Standalone replay

The generated project bundles its runtime and makes no new model calls:

```sh
cd /path/to/dataset/analysis
uv sync --locked
uv run --locked python notebook.py
# Interactive view of the same executable notebook:
uv run --locked marimo edit notebook.py
```

The notebook verifies source hashes, reruns saved operations/code through Docker
into a separate temporary directory, compares measurements/artifacts, and loads
saved interpretations and critique. Set `D37_DATASET_ROOT` to relocate original
inputs. Changed/missing sources fail before execution. The repository checkout
is not needed, and finalized outputs are never overwritten.

The exact manifest image ID must be locally available. Transfer it with Docker
image save/load when moving machines. The exported project also contains the
pinned Dockerfile, lock and hashed requirements; a differently identified rebuild
is a changed execution environment.

The installed CLI also supports:

```sh
d37-agent --replay /path/to/analysis --output /empty/replay/directory
```

## Verification

```sh
uv run --locked --extra investigator python -m unittest discover -s tests/investigator -v
uv run --locked --extra investigator python -m unittest discover -s tests/acceptance -v
# Real Docker and a built image are required; absence is a failure, never a skip.
uv run --locked --extra investigator python -m unittest discover -s tests/docker -v
# Explicit opt-in, real NRP credentials, synthetic data only:
NRP_REASONING_EFFORT=low uv run --locked --extra investigator --env-file .env python -m unittest discover -s tests/live -v
```

Tests use real tiny format fixtures with independently specified expected
values. Docker pipeline tests substitute model responses only at the HTTP
boundary. Legacy compatibility is checked through an isolated copy of the
unchanged `run_pipeline.py --offline` workflow.

Implementation references: [Docker controls](https://docs.docker.com/engine/containers/run/),
[uv projects](https://docs.astral.sh/uv/guides/projects/),
[NRP API](https://nrp.ai/documentation/userdocs/ai/llm-managed/api-access/),
[NRP reasoning](https://nrp.ai/documentation/userdocs/ai/llm-managed/client-configs/),
[pandas](https://pandas.pydata.org/docs/reference/api/pandas.read_excel.html),
[Pillow](https://pillow.readthedocs.io/en/stable/reference/Image.html),
[pypdf](https://pypdf.readthedocs.io/en/stable/user/extract-text.html),
[python-docx](https://python-docx.readthedocs.io/en/latest/user/quickstart.html).
