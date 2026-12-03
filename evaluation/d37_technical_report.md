# DSC 180A D37: Agent Design, Metadata Extraction, and Evaluation

*Implementation inspected on November 6, 2026. Results below distinguish previously saved evaluations from the read-only verification performed for this report.*

## 1. Agent design

The implemented system combines deterministic metadata extraction, LLM-based column interpretation, and reference-based evaluation. Its current configuration contains two cleaned datasets: **heart**, with 297 rows and 16 columns, and **cardio**, with 1,000 rows and 15 columns. The metadata agent measures each table’s structure and values. The semantic agent sends those measurements to an external NRP model and saves a semantic profile for each column. The integration pipeline coordinates these stages and evaluates their outputs against human dictionaries, selected EDA findings, and manually supplied judgments. Only the semantic generation stage uses an LLM. [Implementation: `DATASETS`, `run_metadata_agent()`, `run_semantic_agent()`, and `main()` in [agent_integration.py](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:26).]

**Table 1. Component inputs, outputs, and LLM use.**

| Component | Purpose and inputs | Outputs | LLM use |
|---|---|---|---|
| Metadata extraction agent | Profiles a CSV loaded with pandas; uses DuckDB for a second calculation of selected statistics. A separate function compares two DataFrames. | Dataset dimensions; column types, missingness, distinct counts, samples, summaries, candidate keys; same-name value-overlap summaries. | None. |
| Semantic extraction agent | Interprets metadata JSON, using column names and measured values as context. Human dictionaries and EDA notes are not supplied to the prompt. | In batch mode, one numbered JSON file per dataset containing five semantic fields per column. Single-column mode returns response text. | One external NRP request per dataset in batch mode, or one request for a selected column. |
| Integration and evaluation pipeline | Coordinates configured cleaned/raw CSVs, metadata profiles, live or saved semantic profiles, dictionary JSON, and manually encoded references. | Regenerated metadata JSON and a numbered evaluation JSON containing summaries, individual findings, and relationship results. | Invokes the semantic agent in live mode; no model call in offline mode or scoring. |

```mermaid
flowchart TD
    E["Human EDA notebooks<br/>cleaning and findings"] --> C["Cleaned CSVs<br/>heart: 297 × 16; cardio: 1,000 × 15"]
    C --> M["Metadata agent<br/>pandas + DuckDB; candidate keys"]
    M --> J["Metadata JSON<br/>outputs/agent_integration/metadata/"]
    J --> P["Semantic agent<br/>one compact table prompt per dataset"]
    P --> N["EXTERNAL NRP CALL<br/>gpt-oss baseline<br/>chat/completions endpoint"]
    N --> V["Parse JSON and validate structure"]
    V --> S["Saved semantic profiles<br/>test_NNN_heart.json + test_NNN_cardio.json"]
    S --> L["Select latest complete semantic run<br/>offline mode starts here for semantics"]
    C --> R["Same-name column comparison<br/>distinct-value overlap"]
    C --> Q["Evaluation<br/>statistics, raw issues, semantics, relationships"]
    M --> Q
    L --> Q
    R --> Q
    D["Human dictionary JSON<br/>units and code descriptions"] --> Q
    E --> F["Manually encoded EDA_FACTS"]
    F --> Q
    H["MANUAL_REVIEW: test_001 meanings<br/>CROSSWALK and CODE_OVERRIDES"] --> Q
    A["Original/raw CSVs"] --> U["Metadata agent<br/>raw-data profiling"]
    U --> Q
    Q --> O["Numbered evaluation JSON<br/>outputs/agent_integration/test_NNN_evaluation_results.json"]
```

**Figure 1. Implemented architecture and evaluation boundaries.** The integration path regenerates metadata before either live generation or offline semantic reuse. The standalone semantic command instead reads `outputs/metadata/` by default. Human references enter evaluation; they are not model inputs. EDA findings are transcribed into Python constants rather than extracted automatically from notebooks. The external request includes metadata, including sample values, rather than an entire CSV. Source: [metadata_agent.py](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/metadata_agent.py), [semantic_agent.py](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/semantic_agent.py), and [agent_integration.py](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py).

The current output is **column-level semantic profiling**. There is no implemented generation of table descriptions, shared-entity definitions, or LLM-generated cross-source relationships. Relationship proposals come from deterministic same-name matching. The requested three-dataset scope therefore remains incomplete: only two datasets are configured. **[Team confirmation: insert the original assignment citation and identify the intended third dataset.]** These extensions should be described as remaining work, not completed functionality.

## 2. Metadata extraction

`extract_metadata(path)` loads a CSV with `pd.read_csv()` and relies on pandas datatype and missing-value inference rather than a supplied schema. It records the input path, row count, column count, and a dictionary indexed by column name. Each column receives its pandas datatype, null count, null percentage rounded to two decimal places, an all-missing indicator, a non-null distinct count, and up to five non-null sample values. Samples are the first available values, not random or representative samples. Missingness follows the CSV reader’s default parsing; domain-specific placeholders such as cholesterol recorded as zero are not automatically recognized. [Source: [metadata_agent.py, `extract_metadata()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/metadata_agent.py:7).]

For numeric columns, the function calculates minimum, maximum, mean, and median after dropping nulls; it emits `None` for these statistics when no values remain. For nonnumeric columns, it records the five most frequent non-null values and their counts, with values converted to string keys. This branch depends on storage datatype, not semantic meaning. Consequently, numerically encoded categories such as `sex`, `slope`, and `thal` receive numerical summaries but no category-frequency table. Their means are computationally valid summaries of codes, but do not establish clinical meaning or a meaningful category ordering. Rare levels can remain invisible in the exported profile.

`sql_profile(df)` opens a DuckDB connection, registers the DataFrame as `dataset`, and queries each column. SQL calculates null count as `COUNT(*) - COUNT(column)` and distinct count with `COUNT(DISTINCT column)`. Numeric columns additionally receive `MIN`, `MAX`, `AVG`, and `MEDIAN`. Column identifiers are double-quoted, with embedded quotes escaped. The connection is closed after profiling, and `extract_metadata()` stores each result under the corresponding column’s `sql_profile` field. This supplies a second calculation path over the same pandas-loaded data; it is not a separately ingested source or a declared database schema. [Source: [metadata_agent.py, `sql_profile()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/metadata_agent.py:64).]

`primary_keys(df)` proposes every individual column whose values are unique and entirely non-null. The observed candidates are `patient_id` for heart and `patientid` for cardio. These are **inferred candidate keys for the inspected data**, not declared or enforced database constraints. The function does not examine composite keys, business meaning, future uniqueness, or foreign-key relationships. In particular, the heart EDA creates `patient_id` from the original row index. Its uniqueness supports row identification within that dataset, not identity matching to another source. [Sources: [metadata_agent.py, `primary_keys()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/metadata_agent.py:116); [heart EDA, “Data cleaning”](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/EDA/heart_disease.ipynb).]

`possible_relationships(df1, df2)` examines only exact column-name intersections. For each common name, it forms sets of unique non-null values and reports the number of shared values and each dataset’s distinct count. It returns every same-name column, without requiring a minimum overlap. It does not match synonyms, resolve differing category encodings, check units, assess join cardinality, or establish entity identity. `export_metadata(metadata, output_path)` creates parent directories and writes indented JSON, replacing an existing file at that path. [Sources: [metadata_agent.py, `possible_relationships()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/metadata_agent.py:133) and [`export_metadata()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/metadata_agent.py:156).]

## 3. Semantic extraction

`load_metadata()` reads the metadata JSON. In **single-column mode**, `build_column_context()` includes the dataset path, row count, all table-column names, the selected column name, and its full metadata entry. `build_column_prompt()` adds the requested output fields and evidence rules. `interpret_column()` sends the prompt and returns the model’s response as text. The command-line interface requires both a profile path and a column name, or neither; single-column mode prints the response without applying the batch parser or saving a numbered profile. [Source: [semantic_agent.py, `load_metadata()` through `interpret_column()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/semantic_agent.py:17).]

In **batch mode**, `run_batch()` processes sorted `*_metadata.json` files. `build_table_prompt()` includes the dataset path, row count, candidate keys, and all column profiles. It removes each column’s `sql_profile` because those measurements duplicate the pandas statistics already supplied. Compact JSON serialization further reduces prompt size. One request per dataset gives the model the full set of column profiles together and avoids repeating table context in separate requests for every column. This is an implementation choice; the repository does not establish that it improves accuracy or latency relative to column-by-column generation. [Source: [semantic_agent.py, `build_table_prompt()` and `run_batch()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/semantic_agent.py:65).]

`request_completion()` posts a JSON payload containing the selected model and one user message to `https://ellm.nrp-nautilus.io/v1/chat/completions`, with a 120-second timeout. It reads the first returned message’s content. The configured default is **`gpt-oss`**, and `--model` permits an alternative model identifier. This is the baseline selected in the implementation; no comparative evidence establishes optimality. The source does not set a temperature, seed, or explicit output-token limit, and it does not implement retries. It obtains `NRP_KEY` from the process environment, raises an error if absent, and places the key in a bearer authorization header. The Python code does not load `.env` itself; README commands use `uv --env-file` to populate the environment. No secret file was read for this report. [Sources: [semantic_agent.py, `request_completion()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/semantic_agent.py:46); [README.md](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/README.md).]

**Table 2. Semantic output fields and validation.**

| Field | Intended content | Batch validation |
|---|---|---|
| `description` | Explanation of the column’s meaning; uncertain interpretations should be hypotheses. | String. |
| `semantic_type` | Semantic classification of the column. | String; no controlled vocabulary. |
| `unit` | Measurement unit, or unknown. | String or JSON `null`. |
| `evidence` | Statements identifying support in the supplied metadata. | List of strings. |
| `needs_verification` | Interpretations or details requiring confirmation. | List of strings. |

The shared `RULES` instruct the model to state a claim as fact only when supplied metadata directly supports it, label ambiguous interpretations as hypotheses, and place unresolved details in `needs_verification`. Column names, observed ranges, and sample values can suggest meanings; they usually cannot establish the mapping between an integer code and a clinical category. Human dictionaries and cleaning notes are absent from the prompt, so any such mapping requires caution. [Source: [semantic_agent.py, `FIELDS` and `RULES`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/semantic_agent.py:9).]

`parse_columns()` strips an optional outer Markdown code fence, parses JSON, requires exactly the input column-name set, and validates each required field’s presence and type. Additional fields inside a column entry are not rejected. Empty strings/lists and arbitrary semantic-type labels can pass. This is **structural validation**, not factual verification: it does not check whether evidence is accurate, a unit is supported, code labels are correct, or uncertainty is adequately expressed. The saved `test_001` profiles illustrate this distinction: they use inconsistent semantic-type vocabularies and include unsupported interpretations despite having valid structure. [Sources: [semantic_agent.py, `parse_columns()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/semantic_agent.py:84); [test_001 heart profile](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/semantic_agent_profiles/test_001_heart.json); [test_001 cardio profile](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/semantic_agent_profiles/test_001_cardio.json).]

Batch results contain `dataset`, `model`, and `columns`. The agent first stages all validated dataset results in a temporary directory, then chooses the next available test number. It reserves that number using a lock directory and publishes files using hard links, avoiding replacement of existing numbered results. All datasets in a batch share the same prefix, such as `test_002_heart.json` and `test_002_cardio.json`. Publication occurs one file at a time, so staging does not guarantee an atomic multi-file transaction. The current directory contains complete `test_001` and `test_002` pairs, all labeled `gpt-oss`; the `test_002` files were untracked at inspection. Profiles do not record a generation timestamp, prompt version, metadata hash, or resolved model version. [Source: [semantic_agent.py, `run_batch()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/semantic_agent.py:107); [saved profiles directory](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/semantic_agent_profiles).]

## 4. Knowledge integration and evaluation

### Pipeline execution and saved-run selection

`run_pipeline.py` changes the working directory to the repository root, adds it to Python’s import path, and invokes `agents.agent_integration.main()`. `DATASETS` supplies each dataset’s cleaned CSV, original CSV, and human dictionary path. `run_metadata_agent()` always regenerates metadata into `outputs/agent_integration/metadata/`; `run_relationships()` compares every configured dataset pair. Live mode calls the semantic batch generator using that metadata directory. Offline mode skips generation and reuses saved semantic files. [Sources: [run_pipeline.py](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/run_pipeline.py); [agent_integration.py, pipeline functions](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:92).]

Both modes use `latest_semantic_run()` to select the highest test number with filenames covering all configured dataset keys. This completeness check is based on filenames, not matching metadata hashes or model settings. Offline reuse therefore does not establish that a profile was generated from the current CSV contents, and `--model` does not filter saved-run selection. There is no command-line option to pin a semantic run. With the files currently present, offline selection returns **semantic `test_002`**. The existing comparison document’s statement that offline mode evaluates `test_001` describes an earlier file state.

`main()` writes evaluation results to the next `test_NNN_evaluation_results.json` in `outputs/agent_integration/`. Each result records a UTC completion timestamp, the selected `semantic_run`, dataset evaluations, and relationship scores. Evaluation numbers and semantic numbers are independent. Unlike semantic batch publication, evaluation numbering has no lock reservation. [Source: [agent_integration.py, `main()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:342).]

### Automated measurements, heuristics, and manual judgments

`check_metadata()` reloads each cleaned CSV and recalculates null counts, distinct counts, and numeric minimum, maximum, mean, and median with pandas. It compares these against both pandas and DuckDB profile entries using relative and absolute tolerances of `1e-9`. Four additional checks compare row/column counts with the loaded table and manually encoded EDA dimensions. Expected-key inclusion is reported separately. The 380-check total does **not** validate every exported field: datatype labels, null percentages, all-missing flags, sample values, and nonnumeric frequency tables are not part of that count. The recalculation also shares pandas parsing and aggregation behavior with the implementation. [Source: [agent_integration.py, `close()` and `check_metadata()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:139).]

`check_raw_issues()` profiles the original CSVs and compares results with a fixed list in `EDA_FACTS`. Exact expected null counts are classified as detected. Zero minima make disguised-zero and undocumented-code issues visible, but do not identify their meanings or frequencies. Rare levels are checked against `frequent_values`, which numeric columns lack. There is no implemented cross-column analysis for the cholesterol/target association. Thus, these categories measure whether selected EDA findings are exposed by metadata, not general anomaly-detection performance. [Source: [agent_integration.py, `EDA_FACTS` and `check_raw_issues()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:43).]

Semantic meaning judgments are manually supplied. `check_semantic()` looks up exceptions in `MANUAL_REVIEW` and labels every other column `correct` by default; it does not automatically compare description meaning with the dictionary’s `meaning` text. Unit and code comparisons are text heuristics. `canonical_unit()` normalizes selected typography and recognizes a small set of unit patterns. `parse_codes()` reads explicit mappings, ranges, and some positional lists from prose. `labels_match()` accepts token-set containment or Jaccard overlap of at least 0.5 after limited normalization. A manual `CODE_OVERRIDES` entry changes partial/mismatched results for cardio `cholesterol_missing` to a match. These rules can miss paraphrases, accept incomplete labels, and overlook extra unsupported code claims. [Source: [agent_integration.py, `canonical_unit()` through `check_semantic()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:204).]

An evaluation row is an error if its manual meaning verdict is not correct, its unit is mismatched/unsupported, or its codes are partial/mismatched. Missing units and unstated codes are not included in this error condition. A column is considered uncertainty-flagged whenever `needs_verification` is nonempty; the evaluator does not check whether the uncertainty addresses the actual error. Accordingly, “errors flagged by the agent” is a column-level overlap measure, not proof that the model diagnosed its own mistake. [Source: [agent_integration.py, `check_semantic()` and `evaluate_dataset()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:271).]

### Verified saved results

The three saved evaluation files—`test_001`, `test_002`, and `test_003`—all record **`semantic_run: 1`** and identical dataset results. Table 3 summarizes those saved evaluations; it does not describe three independent LLM generations. [Sources: [evaluation 001](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/agent_integration/test_001_evaluation_results.json), [evaluation 002](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/agent_integration/test_002_evaluation_results.json), [evaluation 003](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/agent_integration/test_003_evaluation_results.json).]

**Table 3. Saved evaluation outcomes for semantic `test_001`.**

| Measure | Heart | Cardio | Combined interpretation |
|---|---:|---:|---|
| Cleaned dimensions | 297 × 16 | 1,000 × 15 | Two datasets, 31 columns. |
| Metadata checks passed | 196/196 | 184/184 | 380/380 selected checks. |
| Expected candidate key found | Yes | Yes | Within-dataset uniqueness and non-nullness. |
| Raw issues: detected / visible / missed | 2 / 0 / 2 | 0 / 2 / 1 | 2 detected, 2 visible, 3 missed among 7 selected issues. |
| Manual meaning verdicts: correct / partial | 14 / 2 | 13 / 2 | 27/31 correct (87.1%); 4 partial; none labeled incorrect. |
| Code-comparison results | 8 match, 1 partial | 7 match, 1 mismatch | 15/17 scored entries match under the parser and override. |
| Unit-comparison results | 5 match | 4 match, 1 hedged guess | 9 match labels and 1 hedged guess; not 9 verified physical units. |
| Error columns with any verification flag | 2/2 | 1/2 | 3/4 under the evaluator’s error definition. |
| Same-name relationships | — | — | 3/14 reference pairs recovered; all 3 are in the manual crosswalk. |

The unit denominator requires care. Heart `oldpeak` receives `match` because the dictionary says its unit is not stated and the model returns `null`; this is agreement about uncertainty. Cardio `oldpeak` receives `hedged_guess` for “mm (hypothesized)” against an unspecified reference unit. Therefore, the nine match labels include eight recognized unit matches and one unspecified-unit agreement. Some unit text also describes a threshold, such as fasting blood sugar, rather than the physical unit of the stored binary code. [Sources: [`compare_unit()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:213); [heart dictionary](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/data_dictionaries/heart_disease_metadata.json); [cardio dictionary](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/data_dictionaries/cardiovascular_disease_dataset_metadata.json).]

**Table 4. Manually recorded meaning problems in semantic `test_001`.**

| Column | Saved interpretation and reference discrepancy |
|---|---|
| Heart `thal` | Calls the variable thalassemia; the human dictionary identifies a thallium stress-test result. The supplied category labels agree with the dictionary. |
| Heart `num` | Offers vessel count 0–3 as one interpretation and disease score as another; the reference describes angiographic disease status, with 0 versus 1–4 indicating absence versus presence. |
| Cardio `slope` | A positional list assigns upsloping, flat, downsloping, and unknown to 0–3; the reference leaves 0 undocumented and assigns the three slope labels to 1–3. |
| Cardio `noofmajorvessels` | Adds “with significant narrowing,” which the dictionary does not support, and leaves `needs_verification` empty. |

Source: [`MANUAL_REVIEW`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:75), the two `test_001` profiles, and the human dictionaries. These are reference-relative judgments, not independently established clinical truth.

### Run-specific review caveat

The earlier caveat remains present: **`REVIEWED_RUN = 1`, and `MANUAL_REVIEW` contains judgments for semantic `test_001`**. For another run, `main()` prints a warning but still evaluates it with the same judgments. It does not stop, invalidate the meaning score, or request a fresh review. Calls to `check_semantic()` outside `main()` do not receive that warning. Consequently, with the same column set, later model or prompt changes can receive the same 27-correct/4-partial meaning totals even when descriptions change. Unit/code scores may change, while the combined error count mixes current heuristic results with stale manual verdicts.

This is relevant to the current `test_002` profiles: cardio `slope` no longer gives the same positional code list, and `noofmajorvessels` no longer contains “significant narrowing.” Those textual changes are not evidence of a newly measured accuracy improvement. No saved evaluation references semantic `test_002`, and no new manual meaning review was performed for this report. **[Team confirmation: review every column of test_002, identify the reviewer and rubric, and associate verdicts with that exact run before comparing generations.]** [Sources: [`main()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:342); [test_002 cardio](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/semantic_agent_profiles/test_002_cardio.json); [test_002 heart](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/outputs/semantic_agent_profiles/test_002_heart.json).]

### Column correspondence versus patient-level integration

`CROSSWALK` manually specifies 14 concept-level pairs. `check_relationships()` converts same-name results into pairs and compares their membership with that crosswalk; the score does not use the reported value-overlap counts. It recovers `age`, `oldpeak`, and `slope`, and misses 11 differently named pairs, including `sex`/`gender` and `trestbps`/`restingBP`. Their observed shared distinct-value counts are 41, 40, and 3, respectively. These results support a narrow schema-correspondence baseline, not automatic semantic alignment or compatible coding. For example, the dictionaries give chest pain codes 1–4 in heart and 0–3 in cardio. [Sources: [`CROSSWALK` and `check_relationships()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:64); human dictionaries.]

The inclusion of `patient_id`/`patientid` in the manual crosswalk means only that both columns serve an identifier role. Heart’s identifier is a generated source-row index. No inspected artifact establishes a shared identifier namespace, matched patient records, or a validated patient-level join. Overlapping ages or category codes do not provide such evidence. **[Team confirmation: supply independent linkage provenance and validation before claiming that the datasets contain joinable patients.]**

### Limitations, remaining work, and verification record

The human references have incomplete coverage and unresolved meanings. The heart dictionary omits `patient_id`; `check_semantic()` nevertheless labels it correct through its default rule and skips its absent unit/code reference. Both dictionaries leave uncertainty around `oldpeak` units, and cardio `slope = 0` remains undocumented. The existing comparison document describes one reviewer, but the code stores neither reviewer identity nor a versioned review rubric. Familiar heart-disease names and codes may also allow the model to use prior knowledge. The saved outputs are consistent with that possibility, but do not establish training-data exposure or quantify how accuracy would change on unfamiliar data. [Sources: human dictionaries; [evaluation/agent_comparison.md](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/evaluation/agent_comparison.md); [`check_semantic()`](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/agents/agent_integration.py:271).]

The comparison document proposes frequency counts for low-cardinality numeric columns, structured code mappings, a controlled semantic-type vocabulary, and additional reference context. These remain proposed improvements. Supplying dictionaries during generation would also change the evaluation task from metadata-only inference to reference-assisted interpretation and should be reported separately. Adding a third dataset, table descriptions, shared entities, and model-generated relationships would extend the current scope; no such implementation was found in the inspected pipeline. **[Team confirmation: document the accepted scope and evaluation protocol for these extensions.]**

For this report, a read-only Python check was run with the existing environment using `.venv/bin/python -B`. It called `extract_metadata()` and `check_metadata()` on both cleaned CSVs, obtaining 196/196 and 184/184 checks. Regenerated metadata matched both saved metadata directories after excluding the dataset-path string. `parse_columns()` accepted all four saved semantic profiles against their corresponding column sets. `evaluate_dataset()` was called in memory with explicitly loaded semantic `test_001`; each dataset result exactly matched all three saved evaluation files. `run_relationships()` and `check_relationships()` reproduced the three matched pairs, and `latest_semantic_run()` returned 2. Direct pandas counts confirmed heart’s 4 missing `ca`, 2 missing `thal`, 4 instances of `restecg = 1`, and 18 of `thal = 6`; cardio’s 53 zero cholesterol values and 180 instances of `slope = 0`; and that all 53 zero cholesterol rows have `target = 1`.

These checks verify current calculations and reproduce stored scoring for a fixed semantic input. They are not new LLM experiments or a fresh manual review. Neither `run_pipeline.py` nor either notebook was executed; no saved evaluation or profile was rewritten, no live LLM request was made, and `.env` was not read. The saved notebooks were inspected as supporting evidence: [test_metadata.ipynb](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/notebooks/test_metadata.ipynb) demonstrates metadata inspection and exports, while [agent_integration_tests.ipynb](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/notebooks/agent_integration_tests.ipynb) contains assertions for statistics, coverage, parsing helpers, relationship membership, and repeat evaluation of a fixed saved semantic run. Its stored reproducibility result concerns deterministic evaluation, not repeated model generation. The declared agent environment is Python ≥3.11 with pandas and DuckDB in [pyproject.toml](/Users/jacob/projects/hw/D37-Semantic-Data-Lake/pyproject.toml).
