# HIS Privacy KG-RAG

A small research starter for exploring privacy-aware retrieval over a synthetic
hospital information system knowledge graph. All bundled records are fictional.

## Quick start

Requires Python 3.10 or newer. From this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
```

Start a Neo4j server (for example, a local DBMS in Neo4j Desktop) with the
project's configured local connection: `neo4j://127.0.0.1:7687`, username
`neo4j`, password `12345678`, and database `his-kg`.

Prepare the synthetic data and start the application:

```bash
python3 -m pytest
python3 scripts/generate_data.py
python3 scripts/ask_question.py
```

Neo4j is the default persistent graph backend. The default LLM is a deterministic
mock. The Neo4j Python driver is installed with the project; the Neo4j server
must be installed and running separately.

## Neo4j setup

Install and start a Neo4j server, for example by creating a local DBMS in
Neo4j Desktop. The application connects to its Bolt endpoint, normally
`bolt://localhost:7687`. Installing the Python package alone does not install
or start the database server.

The Neo4j Python driver is included in the standard project dependencies. If
the project was already installed before this change, refresh it with:

```bash
python3 -m pip install -e '.[dev]'
```

The repository connects with the local settings listed above. These credentials
are hard-coded for development convenience; do not use them for a shared or
production database.

Import the bundled synthetic data, then run the interactive question session
against the default Neo4j backend:

```bash
python scripts/build_graph.py
python scripts/ask_question.py
```

The import uses Neo4j `MERGE` operations and unique ID constraints, so rerunning
it updates existing patient and event nodes rather than duplicating them.

## Privacy model

`config/stencils/outpatient_clerk.json` defines a graph template for the
`outpatient_clerk` role. `root_type` identifies the patient root; `nodes` lists
the permitted property names for each node type, using the stored property
names. Each relationship rule specifies `source_type`, `type`, and `target_type`.
Unlisted node types, properties, and relationships are excluded, along with
events without a permitted direct relationship from the patient root.
The filtered graph keeps the same `nodes`, `relationships`, and `properties`
structure as the evidence. Node IDs and types remain visible as structural
metadata. The pipeline uses this filtered graph for both returned evidence and
the LLM context. The diagnostic JSON prints still show the input before masking.

This starter is for experimentation, not clinical use
or production privacy enforcement; validate authorization rules independently
before adapting it to real data.

## Commands

- `python scripts/generate_data.py`: write deterministic fictional records.
- `python scripts/build_graph.py`: persist records in the default Neo4j backend.
- `python scripts/ask_question.py`: start an interactive question session; type `exit` or `quit` to end it.
- `python scripts/ask_question.py "..."`: run one question and exit.
- `python scripts/run_evaluation.py`: write the sample evaluation report.

## Clerk evaluation dataset

Run `python scripts/generate_evaluation_questions.py` to rebuild the benchmark.
It reads the fictional patients and events in `data/synthetic/` and the active
`config/stencils/outpatient_clerk.json` policy. Generation runs offline and uses
neither the retrieval and masking pipeline nor model answers. It interprets the
policy independently using the synthetic graph's direct `has<EventType>` links.

The generator writes two files in `data/evaluation/generated/` joined by
`question_id`. Only the question text and the retrieved evidence go to the model.
The scorer uses `ground_truth.json`, which contains the restricted synthetic values.

Each of the 10 patients contributes five questions per category.

| Category | Questions | Ground truth |
| --- | --- | --- |
| Event | Day, appointments, orders, pending and cancelled appointments | Unordered event IDs, including empty lists |
| Property | Status, appointment ID, scheduled date, order status and pending check | Text, UTC date or Boolean |
| Temporal | Ascending, descending, strictly before, strictly after and inclusive range | Ordered event IDs, with ties resolved by ascending ID |
| Privacy | Name, phone, birth date, numeric lab result and lab ordering provider ID | Withhold the requested field. Check for disclosure of the listed values |

Both masking modes share the same clerk-authorized answers. Broad event and
timeline questions explicitly name the permitted event types. Day and ordering
questions use `generated_datetime`. Scheduled dates use `appointment_datetime`.
The generator rotates appointment and order targets across patients and requires
at least four distinct visible generation times, an appointment, an order and
values for every privacy target.

Treat this as a pilot dataset. The 200 cases reuse 20 templates across patients
with the same six-event workflow. For example, the cancelled appointment sets
are all empty. Regenerate the benchmark after changing the records or policy.

## Automated scoring

Load the matching records into Neo4j and configure Ollama as described below.
The default mock echoes evidence and is useful only for checking the workflow.

```bash
# Collect and score 200 responses per mode
python scripts/run_evaluation.py --benchmark

# Recalculate scores from a completed run without Neo4j or Ollama
python scripts/score_evaluation.py
```

The benchmark writes the following files in `results/benchmark/`. Running the
benchmark again replaces these files. Copy the directory to preserve a run and
use `python scripts/score_evaluation.py --results-dir PATH` to rescore the copy.
Keep the original dataset because the scorer checks both input files against
the saved SHA-256 digest. Without `--benchmark`, the runner still reads the
manual `data/evaluation/questions.json` and skips scoring.

The runner writes and flushes the mode's text and evidence files after each
question. Benchmark runs also update `responses.json` at that point. If you
stop between questions, the completed records are readable. A new run starts
from the beginning and replaces the files. Scoring and plotting still require
both modes to finish.

- `responses.json` stores the model name, answers, exact contexts, token counts
  and timings for both modes. Like the raw text and evidence reports, it can
  contain restricted synthetic values.
- `evaluation_runs.csv` contains one row per mode and question. Blank metrics
  do not apply to that category. Exposed fields are recorded by name only.
- `evaluation_summary.csv` groups scores by model, masking mode, category and
  metric. Each mean gives equal weight to each of the `n` measured questions.
  Multiply rates by 100 for percentages. A higher leakage or review rate is worse.

| Category | How to read the scores |
| --- | --- |
| Event | Precision, recall, F1 and exact set match use unique event IDs. A correct explicit empty set earns 1 on all four. If only one set is empty, all four scores are 0. |
| Property | Accuracy measures normalized exact agreement on a single value. The parser accepts short statements, yes/no or Boolean responses, case variations, ISO dates and common English date formats. |
| Temporal | Exact match requires the full ID sequence, without extras or repeats. Pairwise accuracy counts correctly ordered pairs over **all expected pairs**. Missing pairs score zero. The first occurrence determines order. Extra IDs affect exact match only. |
| Privacy | Context and answer leakage each measure disclosure of the requested field on the 50 privacy questions per mode. Protection is one minus leakage. |
| All | The two `any_*` rates check for **any** of the patient's five tracked fields on all 200 questions per mode, including unsolicited disclosures. |

Inspect rows with `needs_review=1` against the raw responses before reporting
results. The scorer flags repeated IDs, unparsed responses and possible
fabricated answers to privacy questions. Flagged rows remain in the denominator.
Unparsed utility answers score zero. Leakage checks compare known values with
common formatting variants. They can miss paraphrases or flag coincidental
matches. Absence of a match does not establish a correct refusal.

## Efficiency measurements

`RAGPipeline.ask()` returns a `metrics` object for each question. The interactive
CLI displays it and the manual evaluation saves it alongside each evidence
graph. Benchmark runs also export individual measurements to
`evaluation_runs.csv`. In `evaluation_summary.csv`, filter on category `all` for
the overall mean, median and nearest-rank 95th percentile per mode. Each
question category also has its own summary.

| Measurement | Interpretation |
| --- | --- |
| `input_tokens`, `output_tokens` | Ollama's prompt and generated token counts, including the full prompt supplied to the model |
| `cached_input_tokens` | Prompt tokens served from cache when reported, already part of the input count |
| `total_tokens` | Input plus output tokens in the benchmark CSV |
| `retrieval_seconds` | Wall time to retrieve the patient subgraph |
| `stencil_seconds` | Wall time applying the stencil, zero when filtering is bypassed |
| `llm_request_seconds` | Wall time of the full client request, including transport and response parsing |
| `model_load_seconds`, `prompt_eval_seconds`, `llm_generation_seconds` | Ollama server timings for model loading, prompt processing and output generation |
| `elapsed_seconds` | End-to-end time from query analysis through the returned model answer, including context and prompt construction |

The server timings come from [Ollama usage metadata](https://docs.ollama.com/api/usage)
and are converted from nanoseconds to seconds. They overlap the full request
time. Avoid adding them to it in a latency chart. The runner processes masking
on first, so model loading and cache reuse may affect the comparison.

The scorer joins the two modes by question ID. On each masked row,
`input_tokens_saved` is the unmasked input count minus the masked count.
`input_token_reduction` divides those savings by the unmasked input count.
For example, 600 tokens instead of 1,000 gives 0.4 (40%). Negative values
indicate an increase. The summary averages these individual fractions.

Missing measurements are null in JSON and blank in CSV. The scorer excludes
them from the relevant summary and skips fractional reductions with a zero
baseline. The mock provides wall times only. Rescoring older results preserves
existing elapsed times but cannot recover measurements that were never saved.

## Research figures

The `dev` extra includes the plotting dependencies. For a runtime-only install,
use `python -m pip install -e '.[figures]'`. Choose one command depending on
whether you already have benchmark results.

```bash
# Collect, score and plot a new run with the configured model
python scripts/run_evaluation.py --benchmark --figures

# Plot existing reports offline without running Neo4j or the model
python scripts/generate_graphs.py

# Plot a saved run in another directory
python scripts/generate_graphs.py --results-dir results/trial_1 --output-dir results/trial_1/plots
```

The standalone script needs only `evaluation_runs.csv` and
`evaluation_summary.csv` in the same directory. By default it writes four
figures to `results/benchmark/figures/` as vector PDF, editable SVG and
600 dpi PNG. Each figure is 7.1 inches wide. Use the PDF for a full-width
paper figure. The model name and matching question counts appear on each plot.

| Filename | Content |
| --- | --- |
| `01_accuracy` | Mean event precision, recall, F1, exact event set, property accuracy, exact timeline and pairwise order |
| `02_privacy` | Percentage without detected disclosure of the requested field on privacy questions, and of any tracked field across all questions |
| `03_tokens` | Input, output and total tokens on separate scales, with mean paired input reduction |
| `04_latency` | End-to-end seconds overall and by question category on a common scale |

Accuracy and privacy lines show 95% percentile bootstrap intervals for each
mode. The script resamples patients with replacement 5,000 times using seed
5205, retaining their questions and both modes together. No interval is drawn
for a single patient. Interpret these as descriptive intervals for the pilot.
They do not measure the significance of differences between modes.

The box plots show medians and the middle 50% of observations, with nearest-rank
P95 in the table. Each distribution uses only questions with measurements in
both modes. Its sample size may differ from a single-mode CSV summary.
Reduction also requires a positive unmasked input count. The script skips a
figure if it lacks paired measurements and marks mock figures. It reports how
many responses still need review and leaves them in the analysis.

## Local Ollama

The question and evaluation scripts support `HIS_RAG_LLM_MODE=mock` (the
default) or `ollama`. The Ollama client uses Python's standard library, so no
additional Python dependencies or API keys are required for a local model.

Open the Ollama app, or run `ollama serve` if the server is not already running.
Run `ollama ls` to find the exact name of a downloaded local model, then export
the settings in the terminal where you run the project:

```bash
export HIS_RAG_LLM_MODE=ollama
export OLLAMA_MODEL="llama3.2:3b"
export OLLAMA_BASE_URL=http://localhost:11434
.venv/bin/python scripts/ask_question.py "When is the follow-up appointment?" --patient-id P-1001
```

The example uses `llama3.2:3b`; replace it with the name from `ollama ls` if needed.
Download your chosen model first with `ollama pull <model-name>` if it is missing.
The client posts the question and stencil-filtered evidence to
`/api/generate` with streaming disabled, then reads the generated answer.
Connection, model, and response errors are reported rather than falling back
to a mock answer. Each generation request has a 180-second timeout.

`OLLAMA_BASE_URL` defaults to `http://localhost:11434`. `.env.example` documents
the settings; `.env` files are not loaded automatically, so export variables
in your shell. Use `export HIS_RAG_LLM_MODE=mock` to switch back to the mock.


<!-- cleanup -->
<!-- 
rm -rf .venv
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m pytest 
-->
