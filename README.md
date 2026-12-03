# D37 Dataset Investigator

`d37_agent` is a command-line agent that turns a directory of unfamiliar data into a documented, reproducible analysis. Give it a folder of tables, images, or documents. It inventories the files, calculates profiles, and uses a model hosted by the National Research Platform (NRP) to interpret the findings and propose follow-up analyses. It runs generated Python in Docker and checks the saved results by replaying the analysis and validating the outputs.

Start with the generated `analysis/report.md`. It summarizes measurements, possible interpretations, and validation results. The agent keeps original inputs in place and records their SHA-256 hashes. Normalized tables, plots, extracted text, and other derivatives go under `analysis/`.

| Input | Examples of what the agent measures or extracts |
| --- | --- |
| CSV, TSV, Parquet, XLSX, JSON records, JSONL | Schema, missing values, distributions, duplicates, and candidate keys |
| PNG, JPEG, TIFF | Dimensions, channels, frames, intensity summaries, and previews |
| TXT, Markdown, PDF, DOCX | Text with page or section references |

## Install

Use macOS or Linux with [uv](https://docs.astral.sh/uv/getting-started/installation/) and a running [Docker Engine or Docker Desktop](https://docs.docker.com/get-started/get-docker/). The commands below select Python 3.13 through uv. To start a new investigation, you also need an [NRP API key](https://nrp.ai/documentation/userdocs/ai/llm-managed/api-access/).

### From a GitHub tag

Once a release is published, replace `TAG` with its tag from the [Releases page](https://github.com/rapatnaik/D37-Semantic-Data-Lake/releases). Git must be available for this installation method.

```sh
uv tool install --python 3.13 'd37-semantic-data-lake[investigator] @ git+https://github.com/rapatnaik/D37-Semantic-Data-Lake.git@TAG'
d37_agent --version
```

### From a downloaded ZIP or Git checkout

On GitHub, open the branch or tag that contains this README and choose **Code → Download ZIP**, or clone that revision. Open a terminal in the extracted folder or checkout, next to `pyproject.toml`.

```sh
uv tool install --python 3.13 '.[investigator]'
d37_agent --version
```

### From a release wheel

If the release includes a `.whl` file under **Assets**, download it and run this command from the download directory. Use the filename for the version you downloaded.

```sh
uv tool install --python 3.13 'd37-semantic-data-lake[investigator] @ ./d37_semantic_data_lake-0.1.0-py3-none-any.whl'
d37_agent --version
```

The `investigator` extra installs the dependencies used by the CLI, including the file readers. uv installs the command into an isolated environment. If your shell cannot find it, run `uv tool update-shell` and open a new terminal. To uninstall, run `uv tool uninstall d37-semantic-data-lake`.

## Configure and run

1. Create a private env file such as `~/.d37-agent.env` with the line below. Replace the placeholder with your key.

   ```dotenv
   NRP_KEY=your-nrp-api-key
   ```

2. Save the env file location and build the Docker runtime.

   ```sh
   d37_agent --configure --env-file "$HOME/.d37-agent.env"
   d37_agent --build-runtime
   ```

   Configuration stores the env file path in `~/.config/d37-agent/config.json` or under `$XDG_CONFIG_HOME` when set. You can also export `NRP_KEY` in your shell or pass `--env-file FILE` for an individual run.

3. Point the agent at a writable dataset folder and open the report path printed at the end. For a first run, this creates a small synthetic CSV in a temporary folder.

   ```sh
   demo_dir="$(mktemp -d)"
   printf 'item,quantity\napples,5\npears,3\nplums,\n' > "$demo_dir/inventory.csv"
   d37_agent --path "$demo_dir"
   ```

   For your own data, use `d37_agent --path /path/to/dataset` or run `d37_agent` from inside the dataset directory. Repeat the command to resume matching work or use `--fresh` to start a new run.

Analysis files are written locally. Model requests can contain filenames, column names, example values, document excerpts, and measurement summaries from the dataset. Use data you are authorized to share with the configured model provider. The local `analysis/logs/` directory can contain model inputs and replies.

## Where to look after a run

| Output under `analysis/` | Contents |
| --- | --- |
| `report.md` | Human-readable findings and evaluation summary |
| `inventory.json` and `manifest.json` | Original file references and hashes, run status, and artifact records |
| `metadata/` and `semantics/` | Structured profiles, measured facts, documented claims, and hypotheses |
| `cleaned/`, `plots/`, and `results/` | Normalized Parquet, visualizations, and extracted or computed results when produced |
| `evaluation/` | Automated checks and a fresh-context model critique when available |
| `notebook.py`, `pyproject.toml`, `uv.lock`, and `code/` | marimo notebook, locked Python environment, and code for replay |

Replay checks the original file hashes and reproduces saved steps without calling the model. It requires the Docker image ID recorded in `manifest.json`. Omit `--path` to use the original recorded dataset location. Pass `--output` to place the replay results in a new or empty directory.

```sh
d37_agent --replay /path/to/dataset/analysis --output /path/to/replay
```

## CLI reference

`d37_agent --help` lists the options for the installed version. `d37-agent` is an alias.

| Option | Behavior |
| --- | --- |
| `--path DIR`, `--dataset DIR`, or positional `DIR` | Select a dataset folder. The default is the current directory. Choose one form. With replay, use it to point to relocated inputs. |
| `--model MODEL` | Select an NRP model. Defaults to `gpt-oss`. |
| `--reasoning-effort LEVEL` | Choose `none`, `low`, `medium`, `high`, `xhigh`, or `max`. The fallback for `gpt-oss` is `low`. |
| `--fresh`, `--no-resume` | Start a new run and archive the prior run if present. |
| `--quiet`, `-q` | Suppress progress on stderr. |
| `--verbose`, `-v` | Show per-file progress and full errors. |
| `--json` | Print the final result as JSON on stdout. |
| `--configure --env-file FILE` | Save the env file path and exit. |
| `--env-file FILE` | Load NRP settings from the selected file for this run. Shell variables take precedence. |
| `--config FILE` | Override the user configuration path. `D37_CONFIG_FILE` also sets this path. |
| `--build-runtime` | Build the pinned Docker runtime and exit. |
| `--replay ANALYSIS` | Reproduce saved analysis steps without model calls. |
| `--output DIR` | Set the replay output directory. By default, replay creates a temporary directory. |
| `--help`, `-h`, `--version` | Show usage or the installed version. |

### Investigation budgets

| Option | Default | Purpose |
| --- | ---: | --- |
| `--seconds`, `--timeout` | 900 | Total run budget in seconds |
| `--evaluation-seconds` | 120 | Time reserved for evaluation, below the total run budget |
| `--execution-seconds` | 120 | Timeout for one Docker job |
| `--model-timeout` | 240 | Timeout in seconds for one model request |
| `--model-requests` | 30 | Total request budget including retries and critique, minimum 3 |
| `--model-retries` | 1 | Retries after a transient connection failure, from 0 to 2 |
| `--model-concurrency` | 2 | Concurrent model requests, maximum 2 |
| `--local-workers`, `--workers` | 4 | Concurrent local measurement workers, maximum 4 |
| `--code-workers` | 1 | Custom-code workers, fixed at 1 |

Investigation exits with `0` for complete, `2` for partial or unsupported, `1` for failure, and `130` when interrupted. Replay exits with `0` when the saved results match and `1` when it finds differences or fails.

## Project background

D37 Dataset Investigator was developed for the UC San Diego DSC 180A capstone. See the [investigator guide](docs/d37-agent.md) for the tool contracts, advanced model settings, and standalone notebook replay, or the [validation guide](docs/d37-agent-validation.md) for test coverage.

The repository also contains the original capstone metadata and semantic agents. From a checkout, `uv sync --locked` installs their dependencies and `uv run --locked --env-file .env python run_pipeline.py` runs the original integration pipeline with an NRP key. The [capstone evaluation](evaluation/agent_comparison.md) compares those agents' results with the team's hand-written data profiles.

### AI and human contributions

*AI Contribution*: Our team used AI tools such as ChatGPT to help with every portion of the codebase, including data cleaning decisions and for the design of our EDA, agents, and evaluation pipeline. After coding, we used AI to fix bugs and check for discrepancies across functions.

*Human Contribution*: Team members were still responsible for confirming the scope of responsibilities, choosing and cleaning our datasets, defining the project architecture and scope, building the metadata and semantic agents, evaluating the outputs, and interpreting all results. Throughout any AI usage, we made sure to thoroughly examine any AI-generated code and made sure to manually tweak and change any mistakes before adding it to our codebase.
