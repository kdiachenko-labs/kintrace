"""The overnight runner: parallel research agents that pause on usage limits and resume.

How a night works
-----------------
1. Take the best-ranked open leads (see score.py), as many as there are free worker slots,
   skipping any lead whose person (or that person's parents) another worker is on, so two
   agents never edit the same file.
2. Start one headless Claude Code process per lead:
      claude -p <brief> --agent researcher --output-format stream-json --verbose --permission-mode acceptEdits ...
   The agent writes its findings into people/, sources/ and research-log/, then a small
   result file .kintrace/results/<lead>.json (status, new leads, needs-human items).
3. When a worker finishes, the runner records the tokens and cost it used, merges its result
   into leads.yaml and starts the next lead.
4. On a usage/rate limit, no new work starts. The runner sleeps until the reset time shown in
   the error (or backs off 15/30/60 min) and then resumes the same Claude session with
   `--resume <session_id>`, so no work is lost.
5. Stop and resume at any time: `kintrace pause` / `kintrace resume`, or Ctrl-C and run again.
   State lives in .kintrace/state.json, and leads that were in progress are picked up again.

Budgets ("watching the tokens")
-------------------------------
Per run (one `kintrace run` / `night`):
* budget_usd                 stop starting leads after this much (Claude Code's cost figure: real money
                             with an API key, an API-price estimate on a Pro/Max plan). Alias: night_budget_usd
* run_token_budget           stop starting leads after this many tokens
* weekly_percent_per_run     use at most this many points of the plan's weekly limit in this run
Plan limits (Pro/Max: read live from Claude Code's stream; best effort, undocumented):
* stop_at_weekly_percent     never push the weekly limit past this, e.g. 80, to keep the rest for yourself
* pause_at_five_hour_percent pause until the 5-hour window resets once it is this full
Rolling cap without plan data:
* window_token_budget        tokens per rolling 5-hour window; pause when reached
* max_budget_usd_per_lead    passed through to `claude --max-budget-usd`

Time
----
* stop_at   (--until HH:MM)            no new leads after this
* finish_by (--finish-by HH:MM, --for 3h)  everything done by then: new leads stop early enough for
                                       typical leads to finish, and stragglers are stopped (and resumed
                                       next run) a few minutes before, so the story and report still get built
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import model, score

WINDOW_SECONDS = 5 * 3600
DEFAULT_LEAD_MINUTES = 15
POLL_SECONDS = 5

RATE_LIMIT_PATTERNS = re.compile(
    r"usage limit|rate[_ ]limit|limit reached|limit will reset|resets? (at|in)|hit your limit|"
    r"\b429\b|overloaded|too many requests|weekly limit|5-hour limit",
    re.I,
)


# ---------------------------------------------------------------- state
def _load_state(proj: model.Project) -> dict:
    f = proj.state_dir / "state.json"
    if f.exists():
        try:
            return json.loads(f.read_text())
        except json.JSONDecodeError:
            pass
    return {"running": {}, "night": {}, "window": [], "paused_until": 0, "history": []}


def _save_state(proj: model.Project, st: dict) -> None:
    f = proj.state_dir / "state.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2))
    tmp.replace(f)


def log(proj: model.Project, msg: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(proj.state_dir / "runner.log", "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


# ---------------------------------------------------------------- rate limits
def parse_reset(text: str, now: datetime | None = None) -> datetime | None:
    """Find when a usage limit resets, from Claude Code's error text."""
    now = now or datetime.now()
    m = re.search(r"\|(\d{10})\b", text)  # "Claude AI usage limit reached|1767225600"
    if m:
        return datetime.fromtimestamp(int(m.group(1)))
    m = re.search(r"try again in (\d+)\s*(second|minute|hour)", text, re.I)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        return now + timedelta(**{unit + "s": n})
    m = re.search(r"resets?(?: at)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text, re.I)
    if m:
        h, mi, ap = int(m.group(1)) % 12, int(m.group(2) or 0), m.group(3).lower()
        h += 12 if ap == "pm" else 0
        t = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        return t if t > now else t + timedelta(days=1)
    return None


def is_rate_limited(result: dict, raw: str) -> bool:
    if result.get("api_error_status") in (429, 529):
        return True
    if result.get("is_error") or result.get("subtype", "").startswith("error") or not result:
        return bool(RATE_LIMIT_PATTERNS.search(str(result.get("result", "")) + raw[-4000:]))
    return False


# ---------------------------------------------------------------- worker output
def parse_output(raw: str) -> tuple[dict, dict, str, str | None]:
    """Read a worker's output: Claude Code stream-json lines (or one JSON object from older runs).

    Returns (final result, plan limits, latest activity, session id).
    Plan limits come from the stream's `rate_limit_event` lines (Pro/Max plans):
    {"five_hour": {"used": 48.0, "resets_at": 1796373600}, "seven_day": {...}}. They are undocumented,
    so everything here is best effort and missing data simply means "unknown".
    """
    result: dict = {}
    limits: dict = {}
    activity = ""
    session = None
    lines = [ln for ln in raw.splitlines() if ln.strip().startswith("{")]
    if not lines and "{" in raw:  # pretty-printed single object
        lines = [raw[raw.find("{"):]]
    for ln in lines:
        try:
            ev = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        session = ev.get("session_id") or session
        typ = ev.get("type")
        if typ == "result" or ("total_cost_usd" in ev and "type" not in ev):
            result = ev
        elif typ == "rate_limit_event":
            info = ev.get("rate_limit_info") or {}
            for name, w in (info.get("unifiedWindows") or {}).items():
                if isinstance(w, dict) and w.get("utilization") is not None:
                    u = float(w["utilization"])
                    limits[name] = {"used": round(u * 100 if u <= 1.5 else u, 1), "resets_at": w.get("resetsAt")}
        elif typ == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if c.get("type") == "tool_use":
                    inp = c.get("input") or {}
                    hint = inp.get("url") or inp.get("query") or inp.get("file_path") or inp.get("pattern") \
                        or inp.get("command") or inp.get("description") or ""
                    activity = f"{c.get('name')}: {str(hint)[:140]}"
                elif c.get("type") == "text" and c.get("text", "").strip():
                    activity = c["text"].strip().splitlines()[0][:160]
    if not result and len(lines) == 1:  # `--output-format json` from older kintrace versions
        try:
            one = json.loads(lines[0])
            result = one if isinstance(one, dict) and one.get("type") in (None, "result") else {}
        except json.JSONDecodeError:
            pass
    return result, limits, activity, session


# ---------------------------------------------------------------- briefs
def worker_brief(lead: dict, proj: model.Project) -> str:
    p = proj.people.get(str(lead.get("person")), {})
    facts = {k: v for k, v in p.items() if not k.startswith("_")}
    return f"""You are working on research lead {lead['id']} in this genealogy project.

Goal: {lead.get('goal')}
Person: {lead.get('person')} ({p.get('_file', 'no file yet')})
Known so far (frontmatter): {json.dumps(facts, ensure_ascii=False)}
Planner notes: {lead.get('notes') or '-'}
Suggested record sets: {', '.join(model.as_list(lead.get('record_sets'))) or '-'}
Attempts before this one: {int(lead.get('attempts') or 1) - 1}

Follow CLAUDE.md and your agent instructions. Edit only these files:
- people/{lead.get('person')}.md and a new people/*.md file for EVERY relative you discover
  (with father/mother/spouses links, so the family tree shows them)
- sources/*.md for each new source, with its URL AND a saved copy (download or screenshot) of each cited page
  in sources/files/, listed in files:
- for every person a record names: their Facts table rows and a rewritten Story (plain words, time order)
- research-log/{datetime.now():%Y-%m-%d}-{lead['id']}.md, logging every search, negative results included

When you are done, or when you are stuck, write .kintrace/results/{lead['id']}.json:
{{"status": "done|open|blocked|needs_human", "summary": "...", "p_success": 0.0-1.0,
  "new_leads": [{{"person": "id", "kind": "parents|birth|marriage|death|military|migration|verify|story",
                 "goal": "...", "p_success": 0.5, "value": 3, "cost": 2, "record_sets": ["..."], "notes": "..."}}],
  "needs_human": ["what a person must do, e.g. solve a CAPTCHA at <url>"]}}
Use status "open" only if more work on this same lead is likely to pay off next time.
Work without asking anyone: decide, grade and log. Use needs_human only for things software cannot do.
""" + model.language_rule(proj.config)


def build_cmd(proj: model.Project, brief: str, resume_session: str | None) -> list[str]:
    cfg = proj.config
    cmd = [cfg.get("claude_bin") or "claude", "-p", brief, "--output-format", "stream-json", "--verbose",
           "--permission-mode", str(cfg.get("permission_mode") or "acceptEdits")]
    if (proj.root / ".claude" / "agents" / "researcher.md").exists():
        cmd += ["--agent", "researcher"]
    tools = model.as_list(cfg.get("allowed_tools"))
    if tools:
        cmd += ["--allowedTools", ",".join(tools)]
    if cfg.get("model"):
        cmd += ["--model", str(cfg["model"])]
    if cfg.get("max_budget_usd_per_lead"):
        cmd += ["--max-budget-usd", str(cfg["max_budget_usd_per_lead"])]
    if cfg.get("isolate_mcp", True):
        # Workers only get the MCP servers in mcp_config (none by default): faster start, no OAuth noise.
        cmd += ["--strict-mcp-config"]
        if cfg.get("mcp_config"):
            cmd += ["--mcp-config", str(cfg["mcp_config"])]
    if resume_session:
        cmd += ["--resume", resume_session]
    return cmd


# ---------------------------------------------------------------- merging results
def merge_result(proj: model.Project, lead: dict, res: dict) -> None:
    status = res.get("status") or "open"
    if status not in ("done", "open", "blocked", "needs_human", "dropped"):
        status = "open"
    lead["status"] = status
    lead.pop("resume_session", None)
    if res.get("p_success") is not None:
        lead["p_success"] = res["p_success"]
    if res.get("summary"):
        lead["last_result"] = str(res["summary"])[:500]
    lead["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    for nl in res.get("new_leads") or []:
        if not isinstance(nl, dict) or not nl.get("goal"):
            continue
        nl = {k: v for k, v in nl.items() if k in
              ("person", "kind", "goal", "p_success", "value", "cost", "record_sets", "notes", "after")}
        dup = any(str(l.get("person")) == str(nl.get("person")) and l.get("kind") == nl.get("kind")
                  and l.get("status") in ("open", "in_progress", "needs_human") for l in proj.leads)
        if dup:
            continue  # someone already queued this question for this person
        nl.update({"id": score.next_id(proj), "status": "open", "attempts": 0, "from": lead["id"]})
        proj.leads.append(nl)
    asks = [a for a in (res.get("needs_human") or []) if a]
    if asks:
        f = proj.root / "needs-you.md"
        old = f.read_text(encoding="utf-8") if f.exists() else "# Things only you can do\n\n"
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(old.rstrip() + "\n" + "".join(f"- [ ] **{lead['id']}** {a}\n" for a in asks))


def _usage(result: dict) -> tuple[int, float]:
    u = result.get("usage") or {}
    tokens = sum(int(u.get(k) or 0) for k in
                 ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
    return tokens, float(result.get("total_cost_usd") or 0)


# ---------------------------------------------------------------- the loop
class Runner:
    def __init__(self, proj: model.Project, workers: int | None = None, dry_run: bool = False,
                 stop_at: datetime | None = None, max_leads: int | None = None, finish_by: datetime | None = None,
                 reserve_minutes: float = 0):
        self.proj = proj
        self.workers = int(workers or proj.config.get("workers") or 3)
        self.dry_run = dry_run
        self.stop_at = stop_at
        self.finish_by = finish_by
        # workers must be done this long before finish_by (time for the story and the report)
        self.reserve = timedelta(minutes=float(reserve_minutes))
        self.max_leads = max_leads
        self.started = 0
        self.procs: dict[str, tuple[subprocess.Popen, Path, float]] = {}
        self.st = _load_state(proj)
        self.night_key = datetime.now().strftime("%Y-%m-%d")
        self.st["night"].setdefault(self.night_key, {"cost": 0.0, "tokens": 0, "leads": 0})
        self.st.setdefault("limits", {})
        self.run_stats = {"started": time.time(), "tokens": 0, "cost": 0.0, "leads": 0, "weekly_start": None}
        self.stopping = False
        self._publish_run_info()

    # -- what the progress page shows
    def _publish_run_info(self) -> None:
        cfg = self.proj.config
        self.st["run"] = {
            **self.run_stats, "workers": self.workers, "dry_run": self.dry_run, "pid": os.getpid(),
            "stop_at": self.stop_at.timestamp() if self.stop_at else None,
            "finish_by": self.finish_by.timestamp() if self.finish_by else None,
            "last_start_at": self._last_start_at().timestamp() if self._last_start_at() else None,
            "workers_deadline": self._workers_deadline().timestamp() if self._workers_deadline() else None,
            "budgets": {k: cfg.get(k) for k in ("budget_usd", "night_budget_usd", "run_token_budget",
                                                 "weekly_percent_per_run", "stop_at_weekly_percent",
                                                 "pause_at_five_hour_percent", "window_token_budget")},
            "state": "stopping" if self.stopping else "running", "updated": time.time()}

    def _typical_lead(self) -> timedelta:
        mins = sorted(h.get("minutes") for h in self.st.get("history", []) if h.get("minutes"))
        m = mins[len(mins) // 2] if len(mins) >= 3 else DEFAULT_LEAD_MINUTES
        return timedelta(minutes=min(max(m, 3), 45))

    def _workers_deadline(self) -> datetime | None:
        return self.finish_by - self.reserve if self.finish_by else None

    def _last_start_at(self) -> datetime | None:
        cands = [x for x in (self.stop_at, self._workers_deadline() - self._typical_lead()
                             if self._workers_deadline() else None) if x]
        return min(cands) if cands else None

    # -- budgets
    def _window_tokens(self) -> int:
        cutoff = time.time() - WINDOW_SECONDS
        self.st["window"] = [w for w in self.st["window"] if w[0] >= cutoff]
        return sum(w[1] for w in self.st["window"])

    def _budget_block(self) -> str | None:
        cfg, run = self.proj.config, self.run_stats
        usd = cfg.get("budget_usd") or cfg.get("night_budget_usd")
        if usd and run["cost"] >= float(usd):
            return f"budget ${float(usd):g} for this run reached"
        if cfg.get("run_token_budget") and run["tokens"] >= int(cfg["run_token_budget"]):
            return f"token budget {int(cfg['run_token_budget']):,} for this run reached"
        week = (self.st.get("limits") or {}).get("seven_day") or {}
        if week.get("used") is not None:
            if cfg.get("stop_at_weekly_percent") and week["used"] >= float(cfg["stop_at_weekly_percent"]):
                return f"weekly plan limit at {week['used']:g}% (your stop: {cfg['stop_at_weekly_percent']}%)"
            if cfg.get("weekly_percent_per_run") and run["weekly_start"] is not None \
                    and week["used"] - run["weekly_start"] >= float(cfg["weekly_percent_per_run"]):
                return f"this run used {week['used'] - run['weekly_start']:.0f} points of the weekly limit " \
                       f"(your cap: {cfg['weekly_percent_per_run']})"
        five = (self.st.get("limits") or {}).get("five_hour") or {}
        if cfg.get("pause_at_five_hour_percent") and five.get("used") is not None \
                and five["used"] >= float(cfg["pause_at_five_hour_percent"]) and five.get("resets_at"):
            self.st["paused_until"] = max(self.st.get("paused_until", 0),
                                          float(five["resets_at"]) + 60 * float(cfg.get("reset_margin_minutes", 2)))
            return f"5-hour plan limit at {five['used']:g}%: waiting for the reset"
        wb = cfg.get("window_token_budget")
        if wb and self._window_tokens() >= int(wb):
            oldest = min(w[0] for w in self.st["window"])
            self.st["paused_until"] = max(self.st.get("paused_until", 0), oldest + WINDOW_SECONDS)
            return f"5-hour token budget {wb} reached"
        last = self._last_start_at()
        if last and datetime.now() >= last:
            return "finish time is near" if self.finish_by and (not self.stop_at or last < self.stop_at) \
                else "stop time reached"
        if self.max_leads is not None and self.started >= self.max_leads:
            return "max leads reached"
        return None

    # -- scheduling
    def _locked_people(self) -> set[str]:
        locked: set[str] = set()
        for lid in self.procs:
            lead = self._lead(lid)
            if lead:
                locked |= self._footprint(lead)
        return locked

    def _footprint(self, lead: dict) -> set[str]:
        pid = str(lead.get("person"))
        p = self.proj.people.get(pid, {})
        return {pid} | {str(x) for x in (p.get("father"), p.get("mother")) if x}

    def _lead(self, lid: str) -> dict | None:
        return next((l for l in self.proj.leads if l.get("id") == lid), None)

    def _start(self, lead: dict) -> None:
        resume = lead.get("resume_session")
        if not self.dry_run:
            lead["status"] = "in_progress"
            if not resume:
                lead["attempts"] = int(lead.get("attempts") or 0) + 1
            self.proj.save_leads()
        brief = worker_brief(lead, self.proj) if not resume else (
            "You were interrupted by a usage limit. Continue lead "
            f"{lead['id']} where you left off, then write .kintrace/results/{lead['id']}.json.")
        cmd = build_cmd(self.proj, brief, resume)
        runs = self.proj.state_dir / "runs"
        runs.mkdir(exist_ok=True)
        out = runs / f"{lead['id']}-{datetime.now():%Y%m%d-%H%M%S}.json"
        (self.proj.state_dir / "results").mkdir(exist_ok=True)
        log(self.proj, f"start {lead['id']} ({lead.get('person')}): {lead.get('goal')}"
                       + (" [resume]" if resume else "") + f"  priority={lead.get('_priority')}")
        if self.dry_run:
            log(self.proj, "  dry-run: " + " ".join(cmd[:2]) + " <brief> " + " ".join(cmd[3:]))
            self.started += 1
            return
        with open(out, "w", encoding="utf-8") as fh:
            proc = subprocess.Popen(cmd, cwd=self.proj.root, stdout=fh, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
        self.procs[lead["id"]] = (proc, out, time.time())
        self.st["running"][lead["id"]] = {"pid": proc.pid, "out": str(out), "started": time.time()}
        self.started += 1
        self.run_stats["leads"] += 1
        self.st["night"][self.night_key]["leads"] += 1
        _save_state(self.proj, self.st)

    def _fill_slots(self) -> None:
        stop = self.proj.state_dir / "STOP"
        if stop.exists():  # "finish after the current leads" from `kintrace stop` or the progress page
            stop.unlink()
            self.stopping = True
            log(self.proj, "stop requested: letting running workers finish, starting nothing new")
        if self.stopping or (self.proj.state_dir / "PAUSE").exists():
            return
        if time.time() < self.st.get("paused_until", 0):
            return
        reason = self._budget_block()
        if reason:
            if not getattr(self, "_announced", None) == reason:
                log(self.proj, f"not starting new leads: {reason}")
                self._announced = reason
            return
        self._announced = None
        locked = self._locked_people()
        # interrupted leads first (resume), then by priority
        candidates = [l for l in self.proj.leads if l.get("resume_session") and l.get("status") == "open"]
        candidates += [l for l in score.ranked(self.proj) if l not in candidates]
        for lead in candidates:
            if len(self.procs) >= self.workers:
                break
            if self._budget_block():
                break
            fp = self._footprint(lead)
            if fp & locked:
                continue
            self._start(lead)
            locked |= fp

    def _reap(self) -> None:
        for lid, (proc, out, t0) in list(self.procs.items()):
            if proc.poll() is None:
                continue
            del self.procs[lid]
            self.st["running"].pop(lid, None)
            raw = out.read_text(encoding="utf-8", errors="replace") if out.exists() else ""
            result, limits, _, session = parse_output(raw)
            if session and not result.get("session_id"):
                result["session_id"] = session
            self._note_limits(limits)
            tokens, cost = _usage(result)
            night = self.st["night"][self.night_key]
            night["tokens"] += tokens
            night["cost"] = round(night["cost"] + cost, 4)
            self.run_stats["tokens"] += tokens
            self.run_stats["cost"] = round(self.run_stats["cost"] + cost, 4)
            self.st["window"].append([time.time(), tokens])
            lead = self._lead(lid)
            if lead is None:
                continue
            mins = (time.time() - t0) / 60
            if getattr(proc, "_kintrace_cut", False):  # stopped at the finish time: continue next run
                lead["status"] = "open"
                if result.get("session_id"):
                    lead["resume_session"] = result["session_id"]
                log(self.proj, f"cut   {lid} at the finish time after {mins:.0f} min; it will resume next run")
            elif is_rate_limited(result, raw):
                reset = parse_reset(str(result.get("result", "")) + raw[-4000:])
                backoffs = model.as_list(self.proj.config.get("rate_limit_backoff_minutes")) or [15]
                n = self.st.get("backoff_n", 0)
                if reset is None:
                    reset = datetime.now() + timedelta(minutes=float(backoffs[min(n, len(backoffs) - 1)]))
                    self.st["backoff_n"] = n + 1
                reset += timedelta(minutes=float(self.proj.config.get("reset_margin_minutes", 2)))  # safety margin
                self.st["paused_until"] = max(self.st.get("paused_until", 0), reset.timestamp())
                lead["status"] = "open"
                if result.get("session_id"):
                    lead["resume_session"] = result["session_id"]
                log(self.proj, f"usage limit on {lid}: pausing until {reset:%H:%M}, will resume session")
            else:
                self.st["backoff_n"] = 0
                rf = self.proj.state_dir / "results" / f"{lid}.json"
                res = {}
                if rf.exists():
                    try:
                        res = json.loads(rf.read_text(encoding="utf-8"))
                    except json.JSONDecodeError:
                        res = {"status": "open", "summary": "result file was not valid JSON"}
                    rf.rename(rf.with_name(f"{lid}-{datetime.now():%Y%m%d-%H%M%S}.done.json"))
                elif result.get("is_error"):
                    res = {"status": "open", "summary": f"worker error: {str(result.get('result'))[:300]}"}
                else:
                    res = {"status": "open", "summary": (result.get("result") or "")[:300]}
                merge_result(self.proj, lead, res)
                log(self.proj, f"done  {lid} -> {lead['status']} in {mins:.0f} min, "
                               f"{tokens:,} tokens, ${cost:.2f}. {lead.get('last_result', '')[:120]}")
            self.proj.save_leads()
            self._rebuild()
            self.st["history"].append({"lead": lid, "t": time.time(), "tokens": tokens, "cost": cost,
                                       "status": lead.get("status"), "minutes": round(mins, 1),
                                       "summary": str(lead.get("last_result") or "")[:300]})
            self.st["history"] = self.st["history"][-500:]
            _save_state(self.proj, self.st)

    def _rebuild(self) -> None:
        """Refresh the dashboard after each lead, so new people show up in the tree right away."""
        if self.dry_run or not self.proj.config.get("rebuild_after_each_lead", True):
            return
        try:
            from . import build
            build.build(model.load(self.proj.root))
        except Exception as e:  # never let a dashboard problem stop the research
            log(self.proj, f"dashboard rebuild failed: {e}")

    def _note_limits(self, limits: dict) -> None:
        if not limits:
            return
        self.st["limits"] = {**(self.st.get("limits") or {}), **limits, "t": time.time()}
        if self.run_stats["weekly_start"] is None and limits.get("seven_day"):
            self.run_stats["weekly_start"] = limits["seven_day"]["used"]

    def _watch_running(self) -> None:
        """Live view of running workers (latest action, plan limits), and the finish-time cut."""
        deadline = self._workers_deadline()
        for lid, (proc, out, t0) in self.procs.items():
            try:
                with open(out, "rb") as fh:
                    fh.seek(0, 2)
                    size = fh.tell()
                    fh.seek(max(0, size - 200_000))
                    tail = fh.read().decode("utf-8", errors="replace")
            except OSError:
                continue
            _, limits, activity, session = parse_output(tail)
            self._note_limits(limits)
            info = self.st["running"].setdefault(lid, {"pid": proc.pid, "out": str(out), "started": t0})
            if activity:
                info["activity"] = activity
            if session:
                info["session"] = session
            info["bytes"] = size
            if deadline and datetime.now() >= deadline and proc.poll() is None and not getattr(proc, "_kintrace_cut", False):
                proc._kintrace_cut = True  # type: ignore[attr-defined]
                log(self.proj, f"finish time: stopping {lid} so the report is ready on time")
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def _recover(self) -> None:
        """Leads left in_progress by a crash or Ctrl-C go back to the queue."""
        for l in self.proj.leads:
            if l.get("status") == "in_progress":
                l["status"] = "open"
                info = self.st["running"].get(l.get("id"), {})
                out = Path(info.get("out", "")) if info else None
                if out and out.exists():
                    try:
                        sid = parse_output(out.read_text(encoding="utf-8", errors="replace"))[3]
                        if sid:
                            l["resume_session"] = sid
                    except OSError:
                        pass
                log(self.proj, f"recovered interrupted lead {l.get('id')}")
        self.st["running"] = {}
        self.proj.save_leads()

    def run(self) -> None:
        if not self.dry_run and not shutil.which(self.proj.config.get("claude_bin") or "claude"):
            raise SystemExit("`claude` CLI not found on PATH. Install Claude Code first.")
        if not self.dry_run:
            self._recover()

        def _graceful(signum, frame):  # noqa: ARG001
            if self.stopping:
                log(self.proj, "second interrupt: stopping workers now")
                for proc, _, _ in self.procs.values():
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                sys.exit(130)
            self.stopping = True
            log(self.proj, "stopping: letting running workers finish (Ctrl-C again to kill them)")

        signal.signal(signal.SIGINT, _graceful)
        signal.signal(signal.SIGTERM, _graceful)
        log(self.proj, f"kintrace runner: {self.workers} workers, {len(score.ranked(self.proj))} leads ready")
        last_status = 0.0
        while True:
            self._reap()
            self._fill_slots()
            self._watch_running()
            self._publish_run_info()
            if self.dry_run:
                break
            if not self.procs:
                if self.stopping:
                    break
                waiting = time.time() < self.st.get("paused_until", 0) or (self.proj.state_dir / "PAUSE").exists()
                if not waiting and (self._budget_block() or not score.ranked(self.proj)):
                    log(self.proj, "nothing left to start: " + (self._budget_block() or "queue is empty"))
                    break
            if time.time() - last_status > 600:
                last_status = time.time()
                n = self.st["night"][self.night_key]
                pu = self.st.get("paused_until", 0)
                log(self.proj, f"status: {len(self.procs)} running, tonight {n['leads']} leads, "
                               f"{n['tokens']:,} tokens, ${n['cost']:.2f}"
                               + (f", paused until {datetime.fromtimestamp(pu):%H:%M}" if pu > time.time() else ""))
            _save_state(self.proj, self.st)
            time.sleep(float(self.proj.config.get("poll_seconds") or POLL_SECONDS))
        self._publish_run_info()
        self.st["run"]["state"] = "finished"
        self.st["run"]["ended"] = time.time()
        _save_state(self.proj, self.st)
        n = self.run_stats
        log(self.proj, f"finished: {n['leads']} leads this run, {n['tokens']:,} tokens, ${n['cost']:.2f}")
