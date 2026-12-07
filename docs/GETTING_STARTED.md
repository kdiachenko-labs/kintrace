# Getting started with kintrace

This guide walks through installing **kintrace**, starting your first family project, running overnight research safely within your plan limits, and sharing the resulting dashboard.

## 1. Requirements

- **Python 3.9+** (zero third-party runtime dependencies; `pyyaml` is optional).
- **[Claude Code](https://claude.com/claude-code)** (`claude` CLI installed and signed in with a Claude Pro/Max subscription or an API key).
- **macOS, Linux, or Windows via WSL** (the overnight runner uses POSIX process groups for clean pause/stop handling).

## 2. Install

From GitHub (once published):

```bash
pip install git+https://github.com/kdiachenko-labs/kintrace.git
# or with pipx / uv:
pipx install git+https://github.com/kdiachenko-labs/kintrace.git
```

Or from a local clone:

```bash
git clone https://github.com/kdiachenko-labs/kintrace.git
cd kintrace
pip install -e .
```

Verify the installation:

```bash
kintrace --version
```

### Try the demo first (no Claude usage needed)

```bash
cd examples/demo-family
kintrace build --open
```

This builds `site/index.html` from a fictional Ukrainian family tree so you can explore the Overview, Family Tree, Person pages, Documents viewer, Timeline, Family Story, and Research tabs immediately.

## 3. Create your family project

Keep your personal family folder **outside** the `kintrace` source repository (for example in `~/my-family` or its own private git repo):

```bash
kintrace init ~/my-family --name "The Petrenko family"
cd ~/my-family
```

Then open Claude Code inside the project folder:

```bash
claude
```

1. Accept Claude Code's **"trust this folder"** prompt so the project's `.claude/settings.json` allow/deny rules take effect.
2. Run `/kin-start`. Claude will interview you in the language you write in, ask which language the dashboard and stories should use, create your initial `people/*.md` files (graded **F** for family memory), set `root:` in `kintrace.yaml`, find gaps, and seed `leads.yaml`.

> **Tip:** Put any home scans or photos you already have into `sources/files/` before or during `/kin-start` so Claude can transcribe and link them.

## 4. Review the queue and run research

Check what kintrace plans to investigate first:

```bash
kintrace next          # ranked research queue (expected value per effort)
kintrace gaps          # missing parents, births, and deaths for direct ancestors
kintrace run --dry-run # preview the exact claude commands without spending tokens
```

You have two ways to run research:

### Option A — Interactive (inside Claude Code)
- `/kin-plan` — asks the planner agent to re-estimate `p_success`, `value`, and `cost`, add promising leads, and drop dead ends.
- `/kin-research 3` — researches the top 3 non-overlapping leads in parallel right inside your Claude Code session.
- `/kin-report` — runs the verifier (flags weak links and missing source copies), updates `history.md` and `timeline-context.yaml`, and rebuilds the dashboard and GEDCOM export.

### Option B — Overnight unattended run (`kintrace night`)

```bash
# Plan -> research in parallel -> write the family story -> build the dashboard
kintrace night --weekly-percent 15 --stop-at-weekly 80 --finish-by 07:00
```

On macOS, wrap the command with `caffeinate -i` so the laptop doesn't sleep mid-run:

```bash
caffeinate -i kintrace night --for 3h --weekly-percent 15
```

Common limit flags (all can also be saved as defaults in `kintrace.yaml`):
- **Claude Pro / Max plans:** `--weekly-percent 15` (cap how many weekly points this run may use), `--stop-at-weekly 80` (stop before eating your personal buffer), and `pause_at_five_hour_percent: 90` in `kintrace.yaml`.
- **API keys or fixed caps:** `--budget-usd 10`, `--tokens 2000000`, or `--max-leads 12`.
- **Wall-clock limits:** `--finish-by 07:00` or `--for 2h30m` (reserves `story_minutes` at the end for the historian and dashboard build), or `--until 07:00` (simply stops starting new leads at 07:00).

## 5. Watch live and control a running night

From any second terminal in the same project folder:

```bash
kintrace watch --open   # opens http://127.0.0.1:8777 (local only)
```

Or control the run from the terminal:

```bash
kintrace status   # queue counts, tonight's usage, running workers, pause state
kintrace pause    # finish running leads, start nothing new
kintrace resume   # continue (also clears a rate-limit wait)
kintrace stop     # finish running leads, then write the story and build the report
```

Pressing `Ctrl-C` once stops gracefully (letting active workers finish); pressing `Ctrl-C` twice terminates workers immediately. Interrupted leads keep their Claude session ID in `leads.yaml` and automatically resume on the next run.

## 6. Handling `needs-you.md` (human-in-the-loop tasks)

Agents will never bypass CAPTCHAs, logins, paywalls, or site terms. Instead they append concrete tasks to `needs-you.md` (also shown in the dashboard's **Overview** and **Research** tabs).

When you complete one:
1. Save any downloaded page or viewer screenshot into `sources/files/`.
2. Open `claude` in the project folder and tell it what you found (or paste the record details and point to the file in `sources/files/`).
3. Tick off the checkbox in `needs-you.md` and run `kintrace build --open`.

## 7. Reviewing, sharing, and exporting

Before sharing your tree with relatives:

1. Run `/kin-report` in Claude Code so the **verifier** checks every **D** (documented) fact against its source and flags impossible dates, duplicate people, or missing page copies.
2. Build a shareable file:
   ```bash
   kintrace build --public        # writes site/public.html
   kintrace gedcom                # writes site/family.ged (living people redacted)
   ```
   `--public` hides living people's details (replacing names with "Living person"), hides `needs-you.md`, and strips internal research logs, leads, and token/cost history. **Still review `history.md` and source transcriptions** before publishing publicly, in case a living person is mentioned in prose.
3. Images under 40 MB total are embedded directly into the single HTML file (`--embed` forces embedding; `--link` links to `sources/files/` instead).

## 8. Keeping your family data private in git

You can version-control your `~/my-family` folder in a **private** git repository. The generated `.gitignore` already ignores `.kintrace/` and `site/`, and includes commented lines if you want to exclude `people/` or `sources/files/` as well. Never commit personal family data into the `kintrace` software repo.

## 9. Troubleshooting

| Symptom | Cause / Fix |
|---|---|
| `` `claude` CLI not found on PATH `` | Install Claude Code and confirm `which claude` works in your shell, or set `claude_bin:` in `kintrace.yaml`. |
| Agents keep asking for permission | Run `claude` once interactively in the project folder and accept the "trust this folder" prompt so `.claude/settings.json` applies. |
| Overnight run stops when laptop lid closes | On macOS run `caffeinate -i kintrace night ...` (and keep power plugged in). |
| `kintrace watch` says address already in use | Pick another port: `kintrace watch --port 8778 --open`. |
| Changing `language:` didn't translate old stories | `language:` immediately switches the dashboard UI and future agent output. To rewrite existing notes, ask Claude in the project: *"Rewrite the stories and history.md in `<language>`."* |
| `site/index.html` is too large to email | Run `kintrace build --public --link` (or reduce scan resolution in `sources/files/`). |
