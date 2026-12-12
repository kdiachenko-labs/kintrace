# kintrace

**Find your ancestors while you sleep.** kintrace turns [Claude Code](https://claude.com/claude-code) into a team of
careful genealogists. They research several relatives at the same time, start with the easiest wins, cite every
record they find, and build an interactive family tree with the sources and the story behind each person.

Leave it running overnight. When your usage limit is reached it pauses, and when the limit resets it picks up
exactly where it stopped.

> Open source (MIT) · Python 3.9+ · Zero runtime dependencies · macOS / Linux / WSL. Your family data stays in plain Markdown files on your own computer.

## Requirements

- **Python 3.9+** (standard library only; `pyyaml` is optional)
- **[Claude Code](https://claude.com/claude-code)** (`claude` CLI installed and signed in via Claude Pro/Max or API key)
- **macOS, Linux, or Windows (WSL)** for the overnight runner (`kintrace build` and `gedcom` work anywhere Python runs)


## Why kintrace

Most AI genealogy tools are chatbots: you ask, they answer, you copy the result. Real family research is
different. It takes hundreds of small searches over weeks, most of which find nothing. kintrace is built
for that kind of work:

| | kintrace |
|---|---|
| **Overnight runs** | `kintrace night --until 07:00` runs unattended. It watches tokens and cost, pauses at your budget or at the plan limit, sleeps until the reset time, then resumes the *same* Claude session. Ctrl-C, a crash or a reboot loses nothing. |
| **Multi-agent** | 2–4 researcher agents work in parallel, each on a different relative. The runner makes sure two agents never edit the same person. |
| **Easy wins first** | A planner agent estimates each lead (*chance of success*, *value*, *effort*). kintrace ranks by expected value per effort and lowers a lead's rank each time it fails, so the night is spent where results are most likely. |
| **A family dashboard** | One offline HTML file you can open in the morning or send to relatives. It has an overview of what's new, a zoomable family tree, a page per person, all documents, a timeline and the family story. It works on phones. |
| **Evidence you can check** | Every fact shows its source, the archive reference and *where exactly* in the document to look. Click it to open the scan with zoom, the transcription and a ready-made citation. |
| **Honest about uncertainty** | Every fact is graded Documented, Probable, Family memory or Possible. When records disagree, the dashboard shows **all the options** side by side, marked "not certain", with the reasons. Uncertain parent links are drawn dashed. |
| **In your family's language** | Set `language: uk` (or `ru`, `pl`, `fi`, `de`…) and the agents write stories, notes and the family history in that language, while names and quotes stay as in the records. The dashboard has a language menu: English, Українська, Русский, Polski and Suomi are built in. |
| **Honest and safe** | Agents never bypass CAPTCHAs, logins or paywalls. They queue those in `needs-you.md` for you. Living people are hidden from public exports. |
| **Works with everything** | GEDCOM 5.5.1 export for Gramps, webtrees, Topola, MyHeritage and Ancestry. Zero Python dependencies. |

See [docs/COMPARISON.md](docs/COMPARISON.md) for how kintrace compares with similar projects and what it borrows from them.

## Quick start

```bash
pip install git+https://github.com/kdiachenko-labs/kintrace.git     # or: pipx install ...
kintrace init ~/my-family --name "The Petrenko family"
cd ~/my-family
claude            # then type /kin-start: Claude interviews you about what the family already knows
```

The first time you run `claude` in the folder, accept the "trust this folder" prompt so the project's
permission rules apply. `/kin-start` creates the first person files from what you remember, finds the gaps, and fills the
research queue. Then:

```bash
kintrace next                    # the ranked queue: what the agents will do first
kintrace run --dry-run           # preview what the runner will execute without spending tokens
kintrace night --finish-by 07:00 # plan → research in parallel → write the story → build the report
kintrace build --open            # or just open site/index.html in the morning
```

Prefer to stay in the chat? `/kin-research 3` researches the top 3 leads right now, in parallel subagents
inside your Claude Code session. `/kin-report` verifies sources, updates the history and timeline context, and rebuilds the tree.

Try the dashboard right away with fictional data (no Claude account needed):

```bash
cd examples/demo-family && kintrace build --open
```

See **[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)** for the full step-by-step walkthrough, budget recipes, human-task workflow, and troubleshooting.

## The dashboard

| Tab | What you see |
|---|---|
| **Overview** | People, generations and the oldest year reached; what's new since the last report; ancestors found per generation; recent discoveries; facts that are still uncertain; tasks that need you |
| **Family tree** | Ancestors or descendants, colour-coded by certainty, with years and places on each card. Unknown parents are dashed boxes, and possible parents are shown as "Possibly: …" |
| **Person** | The story, then facts and evidence: each fact with its grade, the documents behind it and where to look. Disputed facts show every option. Also family links, document thumbnails, open questions, and the research sessions that found it |
| **Documents** | Every source as a card. Open one to zoom into the scan or read the PDF, see where it is held, which facts it supports and the transcription, and copy a citation |
| **Timeline** | The family's events by decade, set beside historical events for their region (written by the historian agent). Alternative dates are dashed |
| **Family story** | `history.md`, a readable narrative with links to sources |
| **Research** | Tasks only a person can do, research runs (tokens and cost), the ranked queue, and the full search log |

Document images under 40 MB in total are embedded, so `site/index.html` is a single file you can email.
Use `kintrace build --public` to write `site/public.html` with living people redacted and internal research logs, leads, `needs-you.md`, and run costs stripped (still review `history.md` and source transcriptions before sharing publicly).

## Languages

kintrace is built for families whose records, and often whose readers, are not in English.

| What | Language |
|---|---|
| Dashboard menus, labels, grades, fact names | Chosen in the dashboard's language menu; the default is `language:` in `kintrace.yaml`. Built in: English, Українська, Русский, Polski, Suomi |
| Stories, findings, translations, the family history, tasks for you | Written by the agents in `language:` |
| Names, places, transcriptions, quotations | Kept exactly as in the record (Cyrillic, Polish, Latin, Hebrew…) |
| Files on disk (frontmatter keys, Fact names, `##` headings) | Always English, so every dashboard and tool can read them |
| `kintrace` command-line messages | English |

`/kin-start` asks which language the family reads and talks to you in the language you write in.
Changing `language:` affects what agents write from then on; to convert existing notes, ask Claude in the project
("rewrite the stories and history in Ukrainian").

**Adding a language** takes one file: copy `kintrace/templates/i18n/uk.json` to `<code>.json` and translate the values
(the English text is the key; keep `{n}`-style placeholders). The test suite fails if a dashboard phrase is missing.

## How a night works

```
            ┌──────────── planner agent ────────────┐
            │ reads tree + logs, adds and estimates │
            │ leads: p_success · value · cost       │
            └───────────────┬───────────────────────┘
                            ▼
 leads.yaml ──► ranked queue (p·v/c · 0.7^attempts, dependencies)
                            │
        ┌───────────────────┼────────────────────┐
        ▼                   ▼                    ▼
  researcher #1       researcher #2        researcher #3      claude -p --agent researcher
  (person A)          (person B)           (person C)         one person per agent, no overlaps
        │ cites sources, logs searches, writes result JSON
        ▼
  runner merges results ─► new leads, needs-you.md, token and cost totals
        │
        ├─ usage limit? ─► pause until the reset (+ margin) ─► claude --resume <session>
        ├─ budget reached / --until time / queue empty? ─► stop starting new leads
        ▼
  historian agent ─► history.md        kintrace build ─► site/index.html + family.ged
```

### How much to spend, and when to finish

Decide how much of your plan a run may use, and when it must be done. Set defaults in `kintrace.yaml`, or per run on the command line:

```bash
# Use at most 15 points of my weekly limit, never go past 80% of it, and have the report ready by 07:00
kintrace night --weekly-percent 15 --stop-at-weekly 80 --finish-by 07:00

# A quick 2-hour session with a token cap
kintrace night --for 2h --tokens 2000000
```

| Setting (`kintrace.yaml`) | Command line | What it does |
|---|---|---|
| `weekly_percent_per_run: 15` | `--weekly-percent 15` | Pro/Max: this run uses at most 15 points of your weekly limit |
| `stop_at_weekly_percent: 80` | `--stop-at-weekly 80` | Pro/Max: never push your weekly limit past 80%, so the rest stays yours |
| `pause_at_five_hour_percent: 90` | | Pro/Max: when the 5-hour window is 90% full, wait for it to reset instead of hitting the wall |
| `budget_usd: 20` | `--budget-usd 20` | stop after Claude Code's cost figure reaches $20 (real money only with an API key; an estimate on Pro/Max) |
| `run_token_budget: 3000000` | `--tokens 3000000` | stop after this many tokens |
| `finish_by: "07:00"` | `--finish-by 07:00` or `--for 3h` | everything done by then, story and report included |
| | `--until 07:00` | just stop starting new research at 07:00 |

How the limits work:
- **Plan limits** (Pro and Max): every agent's stream tells kintrace how full your 5-hour and weekly windows are.
  This comes from Claude Code's `stream-json` output and is not a documented API, so treat it as best effort. If it's
  missing (an API key, a Team plan, or a future Claude Code change), the token and dollar budgets still work.
- **Budgets stop new work**: an agent that is already running finishes its task, so a run can go slightly over.
- **Finish time**: kintrace stops starting new research early enough for a typical task (learned from earlier runs)
  to finish before the finish time. It keeps `story_minutes` (default 12) for the story and report. An agent still
  running when time is up is stopped, and its task resumes in the same Claude session next run.
- **Hitting a usage limit anyway**: kintrace pauses until the reset and continues, as before.

### Watching a run live

```bash
kintrace watch --open      # http://127.0.0.1:8777, refreshes every 5 seconds
```

The progress page shows:
- the run's state, time left and the finish time;
- tokens used, and your 5-hour and weekly plan bars with the point where this run will stop;
- each agent working now, with what it is doing at this moment (the page it is reading, the search it is running);
- the queue, the latest results and the live log.

It has buttons to **Pause**, **Resume**, **Finish after current tasks** and **Rebuild dashboard**. It works for a run started
from any terminal, follows the dashboard's language and listens on your own computer only (127.0.0.1).

`kintrace status` prints the same summary in the terminal. `kintrace pause` / `resume` / `stop` do what the buttons do.

> On macOS, keep the machine awake with `caffeinate -i kintrace night --finish-by 07:00`.

## The project folder

```
my-family/
  kintrace.yaml        settings
  CLAUDE.md            research rules every agent follows (citations, grades, privacy)
  people/*.md          one person per file: YAML frontmatter + facts, story, findings, open questions
  sources/*.md         one source per file: citation + transcription; scans in sources/files/
  research-log/*.md    every search, including the ones that found nothing
  leads.yaml           the research queue
  history.md           the family story
  needs-you.md         what only a human can do (CAPTCHAs, logins, archive requests)
  .claude/agents/      planner, researcher, verifier, historian
  .claude/commands/    /kin-start /kin-research /kin-plan /kin-report
```

Everything is Markdown. You can read and edit it in any editor or in Obsidian, keep it in git, and share it.

## Commands

| Command | What it does |
|---|---|
| `kintrace init <dir>` | create a project |
| `kintrace next` | show the ranked queue |
| `kintrace gaps [--add]` | find missing parents, births and deaths among direct ancestors |
| `kintrace plan` | planner agent: add and estimate leads |
| `kintrace run [-w 3] [--finish-by 07:00 \| --for 3h] [--weekly-percent 15] [--tokens N] [--dry-run]` | research in parallel, within your limits |
| `kintrace night` | plan + run + story + build |
| `kintrace story` | historian agent: rewrite `history.md` |
| `kintrace build [--public]` | build `site/index.html` (`--public` hides living people) |
| `kintrace gedcom` | export `site/family.ged` |
| `kintrace watch [--open]` | live progress page with pause / finish buttons |
| `kintrace pause` / `resume` / `stop` / `status` | control a running night from the terminal |

## Safety and ethics

- Agents run with `--permission-mode acceptEdits` and an allowlist of tools (web search and fetch, file edits,
  `curl`, `python3`). Nothing runs with `--dangerously-skip-permissions`. Tighten or loosen it in `kintrace.yaml`
  and `.claude/settings.json`.
- Agents are told never to solve CAPTCHAs, sign in, pay, or ignore a site's terms. Those tasks go to `needs-you.md`.
- Living people (born less than 100 years ago with no known death) are marked `living: true` and hidden from
  `--public` builds and GEDCOM.
- Online records can be wrong, and AI can misread handwriting. Every fact carries a grade and a source, so you can check it.
  Run the verifier (`/kin-report`) before you share the tree.

## Documentation

- [Getting started & how-to guide](docs/GETTING_STARTED.md) — setup, interactive vs. overnight runs, budgets, `needs-you.md`, safe sharing, troubleshooting
- [Prioritization](docs/PRIORITIZATION.md) — how expected-value lead ranking, decay, and dependencies work
- [Architecture](docs/ARCHITECTURE.md) — module map, worker contract, stream parsing, and resume mechanics
- [Comparison](docs/COMPARISON.md) — how kintrace compares with similar genealogy tools and agent projects
- [Archive guide: Ukraine, Russia & former USSR](docs/archives/ukraine-russia-ussr.md) — starter regional guide

## Roadmap

- Archive guides per country in `docs/archives/` (contributions welcome: this is the most valuable thing you can add)
- MCP connectors for FamilySearch and other APIs, with the user's own login
- GEDCOM import (start from an existing tree)
- DNA match triage (shared cM → likely relationship → lead)
- Fan and hourglass charts and a map view in the report

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The easiest high-impact contribution is an **archive guide** for a
country or region you know: which record sets exist, where they are online, how they are indexed, and the pitfalls.

## License

MIT. See [LICENSE](LICENSE).
