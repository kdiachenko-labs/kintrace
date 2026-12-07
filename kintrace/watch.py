"""`kintrace watch`: a live progress page on http://127.0.0.1:8777.

It reads the runner's files (.kintrace/state.json, runner.log, leads.yaml), so it works for a run that is
already going, started from any terminal. The buttons only write the same PAUSE / STOP files that
`kintrace pause` / `kintrace stop` write. It listens on 127.0.0.1 only.
"""
from __future__ import annotations

import json
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import build, model, runner, score

PAGE = Path(__file__).with_name("templates") / "progress.html"


def _alive(pid) -> bool:
    import os
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def status(root: Path) -> dict:
    proj = model.load(root)
    st = runner._load_state(proj)
    run = st.get("run") or {}
    now = time.time()
    by: dict[str, int] = {}
    for l in proj.leads:
        by[l.get("status", "open")] = by.get(l.get("status", "open"), 0) + 1
    leads = {l.get("id"): l for l in proj.leads}
    running = []
    for lid, info in (st.get("running") or {}).items():
        l = leads.get(lid, {})
        p = proj.people.get(str(l.get("person")), {})
        running.append({"id": lid, "goal": l.get("goal"), "person": l.get("person"), "name": p.get("name"),
                        "since": info.get("started"), "activity": info.get("activity"), "bytes": info.get("bytes")})
    log_f = proj.state_dir / "runner.log"
    log_lines = log_f.read_text(encoding="utf-8", errors="replace").splitlines()[-120:] if log_f.exists() else []
    # the runner is alive if its pid answers, or (for older runs without a pid) its log moved recently
    alive = _alive(run.get("pid")) if run.get("pid") else bool(st.get("running")) or (
        log_f.exists() and now - log_f.stat().st_mtime < 900)
    state = "idle"
    if alive and run.get("state") != "finished":
        state = run.get("state") or "running"
        if (proj.state_dir / "PAUSE").exists():
            state = "paused"
        elif st.get("paused_until", 0) > now:
            state = "waiting"
    elif run.get("state") == "finished":
        state = "finished"
    ranked = score.ranked(proj)[:8]
    needs = (proj.root / "needs-you.md")
    todos = needs.read_text(encoding="utf-8").count("- [ ]") if needs.exists() else 0
    dash = proj.root / "site" / "index.html"
    nights = st.get("night") or {}
    today = nights.get(datetime.now().strftime("%Y-%m-%d"), {})
    recent = [h for h in st.get("history", [])[-12:]][::-1]
    for h in recent:
        h["name"] = proj.people.get(str(leads.get(h.get("lead"), {}).get("person")), {}).get("name")
        h.setdefault("summary", leads.get(h.get("lead"), {}).get("last_result"))
    return {
        "project": proj.config.get("project"), "language": proj.config.get("language") or "en",
        "now": now, "state": state, "run": run, "running": running, "limits": st.get("limits") or {},
        "paused_until": st.get("paused_until", 0), "pause_file": (proj.state_dir / "PAUSE").exists(),
        "counts": by, "next": [{"id": l["id"], "goal": l.get("goal"), "person": l.get("person"),
                                "name": proj.people.get(str(l.get("person")), {}).get("name"),
                                "p": l.get("p_success"), "priority": l.get("_priority")} for l in ranked],
        "recent": recent, "today": today, "todos": todos, "log": log_lines,
        "people": len(proj.people), "sources": len(proj.sources),
        "dashboard": dash.exists(), "dashboard_time": dash.stat().st_mtime if dash.exists() else None,
        "budgets": {k: proj.config.get(k) for k in ("budget_usd", "night_budget_usd", "run_token_budget",
                                                    "weekly_percent_per_run", "stop_at_weekly_percent",
                                                    "pause_at_five_hour_percent")},
    }


class _Handler(BaseHTTPRequestHandler):
    root: Path = Path(".")

    def log_message(self, *args):  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        self.path = self.path.split("?")[0].split("#")[0]
        if self.path in ("/", "/index.html"):
            html = PAGE.read_text(encoding="utf-8").replace(
                "/*__KINTRACE_I18N__*/{}", json.dumps(build.translations(), ensure_ascii=False))
            self._send(200, html.encode(), "text/html; charset=utf-8")
        elif self.path.startswith("/api/status"):
            self._send(200, json.dumps(status(self.root), ensure_ascii=False, default=str).encode(), "application/json")
        elif self.path.startswith("/dashboard"):
            f = self.root / "site" / "index.html"
            if not f.exists():
                build.build(model.load(self.root))
            self._send(200, f.read_bytes(), "text/html; charset=utf-8")
        elif self.path.startswith("/sources/files/"):  # images for a dashboard built with --link
            f = (self.root / self.path.lstrip("/").split("?")[0]).resolve()
            if f.is_file() and (self.root / "sources" / "files").resolve() in f.parents:
                import mimetypes
                self._send(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "application/octet-stream")
            else:
                self._send(404, b"not found", "text/plain")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):  # noqa: N802
        # only same-origin requests from the page itself (a basic guard against other sites posting here)
        origin = self.headers.get("Origin") or ""
        host = self.headers.get("Host") or ""
        if origin and not origin.endswith("//" + host):
            return self._send(403, b"forbidden", "text/plain")
        sd = model.load(self.root).state_dir
        action = self.path.rsplit("/", 1)[-1]
        if action == "pause":
            (sd / "PAUSE").write_text(datetime.now().isoformat())
        elif action == "resume":
            (sd / "PAUSE").unlink(missing_ok=True)
            st = runner._load_state(model.load(self.root))
            st["paused_until"] = 0
            runner._save_state(model.load(self.root), st)
        elif action == "stop":
            (sd / "STOP").write_text(datetime.now().isoformat())
        elif action == "build":
            build.build(model.load(self.root))
        else:
            return self._send(404, b"unknown action", "text/plain")
        self._send(200, b'{"ok": true}', "application/json")


def serve(proj: model.Project, port: int = 8777, open_browser: bool = False) -> None:
    _Handler.root = proj.root
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Progress page: {url}  (Ctrl-C to stop the page; the research run is not affected)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print()
