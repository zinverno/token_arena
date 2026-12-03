# Token Arena

[Русская версия](README.ru.md)

Token Arena is a local laboratory for studying what happens when language models design challenges for one another, critique an answer, and revise it. Each observation connects a task to its visible answer, grading criteria, tool actions and measured cost. Two completed studies are available to read and verify offline.

**Start with the evidence:** [competition and cooperation](research/experiment-01/FINAL_RESEARCH_REPORT.md) · [anatomy of cooperation](research/experiment-02/FINAL_RESEARCH_REPORT.md) · [offline verification](#verify-the-published-results).

## What the experiments found

| Full successes | Competition final · 8 tasks | Anatomy of cooperation · 16 different tasks |
|---|---:|---:|
| Kimi alone | 4/8 | 11/16 |
| GLM alone | 2/8 | 9/16 |
| Qwen alone | 5/8 | 6/16 |
| Kimi draft → Kimi critique → Kimi revision | 5/8 | 11/16 |
| Kimi draft → GLM critique → Qwen revision | 4/8 | 8/16 |

In **experiment 1**, self-critique repaired two incomplete Kimi drafts and spoiled one full success. The three-model alliance preserved all four initial successes and added none. Fixed and data-selected roles coincided in every category, so only one alliance ran. The full study, including pilots, cost **RUB 798.655991**. [Tasks, authoring decisions and paired outcomes](research/experiment-01/)

In **experiment 2**, none of six revision arms turned any of the five incomplete initial drafts into a full success. On three tasks, giving Qwen the Kimi critic’s feedback preserved a full success that Qwen’s unassisted revision lost; there were no reversals in that comparison. On four tool tasks, the structured state handoff yielded 4/4 versus 3/4 with the same models and ordinary handoff. The study cost **RUB 659.168419** across 390 paid requests. [All 148 observations and within-task comparisons](research/experiment-02/)

These studies used small, different task sets. Configurations within a task share inputs, drafts and sometimes critiques. Authorship coverage in the first study was uneven. Formatting errors, output limits and model-specific reasoning parameters affected outcomes. One operator graded anonymous Russian-language answers with ChatGPT assistance. The reports document protocol changes and technical failures. Compare configurations within a study and inspect individual answers before drawing conclusions.

## Four task environments

| Environment | What a model must do | How the result is checked |
|---|---|---|
| Code Lab | Repair a stateful Python component across multiple calls | Isolated execution against local test inputs and expected outputs |
| Archive | Resolve a rule from conflicting, time-dependent documents | Deterministic reference route, base chain, exceptions and citations |
| Language Lab | Write or edit Russian correspondence under factual, pragmatic and voice constraints | Blind operator ballot against a frozen rubric |
| Control Room | Complete a task by calling simulated tools in order and within its permissions | Inspect final state, side effects and action history in the execution branch |

The Python engine freezes tasks and dispatches role-specific calls through a provider adapter. Each run has a SQLite store for answers, events, review decisions and the spending ledger. FastAPI serves the local HTML/JavaScript interface and event replay. The code sandbox uses a local Docker image or Bubblewrap with a user systemd instance. [Architecture](docs/ARCHITECTURE.md) · [engine](token_arena/engine.py) · [oracles](token_arena/research/) · [user interface](token_arena/ui/)

## Verify the published results

Open the reports on GitHub, or run the following from the repository root with Python 3.12 or newer. This command uses only the standard library. It checks every public study file against its SHA-256 manifest, then recomputes headline success counts, paired comparisons, blind score mappings and spending totals from the records.

```sh
git clone https://github.com/zinverno/token_arena.git
cd token_arena
python3 research/verify.py
```

[Experiment 1 data guide](research/experiment-01/raw/README.md) · [experiment 2 data guide](research/experiment-02/README.md). Local task and call identifiers join the public tables. The publication includes visible model outputs, graded answers, token counts, costs and simulated tool traces. Fixture correspondence and record identifiers belong to the tasks. Provider transaction identifiers, credentials, private billing snapshots and internal review correspondence were excluded. The public manifests apply to these de-identified copies.

## Run the application locally

Use Linux, Python 3.12+, and `uv`. For Code Lab, install Bubblewrap and enable a user systemd session, or make the `python:3.12-alpine` image available to Docker in advance. The sandbox checks its runtime and runs generated code without network access. Install Chromium to run the browser tests.

```sh
uv sync --frozen
uv run --offline token-arena doctor
uv run --offline token-arena demo --dir runs/demo
uv run --offline token-arena serve --dir runs/demo --port 8765
```

Open [the local interface](http://127.0.0.1:8765). The demo uses the mock provider and creates synthetic data under `runs/demo`. The two real studies are distributed as static records under `research/`. The demo and offline verifier require no API key. The first dependency installation can require internet access.

```sh
uv run --offline token-arena report --dir runs/demo
uv run --offline token-arena export --dir runs/demo --out exports/demo
uv run --offline pytest -q
```

[Example environment](.env.example) · [versioned model configurations](configs/) · [dependency lock](uv.lock). Model IDs, rates and limits in these configurations describe the original study conditions. Real-provider commands require separate credentials, financial checks and explicit spending authorization.
