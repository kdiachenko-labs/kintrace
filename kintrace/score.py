"""Lead prioritization: "best results for the least effort first".

Every lead carries three estimates, normally set by the planner agent
(see docs/PRIORITIZATION.md for the rubric):

  p_success  0..1  chance this lead yields a documented fact
  value      1..5  how much a success adds (a new generation = 5, a date fix = 1)
  cost       1..5  expected effort (1 = one indexed search, 5 = page through
                   hundreds of unindexed scans)

  priority = p_success * value / cost * 0.7 ** attempts * unblock_bonus

Missing estimates get a heuristic guess from what we know about the person,
so `kintrace gaps` can seed a queue before the planner has run at all.
"""
from __future__ import annotations

from .model import Project, as_list, generation_map, year_of

ACTIVE = {"open", "in_progress"}


def heuristic_estimate(lead: dict, proj: Project) -> dict:
    person = proj.people.get(str(lead.get("person")), {})
    gens = generation_map(proj.people, proj.config.get("root"))
    by = year_of(person.get("birth_date"))
    known = sum(bool(person.get(k)) for k in ("birth_date", "birth_place", "father", "mother"))

    # Records after ~1900 are far more often indexed and online.
    if by is None:
        p = 0.25
    elif by >= 1920:
        p = 0.6
    elif by >= 1880:
        p = 0.5
    elif by >= 1800:
        p = 0.35
    else:
        p = 0.2
    p += 0.07 * known  # a name + date + place narrows the search a lot
    if not person.get("birth_place"):
        p -= 0.15  # no place means we don't know which archive to search
    if lead.get("record_sets"):
        p += 0.1  # a concrete, known record set exists
    p = max(0.05, min(0.9, p))

    kind = str(lead.get("kind", ""))
    value = {"parents": 5, "birth": 3, "marriage": 3, "death": 2, "military": 2,
             "migration": 3, "verify": 2, "story": 1}.get(kind, 3)
    if gens.get(str(lead.get("person")), 0) >= 3 and kind == "parents":
        value = 5
    cost = 2 if by and by >= 1900 else 3
    if not person.get("birth_place"):
        cost += 1
    return {"p_success": round(p, 2), "value": value, "cost": min(5, cost)}


def priority(lead: dict, proj: Project) -> float:
    est = heuristic_estimate(lead, proj)
    p = float(lead.get("p_success") if lead.get("p_success") is not None else est["p_success"])
    v = float(lead.get("value") or est["value"])
    c = max(0.5, float(lead.get("cost") or est["cost"]))
    attempts = int(lead.get("attempts") or 0)
    score = p * v / c * (0.7 ** attempts)
    # A lead that other leads wait on is worth a bit more.
    lid = lead.get("id")
    waiting = sum(1 for l in proj.leads if lid and lid in as_list(l.get("after")))
    score *= 1 + 0.15 * waiting
    return round(score, 3)


def ready(lead: dict, proj: Project) -> bool:
    if lead.get("status", "open") != "open":
        return False
    done = {l.get("id") for l in proj.leads if l.get("status") == "done"}
    return all(dep in done for dep in as_list(lead.get("after")))


def ranked(proj: Project, include_waiting: bool = False) -> list[dict]:
    rows = [l for l in proj.leads if (ready(l, proj) or (include_waiting and l.get("status") == "open"))]
    for l in rows:
        l["_priority"] = priority(l, proj)
    return sorted(rows, key=lambda l: l["_priority"], reverse=True)


def gaps(proj: Project) -> list[dict]:
    """Suggest leads for obvious holes in the tree (direct ancestors first)."""
    gens = generation_map(proj.people, proj.config.get("root"))
    existing = {(str(l.get("person")), str(l.get("kind"))) for l in proj.leads}
    out = []
    for pid, gen in sorted(gens.items(), key=lambda kv: kv[1]):
        p = proj.people[pid]
        if p.get("living"):
            continue
        name = p.get("name", pid)
        if (not p.get("father") or not p.get("mother")) and (pid, "parents") not in existing:
            out.append({"person": pid, "kind": "parents", "goal": f"Identify the parents of {name}"})
        if p.get("birth_grade") != "D" and (pid, "birth") not in existing:
            out.append({"person": pid, "kind": "birth", "goal": f"Find a birth/baptism record for {name}"})
        if not p.get("death_date") and (pid, "death") not in existing and (year_of(p.get("birth_date")) or 2000) < 1940:
            out.append({"person": pid, "kind": "death", "goal": f"Find when and where {name} died"})
    return out


def next_id(proj: Project) -> str:
    nums = [int(str(l.get("id", "L0"))[1:]) for l in proj.leads if str(l.get("id", "")).startswith("L") and str(l.get("id"))[1:].isdigit()]
    return f"L{(max(nums) + 1) if nums else 1:03d}"
