"""Load a kintrace research project from disk.

Project layout (created by `kintrace init`):

  kintrace.yaml          settings (root person, workers, budgets)
  people/<id>.md         one person per file: YAML frontmatter + markdown notes
  sources/<id>.md        one source per file: frontmatter (citation) + notes
  leads.yaml             the research queue (written only by the runner/planner)
  research-log/*.md      one log per research session, negative results included
  history.md             the family narrative written by the historian agent
  needs-you.md           tasks only a human can do (CAPTCHA, logins, paid sites)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import yamlite

DEFAULT_CONFIG = {
    "project": "My family history",
    "root": None,  # id of the person the tree is drawn from
    "language": "en",  # dashboard default and the language agents write stories and notes in (en, uk, ru, pl, ...)
    "workers": 3,  # parallel research agents
    "model": None,  # e.g. sonnet; None = Claude Code default
    "max_budget_usd_per_lead": None,  # passed to claude --max-budget-usd
    "night_budget_usd": None,  # stop scheduling once total cost reaches this
    "budget_usd": None,  # per run, Claude Code's cost figure
    "run_token_budget": None,
    "weekly_percent_per_run": None,  # Pro/Max plan limit, read from Claude Code's stream
    "stop_at_weekly_percent": None,
    "pause_at_five_hour_percent": None,
    "finish_by": None,
    "story_minutes": 12,
    "window_token_budget": None,  # self-imposed tokens per rolling 5h window
    "permission_mode": "acceptEdits",
    "allowed_tools": [
        "Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch",
        "Bash(curl:*)", "Bash(python3:*)", "Bash(ls:*)", "Bash(mkdir:*)", "Bash(kintrace:*)",
    ],
    "rate_limit_backoff_minutes": [15, 30, 60],
    "reset_margin_minutes": 2,
    "isolate_mcp": True,
    "mcp_config": None,
    "public_hide_living": True,
}


@dataclass
class Project:
    root: Path
    config: dict
    people: dict[str, dict] = field(default_factory=dict)
    sources: dict[str, dict] = field(default_factory=dict)
    leads: list[dict] = field(default_factory=list)
    logs: list[dict] = field(default_factory=list)
    history: str = ""
    needs_you: str = ""

    @property
    def state_dir(self) -> Path:
        d = self.root / ".kintrace"
        d.mkdir(exist_ok=True)
        return d

    def save_leads(self) -> None:
        save_leads(self.root, self.leads)


def _read_md_dir(d: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.md")):
        if f.name.startswith(("_", ".")) or f.name.lower() == "readme.md":
            continue
        meta, body = yamlite.split_frontmatter(f.read_text(encoding="utf-8"))
        meta = meta or {}
        meta.setdefault("id", f.stem)
        meta["_body"] = body
        meta["_file"] = str(f.relative_to(d.parent))
        out[str(meta["id"])] = meta
    return out


def find_root(start: Path | None = None) -> Path:
    p = (start or Path.cwd()).resolve()
    for cand in [p, *p.parents]:
        if (cand / "kintrace.yaml").exists():
            return cand
    raise SystemExit("No kintrace.yaml found here or above. Run `kintrace init <folder>` first.")


def load(root: Path | None = None) -> Project:
    root = find_root(root)
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(yamlite.loads((root / "kintrace.yaml").read_text(encoding="utf-8")) or {})
    proj = Project(root=root, config=cfg)
    proj.people = _read_md_dir(root / "people")
    proj.sources = _read_md_dir(root / "sources")
    lf = root / "leads.yaml"
    if lf.exists():
        proj.leads = [x for x in (yamlite.loads(lf.read_text(encoding="utf-8")) or []) if isinstance(x, dict)]
    logdir = root / "research-log"
    if logdir.is_dir():
        for f in sorted(logdir.glob("*.md"), reverse=True):
            meta, body = yamlite.split_frontmatter(f.read_text(encoding="utf-8"))
            proj.logs.append({**(meta or {}), "file": f.name, "_body": body})
    for name, attr in (("history.md", "history"), ("needs-you.md", "needs_you")):
        f = root / name
        if f.exists():
            setattr(proj, attr, f.read_text(encoding="utf-8"))
    return proj


def save_leads(root: Path, leads: list[dict]) -> None:
    header = (
        "# Research queue. Ranked by `kintrace next`; written by the runner and planner.\n"
        "# status: open | in_progress | done | blocked | needs_human | dropped\n\n"
    )
    clean = [{k: v for k, v in l.items() if not k.startswith("_")} for l in leads]
    tmp = root / "leads.yaml.tmp"
    tmp.write_text(header + yamlite.dumps(clean), encoding="utf-8")
    tmp.replace(root / "leads.yaml")


# ---------------------------------------------------------------- helpers
def year_of(value) -> int | None:
    if value is None:
        return None
    m = re.search(r"(1[0-9]{3}|20[0-9]{2})", str(value))
    return int(m.group(1)) if m else None


def as_list(v) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def children_index(people: dict[str, dict]) -> dict[str, list[str]]:
    idx: dict[str, list[str]] = {}
    for pid, p in people.items():
        for par in (p.get("father"), p.get("mother")):
            if par:
                idx.setdefault(str(par), []).append(pid)
    return idx


def generation_map(people: dict[str, dict], root_id: str | None) -> dict[str, int]:
    """Generations above the root (root = 0, parents = 1, ...). Only direct ancestors."""
    if not root_id or root_id not in people:
        return {}
    gen = {root_id: 0}
    frontier = [root_id]
    while frontier:
        nxt = []
        for pid in frontier:
            p = people.get(pid, {})
            for par in (p.get("father"), p.get("mother")):
                if par and str(par) in people and str(par) not in gen:
                    gen[str(par)] = gen[pid] + 1
                    nxt.append(str(par))
        frontier = nxt
    return gen


LANGUAGE_NAMES = {"en": "English", "uk": "Ukrainian", "ru": "Russian", "pl": "Polish", "fi": "Finnish", "de": "German",
                  "fr": "French", "es": "Spanish", "it": "Italian", "pt": "Portuguese", "he": "Hebrew", "lt": "Lithuanian",
                  "lv": "Latvian", "be": "Belarusian", "ro": "Romanian", "cs": "Czech", "sk": "Slovak", "hu": "Hungarian",
                  "yi": "Yiddish"}


def language_rule(cfg: dict) -> str:
    """The instruction that makes agents write for a family that reads another language. Empty for English."""
    code = str(cfg.get("language") or "en").strip()
    if code.lower() in ("en", "english", ""):
        return ""
    name = LANGUAGE_NAMES.get(code.lower(), code)
    return (f"\nLanguage: the family reads {name}. Write everything people read in {name}: the Story, Findings and "
            f"Open questions sections, the Value and \"Where found / why\" cells of the Facts table, source titles and "
            f"translations, history.md, timeline-context.yaml events, needs-you.md, lead goals and your result summary. "
            f"Keep names, places and quotations as written in the record (transcriptions stay in the original language). "
            f"Keep the file format in English: frontmatter keys, the Facts table header, the Fact names (Born, Died, "
            f"Father...) and the section headings (## Facts, ## Story...), because the dashboard translates those itself.\n")

