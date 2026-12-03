# D37 project context

Last updated: November 19, 2026.

## Project and scope

DSC 180A Capstone D37: a semantic data lake project. Jacob's work centers on
semantic extraction from measured metadata. The repository contains both the
original assignment agents/integration workflow and the newer batch directory
investigator. Preserve compatibility with the original entry points.

The current objective is a batch agent that analyzes a dataset directory,
produces traceable interpretations, executes reproducible analyses, and saves
an evaluated standalone `analysis/` project. Keep the CLI easy to run and quiet
enough to follow. Jacob has asked to skip implementation quizzes.

## Report language

**Metadata** describes the measured contents of a dataset, including file types,
record counts with explicit units, and file sizes.

**Semantic representation** explains every table column in plain language and
gives one description per image class or document group. When a meaning is inferred, give the
reason briefly and identify any detail the evidence leaves open.

> **Reader:** What does a ventricular mask mark?
> **Analyst:** Its filename identifies it as a mask of a selected region.
> Identifying the tissue in that region requires further evidence.

Each dataset has its own **Metadata** section followed by its **Semantic
representation**. An original table and its cleaned version belong to one
dataset. Show their metadata side by side and report row counts per version.
Describe shared columns once, identify version-specific columns, and include units
or category keys when documented. Cite a shared source once for a group of definitions.
Without a dictionary, infer column meanings from the exact header and up to three
observed values, state the evidence, and flag unknown units, code mappings, or formulas.
For image groups use file names, documentation, and measured properties. The model
does not receive pixels. For document groups use excerpts from representative files.
Current grouping uses the containing folder for images and folder plus format for
documents. Root-level files are treated as standalone groups.

## Running the investigator

The primary command is `d37_agent`; `d37-agent` is a compatibility alias.
With no arguments it analyzes the current directory. Useful options:

```sh
d37_agent
d37_agent --path /path/to/dataset
d37_agent --verbose
d37_agent --quiet --json
d37_agent --fresh
```

Setup and the full option list are documented in `docs/d37-agent.md`. The local
editable uv tool installation already points at this repository, so source
changes are picked up without reinstalling. New dependency changes can require
refreshing the tool installation.

Credentials belong in the ignored `.env`, never source code or this file.
User configuration remembers the env-file path rather than copying the key.
The default provider is NRP's `gpt-oss` at
`https://ellm.nrp-nautilus.io/v1/chat/completions`.

Docker must be running and the pinned runtime image must exist. Setup command:
`d37_agent --build-runtime`. Generated Python executes inside Docker with
restricted resources, no network or credentials, and read-only inputs. There
is no host execution fallback.

## Implementation map

- `agents/investigator/cli.py`: CLI, configuration, output, exit codes.
- `pipeline.py`: discovery, measurements, model phases, checkpoints, evaluation.
- `discovery.py`, `contracts.py`, `tools.py`: input inventory, contracts, reusable tools.
- `model.py`: NRP request boundary, budgets, prompts, evidence validation.
- `model_context.py`: phase-specific metadata summaries and reversible short IDs.
- `tls.py`: verified TLS using native trust and bundled public CA roots.
- `policy.py`: explicit documented/lossless transformation policy.
- `execution.py`, `replay.py`: isolated execution and deterministic reproduction.
- `project.py`, `report.py`, `evaluation.py`: standalone artifacts, Markdown rendering, and checks.
- `agents/investigator/runtime/`: pinned Docker/replay environment.

Paths above are relative to the repository, with module filenames under
`agents/investigator/` unless otherwise stated. Read `README.md`,
`docs/d37-agent.md`, and `docs/d37-agent-validation.md` for fuller details.

## Pipeline behavior and boundaries

The main sequence is discovery, local measurements, normalized table exports,
model investigation/actions, semantic interpretation, Docker replay,
deterministic checks, and fresh model critique. Saved results include provenance,
coverage, limitations, model/execution logs, metadata, semantics, a report, and
a standalone replay notebook/environment.

Original data stays unchanged. Automatic cleaning requires the supported
documented/lossless policy; uncertain changes remain recommendations. Do not
automatically impute, delete rows, treat outliers, or join sources. Exact claims
are checked against measured values or document quotations. A model critique
is judgment, not independent ground truth. Failed evaluation remains visible;
it does not trigger an automatic revision loop.

Runs checkpoint work and can reuse compatible saved work. Previous runs are
preserved under `analysis/history/`. Code/environment/config changes can
invalidate reuse. Do not delete a user's saved analysis to troubleshoot a run.

Microscopy boundaries: native LIF decoding and OCR are not claimed. Mask
alignment is unresolved; mask coverage must not be described as an established
fibrosis percentage.

## Recent fixes and current troubleshooting state

1. Bare `d37_agent`, grouped flags, progress, configuration, bounded transport
   retries, and phase-specific timeout reporting were implemented.
2. Progress now defaults to stage summaries and 30-second heartbeats.
   `--verbose` adds per-file details and 10-second heartbeats. Final status and
   report path print once. The human-readable summary lists all three outcome
   categories and highlights the current one. JSON and exit codes retain the
   distinct unsupported status. Certificate failures are not retried.
3. TLS troubleshooting found ordinary DNS redirecting NRP to `stop.fsflt.net`,
   with a WebFilter/FlashStart certificate. Verified encrypted DNS returned the
   real NRP service. The exact source of filtering was not established. Do not
   bypass certificate verification or trust a blocking-page certificate.
4. A subsequent user run reached NRP and failed with HTTP 400. With explicit
   user authorization, one resend confirmed:
   `Input length (733267) exceeds model's maximum context length (131072).`
   This established that connectivity worked for that request.
5. HTTP errors now expose a bounded provider explanation and redact the API
   token if echoed. Retry classification still uses the actual HTTP status.
6. Model requests use compact measurements, exact cited facts, short document
   quotes, and reversible request-local IDs. Large semantic requests batch
   components. The semantic phase also sends bounded examples for every profiled
   column and representative excerpts for document groups. Full provenance
   remains saved locally.
7. Semantic validation rejects omitted columns and missing image/document group
   descriptions. The retry receives the omission details. If the model still
   omits required descriptions, the run fails explicitly. Old artifacts remain readable.
8. Pass status comes from deterministic checks and required coverage. An
   inventoried unsupported MATLAB script can coexist with a complete run when
   its limitation is disclosed. Analysis errors and unsupported data can yield
   partial status. The **Independent review** section includes the second model’s
   assessment and concerns as advisory feedback.

**Next verification:** Run the current code against an authorized dataset and
confirm the saved semantic artifacts and rendered report contain descriptions
for every profiled column and one per image or document group. The current
changes passed 43 acceptance tests and local task/rendering checks, but have
not been verified against a fresh live model response. Automatic approval review
blocked an agent-initiated coffee rerun because it would send dataset samples to
the configured model provider. Preserve existing run artifacts.

## Validation

Earlier metadata-reduction checks: 41 acceptance tests, 11 original investigator
tests, and 14 real-Docker tests passed (66 total). A separate real loopback TLS
test previously verified unknown-CA rejection and explicit-CA acceptance.
Docker tests replace model responses only at the HTTP boundary; they do not
prove live model reliability. Earlier synthetic live smoke validation is
documented separately in `docs/d37-agent-validation.md`.

```sh
uv run --locked --extra investigator python -m unittest discover -s tests/acceptance -v
uv run --locked --extra investigator python -m unittest discover -s tests/investigator -v
uv run --locked --extra investigator python -m unittest discover -s tests/docker -v
uv run --locked --extra investigator python -m unittest discover -s tests/network -v
```

Legacy integration remains available via `uv run --locked python run_pipeline.py --offline`.

## Working tree care

Recent local commits:

- `ac8e1c0`: compact phase-specific model metadata.
- `223a3b5`: bounded NRP HTTP error details.
- `c9ae680`: compact CLI progress and native TLS trust.
- `bde4b6c`: simplified CLI and progress.

Check actual Git status before edits; this snapshot can become stale. There are
unrelated local edits in `.gitignore`, untracked report/LaTeX files under
`evaluation/`, semantic outputs under `outputs/semantic_agent_profiles/`, and
the user's real untracked `analysis/` run. Preserve them. Do not stage unrelated
files, push changes, expose credentials, or overwrite the user's run artifacts.

This file is intentionally local and ignored by Git.
