"""kintrace command line."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import __version__, build, gedcom, model, runner, score

HERE = Path(__file__).resolve().parent
TEMPLATE_DIRS = [HERE / "project_template"]


def _template() -> Path:
    for d in TEMPLATE_DIRS:
        if d.is_dir():
            return d
    raise SystemExit("project template not found")


def cmd_init(a):
    dest = Path(a.folder).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    tpl = _template()
    copied = 0
    for src in tpl.rglob("*"):
        rel = src.relative_to(tpl)
        out = dest / rel
        if src.is_dir():
            out.mkdir(parents=True, exist_ok=True)
        elif not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, out)
            copied += 1
    if a.name:
        cfg = dest / "kintrace.yaml"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace("My family history", a.name), encoding="utf-8")
    print(f"Created a kintrace project in {dest} ({copied} files).")
    print("Next: cd into it, run `claude`, and type /kin-start to tell Claude what your family already knows.")


def cmd_next(a):
    proj = model.load()
    rows = score.ranked(proj)
    if not rows:
        print("No open leads. Run `kintrace gaps --add` or `kintrace plan`.")
        return
    print(f"{'lead':6} {'prio':>6} {'p':>5} {'val':>4} {'cost':>4} {'try':>3}  goal")
    for l in rows[: a.n]:
        est = score.heuristic_estimate(l, proj)
        p = l.get("p_success") if l.get("p_success") is not None else f"~{est['p_success']}"
        print(f"{l.get('id', ''):6} {l['_priority']:6.2f} {str(p):>5} {str(l.get('value') or '~' + str(est['value'])):>4} "
              f"{str(l.get('cost') or '~' + str(est['cost'])):>4} {int(l.get('attempts') or 0):3}  "
              f"{l.get('goal')}  [{l.get('person')}]")


def cmd_gaps(a):
    proj = model.load()
    found = score.gaps(proj)
    if not found:
        print("No obvious gaps (or no `root` set in kintrace.yaml).")
        return
    for g in found:
        print(f"- {g['kind']:8} {g['goal']}")
    if a.add:
        for g in found:
            proj.leads.append({"id": score.next_id(proj), "status": "open", "attempts": 0, **g})
        proj.save_leads()
        print(f"Added {len(found)} leads to leads.yaml. Run `kintrace plan` to have Claude estimate them.")


def _claude(proj: model.Project, agent: str, prompt: str, interactive: bool = False) -> int:
    cfg = proj.config
    prompt = prompt + model.language_rule(cfg)
    cmd = [cfg.get("claude_bin") or "claude"]
    if not interactive:
        cmd += ["-p", prompt, "--permission-mode", str(cfg.get("permission_mode") or "acceptEdits")]
        tools = model.as_list(cfg.get("allowed_tools"))
        if tools:
            cmd += ["--allowedTools", ",".join(tools)]
    else:
        cmd += [prompt]
    cmd += ["--agent", agent]
    if cfg.get("model"):
        cmd += ["--model", str(cfg["model"])]
    print("$ " + " ".join(c if len(c) < 60 else c[:57] + "..." for c in cmd), flush=True)
    return subprocess.call(cmd, cwd=proj.root, stdin=None if interactive else subprocess.DEVNULL)


def cmd_plan(a):
    proj = model.load()
    _claude(proj, "planner", "Review the tree and leads.yaml. Add leads for the most promising gaps, "
                             "re-estimate p_success/value/cost for every open lead using docs in CLAUDE.md, "
                             "drop dead ends, and say which 5 leads should go first and why.")


def cmd_story(a):
    proj = model.load()
    _claude(proj, "historian", "Update history.md from the people files, sources and research logs. "
                               "Keep every claim traceable to a source and mark uncertain parts.")


def _parse_until(s: str | None) -> datetime | None:
    if not s:
        return None
    if isinstance(s, int):  # PyYAML reads an unquoted 07:00 as 420 (base 60)
        s = f"{s // 60}:{s % 60:02d}"
    now = datetime.now()
    h, _, m = str(s).partition(":")
    t = now.replace(hour=int(h), minute=int(m or 0), second=0, microsecond=0)
    return t if t > now else t + timedelta(days=1)


def _parse_duration(s: str | None) -> timedelta | None:
    """'90m', '3h', '2h30m', '1.5h' -> timedelta."""
    if not s:
        return None
    import re
    m = re.fullmatch(r"\s*(?:(\d+(?:\.\d+)?)\s*h)?\s*(?:(\d+)\s*m(?:in)?)?\s*", s.lower())
    if not m or not (m.group(1) or m.group(2)):
        raise SystemExit(f"--for: cannot read {s!r}; use e.g. 90m, 3h or 2h30m")
    return timedelta(hours=float(m.group(1) or 0), minutes=int(m.group(2) or 0))


def _apply_limits(proj: model.Project, a) -> datetime | None:
    """Command-line budgets override kintrace.yaml for this run. Returns finish_by."""
    for opt, key in (("budget_usd", "budget_usd"), ("tokens", "run_token_budget"),
                     ("weekly_percent", "weekly_percent_per_run"), ("stop_at_weekly", "stop_at_weekly_percent")):
        v = getattr(a, opt, None)
        if v is not None:
            proj.config[key] = v
    finish = _parse_until(getattr(a, "finish_by", None) or proj.config.get("finish_by"))
    dur = _parse_duration(getattr(a, "for_", None))
    if dur:
        f2 = datetime.now() + dur
        finish = min(finish, f2) if finish else f2
    return finish


def cmd_run(a):
    proj = model.load()
    finish = _apply_limits(proj, a)
    runner.Runner(proj, workers=a.workers, dry_run=a.dry_run, stop_at=_parse_until(a.until),
                  max_leads=a.max_leads, finish_by=finish, reserve_minutes=0 if a.no_build else 2).run()
    if not a.dry_run and not a.no_build:
        print("dashboard:", build.build(model.load()))


def cmd_night(a):
    """plan -> run -> story -> build: the one command to leave running overnight."""
    proj = model.load()
    finish = _apply_limits(proj, a)  # read before planning, so --for counts from now
    if not a.skip_plan:
        cmd_plan(a)
    proj = model.load()
    _apply_limits(proj, a)
    reserve = float(proj.config.get("story_minutes", 12)) if not a.skip_story else 2
    runner.Runner(proj, workers=a.workers, stop_at=_parse_until(a.until), max_leads=a.max_leads,
                  finish_by=finish, reserve_minutes=reserve).run()
    proj = model.load()
    if not a.skip_story:
        cmd_story(a)
    out = build.build(model.load())
    print(f"Your family dashboard is ready: {out}")
    if a.open:
        _open(out)


def cmd_build(a):
    proj = model.load()
    embed = True if a.embed else False if a.link else None
    out = build.build(proj, Path(a.out) if a.out else None, public=a.public, embed=embed)
    print(f"Wrote {out}")
    if a.open:
        _open(out)


def _open(path: Path) -> None:
    import webbrowser
    webbrowser.open(path.resolve().as_uri())


def cmd_gedcom(a):
    proj = model.load()
    out = gedcom.export(proj, Path(a.out or proj.root / "site" / "family.ged"), public=not a.private)
    print(f"Wrote {out}")


def cmd_pause(a):
    proj = model.load()
    (proj.state_dir / "PAUSE").write_text(datetime.now().isoformat())
    print("Paused: running agents finish their lead, no new ones start. `kintrace resume` to continue.")


def cmd_resume(a):
    proj = model.load()
    f = proj.state_dir / "PAUSE"
    if f.exists():
        f.unlink()
    st = runner._load_state(proj)
    st["paused_until"] = 0
    runner._save_state(proj, st)
    print("Resumed.")


def cmd_stop(a):
    proj = model.load()
    (proj.state_dir / "STOP").write_text(datetime.now().isoformat())
    print("Stopping: running agents finish their lead, then the run ends (the story and report are still built).")


def cmd_watch(a):
    from . import watch
    watch.serve(model.load(), port=a.port, open_browser=a.open)


def cmd_status(a):
    proj = model.load()
    st = runner._load_state(proj)
    by: dict[str, int] = {}
    for l in proj.leads:
        by[l.get("status", "open")] = by.get(l.get("status", "open"), 0) + 1
    print(f"{proj.config.get('project')}: {len(proj.people)} people, {len(proj.sources)} sources")
    print("leads: " + ", ".join(f"{k} {v}" for k, v in sorted(by.items())))
    if (proj.state_dir / "PAUSE").exists():
        print("PAUSED by `kintrace pause`")
    pu = st.get("paused_until", 0)
    if pu and pu > datetime.now().timestamp():
        print(f"waiting for usage limit reset until {datetime.fromtimestamp(pu):%Y-%m-%d %H:%M}")
    for k, n in sorted(st.get("night", {}).items())[-5:]:
        print(f"  {k}: {n['leads']} leads, {n['tokens']:,} tokens, ${n['cost']:.2f}")
    if st.get("running"):
        print("running: " + ", ".join(st["running"]))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kintrace", description="Overnight, multi-agent genealogy research with Claude Code.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="create a new research project")
    p.add_argument("folder")
    p.add_argument("--name")
    p.set_defaults(f=cmd_init)

    p = sub.add_parser("next", help="show the best leads to work on")
    p.add_argument("-n", type=int, default=15)
    p.set_defaults(f=cmd_next)

    p = sub.add_parser("gaps", help="find holes in the tree and suggest leads")
    p.add_argument("--add", action="store_true", help="append the suggestions to leads.yaml")
    p.set_defaults(f=cmd_gaps)

    sub.add_parser("plan", help="ask the planner agent to (re)estimate and rank leads").set_defaults(f=cmd_plan)
    sub.add_parser("story", help="ask the historian agent to update history.md").set_defaults(f=cmd_story)

    for name, fn, hlp in (("run", cmd_run, "run research agents in parallel until the queue or budget runs out"),
                          ("night", cmd_night, "plan, run, write the story and build the report (leave overnight)")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("-w", "--workers", type=int)
        p.add_argument("--until", help="stop starting new leads at HH:MM, e.g. 07:00")
        p.add_argument("--finish-by", help="have everything done, report included, by HH:MM")
        p.add_argument("--for", dest="for_", metavar="DURATION", help="run for this long, e.g. 3h or 90m (report included)")
        p.add_argument("--budget-usd", type=float, help="stop starting leads after this cost (Claude Code's figure)")
        p.add_argument("--tokens", type=int, help="stop starting leads after this many tokens")
        p.add_argument("--weekly-percent", type=float, help="use at most this many points of the weekly plan limit")
        p.add_argument("--stop-at-weekly", type=float, help="stop when the weekly plan limit reaches this %%")
        p.add_argument("--max-leads", type=int)
        if name == "run":
            p.add_argument("--dry-run", action="store_true")
            p.add_argument("--no-build", action="store_true")
        else:
            p.add_argument("--skip-plan", action="store_true")
            p.add_argument("--skip-story", action="store_true")
            p.add_argument("--open", action="store_true", help="open the dashboard when done")
        p.set_defaults(f=fn)

    p = sub.add_parser("build", help="build the HTML report (tree, sources, findings, story)")
    p.add_argument("--out")
    p.add_argument("--public", action="store_true", help="hide living people and the needs-you list")
    p.add_argument("--embed", action="store_true", help="always embed document images (one shareable file)")
    p.add_argument("--link", action="store_true", help="never embed; link to files in sources/files/")
    p.add_argument("--open", action="store_true", help="open the dashboard in your browser")
    p.set_defaults(f=cmd_build)

    p = sub.add_parser("gedcom", help="export GEDCOM 5.5.1")
    p.add_argument("--out")
    p.add_argument("--private", action="store_true", help="include living people")
    p.set_defaults(f=cmd_gedcom)

    sub.add_parser("pause", help="stop starting new leads").set_defaults(f=cmd_pause)
    sub.add_parser("resume", help="undo pause and clear a usage-limit wait").set_defaults(f=cmd_resume)
    sub.add_parser("status", help="queue, usage tonight, pause state").set_defaults(f=cmd_status)
    sub.add_parser("stop", help="finish the running leads, then end the run").set_defaults(f=cmd_stop)
    p = sub.add_parser("watch", help="live progress page in your browser (http://127.0.0.1:8777)")
    p.add_argument("--port", type=int, default=8777)
    p.add_argument("--open", action="store_true", help="open it in your browser")
    p.set_defaults(f=cmd_watch)

    a = ap.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    sys.exit(main())
