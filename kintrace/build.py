"""Build the dashboard: one offline HTML file with the tree, people, evidence, documents, timeline and story."""
from __future__ import annotations

import base64
import json
import mimetypes
import re
from datetime import datetime
from pathlib import Path

from . import model, score

TEMPLATE = Path(__file__).with_name("templates") / "viewer.html"
GRADES = ("D", "P", "F", "H")
EVENT_FACTS = {"born": "birth", "baptised": "baptism", "baptized": "baptism", "christened": "baptism",
               "died": "death", "buried": "burial", "married": "marriage", "marriage": "marriage",
               "military": "military", "migration": "migration", "emigrated": "migration",
               "residence": "residence", "census": "census", "education": "education"}


# ---------------------------------------------------------------- parsing person bodies
def sections(body: str) -> dict[str, str]:
    """Split markdown into {heading_lower: text}. Text before the first heading goes under ''."""
    out: dict[str, str] = {}
    cur, buf = "", []
    for line in (body or "").splitlines():
        m = re.match(r"^#{2,3}\s+(.*)", line)
        if m:
            out[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1).strip().lower(), []
        else:
            buf.append(line)
    out[cur] = "\n".join(buf).strip()
    return {k: v for k, v in out.items() if v}


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def source_ids(text: str, known: dict) -> list[str]:
    ids = re.findall(r"\b(S\d{1,5})\b", text or "")
    for m in re.findall(r"\(\.\./sources/([\w\-]+)\.md\)", text or ""):
        ids.append(m)
    for token in re.split(r"[,;\s]+", text or ""):
        if token in known:
            ids.append(token)
    seen, out = set(), []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _grade(text: str) -> str:
    t = (text or "").strip().upper().strip("[]*")
    if t[:1] in GRADES:
        return t[:1]
    low = (text or "").lower()
    for word, g in (("document", "D"), ("probab", "P"), ("family", "F"), ("hypo", "H"), ("possib", "H")):
        if word in low:
            return g
    return ""


def parse_facts(text: str, known_sources: dict) -> list[dict]:
    """Read the markdown Facts table into structured rows."""
    rows = [l for l in (text or "").splitlines() if l.strip().startswith("|")]
    if len(rows) < 2:
        return []
    head = [h.lower() for h in _cells(rows[0])]

    def col(*names):
        for i, h in enumerate(head):
            if any(n in h for n in names):
                return i
        return None

    ci = {"fact": col("fact", "event"), "value": col("value", "detail"), "grade": col("grade", "confidence", "certainty"),
          "source": col("source"), "note": col("where", "note", "why", "comment")}
    facts = []
    for r in rows[1:]:
        if re.match(r"^\s*\|?\s*:?-{2,}", r):
            continue
        c = _cells(r)
        get = lambda k: (c[ci[k]] if ci[k] is not None and ci[k] < len(c) else "")  # noqa: E731
        fact, value = get("fact"), get("value")
        if not fact and not value:
            continue
        src_text = get("source")
        facts.append({"fact": fact, "value": value, "grade": _grade(get("grade")),
                      "sources": source_ids(src_text, known_sources),
                      "source_text": src_text, "note": get("note")})
    return facts


def facts_from_frontmatter(p: dict) -> list[dict]:
    srcs = [str(s) for s in model.as_list(p.get("sources"))]
    out = []
    for key, label in (("birth", "Born"), ("death", "Died")):
        val = ", ".join(str(x) for x in (p.get(f"{key}_date"), p.get(f"{key}_place")) if x)
        if val:
            out.append({"fact": label, "value": val, "grade": str(p.get(f"{key}_grade") or ""),
                        "sources": srcs if p.get(f"{key}_grade") == "D" else [], "source_text": "", "note": ""})
    for key, label in (("occupation", "Occupation"), ("religion", "Religion")):
        if p.get(key):
            out.append({"fact": label, "value": str(p[key]), "grade": "", "sources": [], "source_text": "", "note": ""})
    return out


MULTI_VALUED = {"residence", "child", "children", "sibling", "siblings", "occupation", "military", "award", "migration",
                "education", "name variant", "spouse", "note", "photo", "religion"}


def group_facts(facts: list[dict]) -> list[dict]:
    """Group rows that share a Fact name, so alternatives show together."""
    groups: dict[str, dict] = {}
    order = []
    for f in facts:
        key = f["fact"].strip().lower()
        if key not in groups:
            groups[key] = {"fact": f["fact"], "options": []}
            order.append(key)
        groups[key]["options"].append(f)
    out = []
    for k in order:
        g = groups[k]
        # a person can have several residences, children, jobs or service records: those rows are a list, not rival answers
        multi = k in MULTI_VALUED
        g["disputed"] = len(g["options"]) > 1 and not multi
        g["uncertain"] = g["disputed"] or all(o["grade"] in ("H", "F", "") for o in g["options"])
        out.append(g)
    return out


# ---------------------------------------------------------------- assembling
def _file_url(proj: model.Project, rel: str, embed: bool) -> str:
    f = (proj.root / rel).resolve()
    if embed and f.is_file() and f.stat().st_size < 8_000_000:
        mime = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        return f"data:{mime};base64," + base64.b64encode(f.read_bytes()).decode()
    return "../" + rel.lstrip("/")


def _snapshot(people: dict, sources: dict) -> dict:
    return {"people": {pid: len(p.get("facts", [])) for pid, p in people.items()},
            "sources": sorted(sources)}


def _whats_new(proj: model.Project, cur: dict) -> dict:
    f = proj.state_dir / "last_build.json"
    old = {}
    if f.exists():
        try:
            old = json.loads(f.read_text())
        except json.JSONDecodeError:
            old = {}
    prev = old.get("snapshot")
    if prev == cur and "diff" in old:
        return old["diff"]
    if prev is None:
        diff = {"first": True, "since": None, "people": [], "updated": [], "sources": []}
    else:
        diff = {"first": False, "since": old.get("time"),
                "people": [p for p in cur["people"] if p not in prev["people"]],
                "updated": [p for p, n in cur["people"].items() if p in prev["people"] and n > prev["people"][p]],
                "sources": [s for s in cur["sources"] if s not in prev["sources"]]}
    f.write_text(json.dumps({"snapshot": cur, "diff": diff, "time": datetime.now().strftime("%Y-%m-%d %H:%M")}))
    return diff


def _context(proj: model.Project) -> list[dict]:
    """Historical events for the timeline, from timeline-context.yaml (written by the historian agent)."""
    f = proj.root / "timeline-context.yaml"
    if not f.exists():
        return []
    from . import yamlite
    rows = yamlite.loads(f.read_text(encoding="utf-8")) or []
    return [{"year": int(r["year"]), "event": str(r["event"])} for r in rows
            if isinstance(r, dict) and r.get("year") and r.get("event")]


def _public_person(p: dict, hide_living: bool) -> dict:
    out = {k: v for k, v in p.items() if not k.startswith("_")}
    out["file"] = p.get("_file")
    if hide_living and p.get("living"):
        keep = {"id", "father", "mother", "spouses", "sex", "living"}
        out = {k: v for k, v in out.items() if k in keep}
        out["name"] = "Living person"
        out["_hidden"] = True
    return out


EMBED_LIMIT = 40_000_000


def _auto_embed(proj: model.Project) -> bool:
    """Embed document files in the HTML when they are small enough, so the report is one shareable file."""
    total = 0
    for s in proj.sources.values():
        for f in model.as_list(s.get("files")):
            fp = proj.root / str(f)
            if fp.is_file():
                total += fp.stat().st_size
    return total <= EMBED_LIMIT


def project_data(proj: model.Project, public: bool = False, embed: bool | None = None) -> dict:
    hide = public and proj.config.get("public_hide_living", True)
    if embed is None:
        embed = _auto_embed(proj)
    kids = model.children_index(proj.people)
    gens = model.generation_map(proj.people, proj.config.get("root"))
    people: dict[str, dict] = {}
    for pid, raw in proj.people.items():
        p = _public_person(raw, hide)
        if p.pop("_hidden", False):
            p.update({"facts": [], "sections": {}, "children": kids.get(pid, [])})
            people[pid] = p
            continue
        secs = sections(raw.get("_body", ""))
        facts_text = next((v for k, v in secs.items() if k.startswith(("facts", "evidence", "known facts"))), "")
        facts = parse_facts(facts_text, proj.sources) or facts_from_frontmatter(raw)
        p["facts"] = group_facts(facts)
        p["sections"] = {k: v for k, v in secs.items() if not k.startswith(("facts", "evidence", "known facts"))}
        p["children"] = kids.get(pid, [])
        p["generation"] = gens.get(pid)
        cited = {s for f in facts for s in f["sources"]} | {str(s) for s in model.as_list(raw.get("sources"))}
        cited |= {sid for sid, s in proj.sources.items() if pid in [str(x) for x in model.as_list(s.get("people"))]}
        p["sources"] = sorted(c for c in cited if c in proj.sources)
        p["uncertain"] = sum(1 for g in p["facts"] if g["disputed"])
        people[pid] = p

    sources = {}
    for sid, s in proj.sources.items():
        row = {k: v for k, v in s.items() if not k.startswith("_")}
        row["files"] = [{"name": Path(str(f)).name, "url": _file_url(proj, str(f), embed),
                         "kind": "image" if re.search(r"\.(jpe?g|png|gif|webp|svg)$", str(f), re.I)
                         else "pdf" if str(f).lower().endswith(".pdf") else "other"}
                        for f in model.as_list(s.get("files"))]
        row["body"] = s.get("_body", "")
        row["people"] = [str(x) for x in model.as_list(s.get("people"))]
        for pid, p in people.items():
            if sid in p.get("sources", []) and pid not in row["people"]:
                row["people"].append(pid)
        if hide:
            row["people"] = [x for x in row["people"] if not proj.people.get(x, {}).get("living")]
        sources[sid] = row

    timeline = []
    for pid, p in people.items():
        for g in p.get("facts", []):
            kind = EVENT_FACTS.get(g["fact"].strip().lower())
            if not kind:
                continue
            for i, o in enumerate(g["options"]):
                y = model.year_of(o["value"])
                if y:
                    timeline.append({"year": y, "person": pid, "kind": kind, "fact": g["fact"], "value": o["value"],
                                     "grade": o["grade"], "sources": o["sources"], "alt": i > 0})
    timeline.sort(key=lambda e: (e["year"], e["alt"]))

    completeness = []
    labels = ["You", "Parents", "Grandparents", "Great-grandparents", "2× great-grandparents",
              "3× great-grandparents", "4× great-grandparents"]
    for g in range(1, 7):
        found = [pid for pid, n in gens.items() if n == g]
        if g > 1 and not found and not any(n == g - 1 for n in gens.values()):
            break
        documented = [pid for pid in found if str(proj.people[pid].get("grade") or "") == "D"]
        completeness.append({"generation": g, "label": labels[g] if g < len(labels) else f"Generation {g}",
                             "possible": 2 ** g, "found": len(found), "documented": len(documented)})

    leads = []
    if not public:
        for l in proj.leads:
            row = {k: v for k, v in l.items() if not k.startswith("_") and k != "resume_session"}
            row["priority"] = score.priority(l, proj)
            leads.append(row)
        leads.sort(key=lambda r: (r.get("status") != "open", -r["priority"]))

    nights = {}
    if not public:
        sf = proj.root / ".kintrace" / "state.json"
        if sf.exists():
            try:
                nights = json.loads(sf.read_text()).get("night", {})
            except json.JSONDecodeError:
                pass

    grades = {g: 0 for g in GRADES}
    for p in people.values():
        for g in p.get("facts", []):
            for o in g["options"]:
                if o["grade"] in grades:
                    grades[o["grade"]] += 1
    whats_new = _whats_new(proj, _snapshot(people, sources)) if not public else {"first": True}
    return {
        "project": proj.config.get("project"),
        "root": proj.config.get("root"),
        "language": str(proj.config.get("language") or "en"),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "public": public,
        "people": people,
        "sources": sources,
        "leads": leads,
        "logs": [] if public else [{"file": g["file"], "date": str(g.get("date") or ""), "lead": g.get("lead"),
                  "person": g.get("person"), "body": g.get("_body", "")} for g in proj.logs[:400]],
        "history": proj.history,
        "needs_you": proj.needs_you if not public else "",
        "timeline": timeline,
        "context": _context(proj),
        "completeness": completeness,
        "whats_new": whats_new,
        "nights": dict(sorted(nights.items())[-14:]),
        "stats": {"people": len(people), "sources": len(sources),
                  "documents": sum(len(s["files"]) for s in sources.values()),
                  "generations": max(gens.values(), default=0) + 1,
                  "uncertain": sum(p.get("uncertain", 0) for p in people.values()),
                  "open_leads": 0 if public else sum(1 for l in proj.leads if l.get("status") == "open"),
                  "done_leads": 0 if public else sum(1 for l in proj.leads if l.get("status") == "done"),
                  "facts": grades},
    }


I18N_DIR = TEMPLATE.parent / "i18n"


def translations() -> dict:
    """All dashboard dictionaries (templates/i18n/<lang>.json), keyed by language code. English is built in."""
    out = {}
    for f in sorted(I18N_DIR.glob("*.json")):
        out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    return out


def build(proj: model.Project, out: Path | None = None, public: bool = False, embed: bool | None = None) -> Path:
    data = project_data(proj, public=public, embed=embed)
    html = TEMPLATE.read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = html.replace("/*__KINTRACE_DATA__*/null", blob)
    i18n = json.dumps(translations(), ensure_ascii=False).replace("</", "<\\/")
    html = html.replace("/*__KINTRACE_I18N__*/{}", i18n)
    html = html.replace("__TITLE__", str(data["project"] or "Family history").replace("<", "&lt;"))
    out = out or (proj.root / "site" / ("public.html" if public else "index.html"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
