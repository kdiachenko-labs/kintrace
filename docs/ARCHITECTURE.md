# Architecture

kintrace is deliberately small: a zero-dependency Python CLI around the `claude` command plus plain Markdown and YAML files.

| Module | Role |
|---|---|
| `kintrace/model.py` | loads the project: people, sources, leads, logs, config, and language instructions |
| `kintrace/yamlite.py` | a tiny YAML subset reader and writer (PyYAML is used automatically if installed) |
| `kintrace/score.py` | lead ranking (`p_success × value ÷ cost × 0.7^attempts`), heuristic estimates, gap detection |
| `kintrace/runner.py` | parallel workers, budgets, live stream parsing, usage-limit pause/resume, finish-time cutoff, result merging |
| `kintrace/watch.py` + `templates/progress.html` | local HTTP server (`127.0.0.1`) showing live worker activity, plan limits, and Pause/Resume/Stop/Rebuild controls |
| `kintrace/build.py` + `templates/viewer.html` | static offline dashboard (overview, tree, people, documents, timeline, story, research) with `templates/i18n/*.json` |
| `kintrace/gedcom.py` | GEDCOM 5.5.1 export with living-person redaction |
| `kintrace/project_template/` | what `kintrace init` copies: `CLAUDE.md`, `.claude/agents/`, `.claude/commands/`, `.claude/settings.json`, `kintrace.yaml` |

## The worker contract

The runner starts one headless Claude Code process per lead in the project folder:

```text
claude -p <brief> --output-format stream-json --verbose --agent researcher --permission-mode acceptEdits --allowedTools …
```

Each worker has a lock footprint of its lead person plus that person's father and mother, so concurrent workers never edit the same person file. The researcher:

1. edits only `people/<its person>.md`, newly discovered relatives' `people/*.md` files, `sources/`, and its own `research-log/YYYY-MM-DD-<lead>.md`;
2. writes `.kintrace/results/<lead>.json` with `status`, `summary`, `p_success`, `new_leads`, and `needs_human`.

Only the runner writes `leads.yaml` and `.kintrace/state.json` (using atomic temp-file renames), so concurrent workers never race on shared files. After each finished lead, the runner rebuilds `site/index.html` (configurable via `rebuild_after_each_lead`).

## Usage limits, budgets, and finish times

- **Live stream parsing:** `runner.py` tails each worker's `stream-json` output to track current tool activity, session ID, token/cost totals, and Claude Pro/Max `rate_limit_event` utilization (`five_hour` and `seven_day` windows).
- **Rate-limit recovery:** on an error matching rate/usage-limit patterns or HTTP 429/529, the runner parses the reset time (`|<epoch>`, `"resets 3am"`, `"try again in 20 minutes"`) or backs off `15 / 30 / 60` minutes. The interrupted lead saves its `resume_session` and restarts with `--resume <session_id>`.
- **Finish-time cutoff (`--finish-by` / `--for`):** the runner estimates typical lead duration from `.kintrace/state.json` history, stops starting new leads early enough to leave `story_minutes` free for `kintrace story` and `kintrace build`, and sends `SIGTERM` to any straggler at the worker deadline so it resumes cleanly next run.

## Public exports

`kintrace build --public` redacts people marked `living: true` (names become `"Living person"`, facts and sections are cleared), removes living people from source links, omits `needs-you.md`, strips internal `leads`, `logs`, and `nights` cost/token history, and hides the Research tab in the dashboard.
