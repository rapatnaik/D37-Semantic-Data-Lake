# Acceptance boundaries

The original 11 discovery/contract tests remain unchanged in `tests/investigator`.
The initial acceptance delivery failed for actual missing capabilities, without
expected-failure markers, placeholders, or implementation substitutes.

Run in the locked investigator environment:

```sh
uv run --locked --extra investigator python -m unittest discover -s tests/acceptance -v
uv run --locked --extra investigator python -m unittest discover -s tests/docker -v
```

The deterministic suite uses real CSV/TSV, JSON/JSONL, Parquet, Excel sheets,
PNG/JPEG/TIFF frames, text/image-only PDF, DOCX and plain-text fixtures with
independently specified expected values. It covers preservation, documented
transformations, distributions, plots, previews, candidate relationships,
corrupt files, extraction limits, request budgets, semantic evidence, evaluation,
and source verification. Fixtures and derivatives are temporary.

The explicitly selected Docker suite requires the real daemon and built image.
Model responses are substituted only at the HTTP boundary. Tests cover input
and network isolation, absent container credentials, timeouts, publication,
cleaning, generated analysis, two-repair limits, mixed-format CLI artifacts,
replay, changed-input invalidation, interruption recovery, and corruption without
revision. Missing Docker fails; there is no host-execution fallback or silent skip.

`tests/live` is separately selected coverage against real NRP using synthetic
inputs. See [operating instructions](../../docs/d37-agent.md) for setup and replay.
