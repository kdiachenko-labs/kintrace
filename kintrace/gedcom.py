"""Export to GEDCOM 5.5.1, so the tree opens in Gramps, webtrees, Topola, MyHeritage, Ancestry, etc."""
from __future__ import annotations

import re
from pathlib import Path

from . import model

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def gdate(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    prefix = ""
    if s.startswith(("~", "abt", "c.", "about")):
        prefix = "ABT "
        s = re.sub(r"^(~|abt\.?|c\.|about)\s*", "", s)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{prefix}{int(m.group(3))} {MONTHS[int(m.group(2)) - 1]} {m.group(1)}"
    m = re.fullmatch(r"(\d{4})-(\d{2})", s)
    if m:
        return f"{prefix}{MONTHS[int(m.group(2)) - 1]} {m.group(1)}"
    m = re.search(r"\d{4}", s)
    return f"{prefix}{m.group(0)}" if m else None


def export(proj: model.Project, out: Path, public: bool = True) -> Path:
    hide = public and proj.config.get("public_hide_living", True)
    ids = {pid: f"@I{i + 1}@" for i, pid in enumerate(proj.people)}
    sids = {sid: f"@S{i + 1}@" for i, sid in enumerate(proj.sources)}
    fams: dict[tuple, dict] = {}
    for pid, p in proj.people.items():
        f, m = p.get("father"), p.get("mother")
        if f or m:
            key = (str(f) if f else None, str(m) if m else None)
            fams.setdefault(key, {"children": []})["children"].append(pid)
        for sp in model.as_list(p.get("spouses")):
            sp = str(sp)
            sx = str(p.get("sex", "")).upper()
            sp_sx = str(proj.people.get(sp, {}).get("sex", "")).upper()
            if sx == "M" or sp_sx == "F":
                key = (pid, sp)
            elif sx == "F" or sp_sx == "M":
                key = (sp, pid)
            else:
                key = tuple(sorted((pid, sp)))
            fams.setdefault(key, {"children": []})
    fids = {k: f"@F{i + 1}@" for i, k in enumerate(fams)}

    L = ["0 HEAD", "1 SOUR KINTRACE", "2 NAME kintrace", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED",
         "1 CHAR UTF-8"]
    for pid, p in proj.people.items():
        L.append(f"0 {ids[pid]} INDI")
        living = bool(p.get("living")) and hide
        name = "Living /Person/" if living else _gname(p)
        L.append(f"1 NAME {name}")
        if p.get("sex"):
            L.append(f"1 SEX {str(p['sex'])[0].upper()}")
        if not living:
            for tag, pre in (("BIRT", "birth"), ("DEAT", "death")):
                d, pl = gdate(p.get(f"{pre}_date")), p.get(f"{pre}_place")
                if d or pl:
                    L.append(f"1 {tag}")
                    if d:
                        L.append(f"2 DATE {d}")
                    if pl:
                        L.append(f"2 PLAC {pl}")
            for s in model.as_list(p.get("sources")):
                if str(s) in sids:
                    L.append(f"1 SOUR {sids[str(s)]}")
            if p.get("grade") or p.get("birth_grade"):
                L.append(f"1 NOTE kintrace evidence grade: {p.get('grade') or p.get('birth_grade')}")
        for k, fam in fams.items():
            if pid in fam["children"]:
                L.append(f"1 FAMC {fids[k]}")
            if pid in k:
                L.append(f"1 FAMS {fids[k]}")
    for k, fam in fams.items():
        L.append(f"0 {fids[k]} FAM")
        if k[0] in ids:
            L.append(f"1 HUSB {ids[k[0]]}")
        if k[1] in ids:
            L.append(f"1 WIFE {ids[k[1]]}")
        for c in fam["children"]:
            L.append(f"1 CHIL {ids[c]}")
    for sid, s in proj.sources.items():
        L.append(f"0 {sids[sid]} SOUR")
        L.append(f"1 TITL {s.get('title', sid)}")
        if s.get("repository"):
            L.append(f"1 PUBL {s['repository']}")
        if s.get("reference") or s.get("url"):
            L.append(f"1 NOTE {s.get('reference') or ''} {s.get('url') or ''}".rstrip())
    L.append("0 TRLR")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return out


def _gname(p: dict) -> str:
    name = str(p.get("name_latin") or p.get("name") or p.get("id"))
    surname = p.get("surname")
    if surname:
        given = name.replace(str(surname), "").strip()
        return f"{given} /{surname}/"
    parts = name.split()
    # Eastern-European style "Surname Given Patronymic" is common; let the user set `surname:` explicitly.
    return f"{' '.join(parts[:-1])} /{parts[-1]}/" if len(parts) > 1 else f"/{name}/"
