# Implementation validation — 2026-11-18

Work was performed on `jacob-implementation`, based on `analysis_agent`.
Existing `.gitignore`, report, and saved-semantic-output edits were preserved.

The acceptance suite was introduced before implementation. Its first 12 tests
failed for actual missing discovery, CLI, tools, evaluation, and replay behavior.
No expected failures or placeholder passes were used. The original 11 tests
remain unchanged and pass.

Validation performed with the locked investigator environment:

- **11 original tests:** discovery and contract compatibility.
- **30 deterministic acceptance tests:** real supported-format fixtures,
  corrupt files, missingness, distributions, lexical preservation, transformations,
  images/frames, previews/plots, documents/extraction limits, model budgets,
  evidence validation, and code/environment fingerprints.
- **9 real-Docker tests:** selected/read-only inputs, absent credentials,
  blocked network, timeouts, invalid/link artifact rejection, atomic publication,
  documented tool and generated cleaning, refusal of unapproved generated
  changes, repair limits, mixed-format CLI artifacts, replay, interrupted resume,
  changed-input/config invalidation, unsupported semantic claims, corrupted
  metadata, and replay mismatches without revision. Model responses were
  substituted only at the external HTTP boundary.
- **Live NRP smoke:** real synthetic-data run through measurement, artifact
  generation, Docker reproduction, deterministic evaluation, and fresh critique.
  The explicit `tests/live` test passed. Earlier attempts exposed a provider
  timeout and an invalid quotation; these failed visibly. Phase-specific prompts
  and an exact evidence catalog improved citation reliability without relaxing
  validation. A separate valid run correctly reported `partial` when its critique
  raised documentation concerns.
- **Standalone notebook:** generated `analysis/` environment installed from its
  own lockfile, then `python notebook.py` executed from outside the repository
  with `PYTHONPATH` removed. Exit 0, real Docker replay, no new model requests.
- **Legacy pipeline:** `run_pipeline.py --offline` ran in an isolated copy using
  the saved first semantic run. All 196 heart and 184 cardio metadata checks
  passed. Original datasets and saved outputs were untouched.
- Both uv lockfiles validated; Python compilation and changed-file whitespace
  checks passed.

The Docker image was built locally from a digest-pinned base and hashed package
requirements. Replay requires the exact recorded image ID; moving machines
requires transferring that image as described in the operating instructions.

Live model output remains nondeterministic: invalid citations, API failures,
or negative critique are surfaced, never converted to a fully successful run.
Natural-language cleaning policy remains a recommendation until stated as an
explicit supported declaration. No OCR, native microscopy decoding, automatic
imputation/deletion/outlier treatment, or automatic joins are claimed.

## CLI follow-up

The primary command is now `d37_agent`, installed as a user-level uv tool with the
investigator extra and constraints exported from the lock. `d37-agent` remains
an alias. One-time configuration saves only the existing env-file path.

The follow-up checks include 36 deterministic acceptance tests, the unchanged
11 original tests, and 12 real-Docker tests. They cover grouped help, named
dataset selection, credential-file preservation, JSON/stdout separation, quiet
mode, actual ten-second heartbeats, transient request retries and their budgets,
phase-specific timeout errors, and Ctrl-C exit 130 with resumed work.

The user's same synthetic sample was rerun using only `d37_agent` from its data
directory. Model requests, replay, and deterministic evaluation completed with
visible stage timings. It correctly returned `partial` when a model-requested
non-nullable conversion encountered a missing value; the original data stayed
unchanged. The prior timed-out run remains in `analysis/history/`.
