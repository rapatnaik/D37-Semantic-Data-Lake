# d37_agent

`d37_agent` investigates a directory in batch mode; the default is the
current directory. Original files are referenced by relative path and SHA-256.
Outputs are written under `dataset/analysis/`.

## Setup

Use Python 3.12 or 3.13 for the investigator and standalone replay environment.
The standard-library discovery/contracts and legacy assignment entry points
retain their existing Python requirement. Start Docker Desktop or a local engine:

```sh
uv tool install --editable '.[investigator]' --python 3.13
d37_agent --configure --env-file "$PWD/.env"
d37_agent --build-runtime
```

This installs the command on your user PATH. Configuration remembers only the
absolute path to your existing env file, under `~/.config/d37-agent/config.json`
(or `$XDG_CONFIG_HOME`). The key is not copied into configuration or reports.
`--config FILE` or `D37_CONFIG_FILE` selects a different configuration file.
Environment variables take precedence over env-file values. An explicit
`--reasoning-effort` overrides the configured environment for that invocation.
Only NRP-related variables are read, with interpolation disabled; the CLI does
not automatically search a dataset for an env file.

For an installation with the exact transitive versions in the repository lock,
export constraints before installing:

```sh
uv export --extra investigator --locked --no-emit-project --no-hashes -o /tmp/d37-constraints.txt
uv tool install --editable '.[investigator]' --python 3.13 --constraints /tmp/d37-constraints.txt
```

After the one-time setup, everyday use is:

```sh
cd /path/to/dataset
d37_agent
# Alternatively:
d37_agent --path /path/to/dataset
d37_agent --path /path/to/dataset --model-timeout 300
```

The previous `d37-agent` spelling and positional dataset path remain supported.
`--help` groups common options, setup, replay and resource limits. `--version`
shows the installed package version. `--fresh` aliases `--no-resume`, `--workers`
aliases `--local-workers`, and `--timeout` aliases the total `--seconds` budget.

Progress defaults to compact stage summaries on stderr. Long steps emit a
heartbeat every thirty seconds. `--verbose` (`-v`) enables per-file details and
ten-second heartbeats. The final status and report path are printed once.
`--json` keeps the final result machine-readable on stdout;
`--quiet` suppresses progress, and the two can be combined. Ctrl-C saves the
latest checkpoint and exits 130, so the same command can resume matching work.

Set `NRP_KEY` through the environment or the selected env file. The
default model is `gpt-oss`, through the existing NRP endpoint. `--model` selects
another model. The CLI defaults to low reasoning for `gpt-oss`; use
`--reasoning-effort medium` or `NRP_REASONING_EFFORT` to change it.
`D37_NRP_ENDPOINT` replaces the endpoint (HTTPS required except for
localhost tests). `NRP_CACHE_SALT` is forwarded when set and never saved.

Exit codes: 0 = `complete`, 2 = `partial` or `unsupported`, 1 = `failed`.
Missing libraries, credentials, Docker, exhausted budgets, failed execution and
failed evaluation cannot appear as a fully successful run. An adverse fresh
critique yields `partial` even when deterministic checks pass. Critique is model
judgment, not independent ground truth.

## Pipeline and artifacts

Before discovery, the agent searches the selected dataset directory and its
subdirectories for `.zip` files. It extracts each archive into a sibling
`<archive-stem>.extracted/` folder and inventories the extracted files. Original
archives are kept and unchanged archives reuse their extracted folders. If a ZIP
changes, move its existing extracted folder aside before running again.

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
  content.json                 # group summaries with excerpts and source citations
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

D37 measures up to 12 images per folder, including images directly in the
dataset root. `--image-sample-size N` changes that limit. Selection ranks the
SHA-256 IDs derived from relative paths and is repeatable for the same paths.
Images with recognized filename extensions outside the sample are inventoried
by name, size, and timestamp without opening them. Replay checks their recorded
size and timestamp. Sampled images are content-hashed and replayed.

The image group profile and report list the sample size, mean file size,
mean width and height, and channel counts observed among successfully measured
files. File-level measurements and calibration cover the selected images.
Image widths and heights use pixels. Horizontal and vertical calibration are
reported independently in µm/px with all readings and their sources, including
conflicts. D37 reads ImageJ TIFF calibration tags and physical sizes from
unambiguous single-series OME-TIFF metadata. For documentation, a line in an
extractable file can identify an image using its path relative to the document
folder or dataset root. For example:

```text
Masks/sample.tif: X=0.5 µm/px, Y=0.25 µm/px
```

An undocumented axis is unknown. Generic DPI gives print or display density.

Document counts measure the saved extracted text. PDF coverage lists which
pages yielded text. Each document group supplies up to three example files,
with up to three disjoint excerpts spanning the beginning, middle, and end
of each file's extracted text. The group profile records the excerpt's file,
location, and exact character range. Image summaries cite inventory paths,
embedded descriptions, or passages in associated documents.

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

Model requests use phase-specific summaries while saved metadata and validation
retain the full evidence. Investigation omits duplicate successful table exports,
hashes/timestamps, value frequencies, row samples, numeric parse distributions,
and per-frame statistics. It retains component coverage, reader limitations,
table shapes/types/missingness, image dimensions, and short document excerpts.
Semantics interprets image and document groups once each and processes up to 8 components per request and runs two requests in
parallel by default. Use `--model-concurrency 1` for sequential calls. Each batch uses the same
run-wide time and request budgets, and a transient failure retries the affected
batch. The saved semantics cover every measured component. Each batch receives up to
three distinct exact facts per component and two short exact quotes per document
instead of another copy of every profile. Critique receives evaluation totals
and every failed check rather than repeated successful artifact checks.
Each request uses reversible short reference IDs, restored before validation or
Python execution; saved provenance IDs and source paths remain unchanged.
Summaries explicitly state their limits: omitted details do not establish
absence. Full metadata remains available in the local artifacts.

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
120 seconds and one request. Each model request defaults to a 240-second socket
timeout; `--model-timeout` changes it. Transient connection errors, timeouts,
and HTTP 429/502/503/504 allow one retry by default, configurable with
`--model-retries 0` through `2`. Every attempt consumes a request and run time;
retries cannot escape the total budget. Invalid model JSON/evidence, rejected
cleaning, and failed deterministic evaluation do not trigger transport retries.
Timeout failures identify their phase and retain completed work for resume.
Certificate-validation failures are permanent configuration/network failures
and are not retried. The NRP client uses native system trust plus a pinned public
CA bundle, with hostname and certificate verification always enabled. An
explicit `SSL_CERT_FILE`/`SSL_CERT_DIR` can add an administrator-approved CA.
A DNS redirect to a filtering/blocking service requires correcting that route
or its allowlist; trusting the blocking service's certificate does not restore
the NRP API. Detailed exceptions remain in the report and `--verbose` output.
Configure other limits with `--seconds`, `--local-workers`,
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
d37_agent --replay /path/to/analysis --output /empty/replay/directory
```

## Verification

```sh
uv run --locked --extra investigator python -m unittest discover -s tests/investigator -v
uv run --locked --extra investigator python -m unittest discover -s tests/acceptance -v
# Real Docker and a built image are required; absence is a failure, never a skip.
uv run --locked --extra investigator python -m unittest discover -s tests/docker -v
# Real loopback TLS test (requires openssl):
uv run --locked --extra investigator python -m unittest discover -s tests/network -v
# Explicit opt-in, real NRP credentials, synthetic data only:
NRP_REASONING_EFFORT=low uv run --locked --extra investigator --env-file .env python -m unittest discover -s tests/live -v
```

Tests use real tiny format fixtures with independently specified expected
values. Docker pipeline tests substitute model responses only at the HTTP
boundary. Legacy compatibility is checked through an isolated copy of the
unchanged `run_pipeline.py --offline` workflow.

Implementation references: [Docker controls](https://docs.docker.com/engine/containers/run/),
[uv projects](https://docs.astral.sh/uv/guides/projects/),
[uv tool installation](https://docs.astral.sh/uv/guides/tools/),
[explicit env-file parsing](https://bbc2.github.io/python-dotenv/reference/),
[native TLS trust](https://truststore.readthedocs.io/en/latest/),
[NRP API](https://nrp.ai/documentation/userdocs/ai/llm-managed/api-access/),
[NRP reasoning](https://nrp.ai/documentation/userdocs/ai/llm-managed/client-configs/),
[pandas](https://pandas.pydata.org/docs/reference/api/pandas.read_excel.html),
[Pillow](https://pillow.readthedocs.io/en/stable/reference/Image.html),
[pypdf](https://pypdf.readthedocs.io/en/stable/user/extract-text.html),
[python-docx](https://python-docx.readthedocs.io/en/latest/user/quickstart.html).
