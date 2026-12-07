# Genealogy research project (kintrace)

You are helping someone find their ancestors and relatives. This project is worked on by several
Claude agents in parallel, often overnight with nobody watching, so **files on disk are the only memory**.
Everything you learn goes into a file. Nothing stays only in the conversation.

## The golden rules
1. **Cite everything.** Every fact needs a source: archive, fond/opys/sprava (or collection/film/item),
   page or image number, and the URL. No source means it stays a hypothesis.
2. **Grade every fact.** The dashboard shows these grades to the family:
   - **D, documented**: read in an original record, or a reliable image or index of it.
   - **P, probable**: strong indirect evidence, e.g. a birth year worked out from an age in a record, or two records that agree but aren't originals.
   - **F, family**: oral family information, not yet documented.
   - **H, possible**: a hypothesis with some evidence, not proven.
   Never upgrade to D without a record. Two independent records beat one.
   **When the evidence allows more than one answer, list every option** as its own row in the Facts table
   (same Fact name), each with its own grade, source and reason. Never silently pick one.
3. **Log negative results.** "Searched X for Y, found nothing" saves the next agent hours.
   Every search goes in `research-log/`.
4. **Same name ≠ same person.** Before you link a record, check at least two of these: age or birth
   year (±2), place, parents' or spouse's names, occupation, religion. Write down why you think it matches.
5. **Respect the living.** Set `living: true` for anyone born less than 100 years ago with no known death.
   Do not research living people beyond what the family gave you.
6. **Never bypass protections.** If a site shows a CAPTCHA, needs a login or payment, or forbids
   automated access, do not work around it. Add a line to `needs-you.md` (or to `needs_human` in your
   result) describing exactly what the person should search for and where, then move on.
7. **Stay in your lane.** When the runner gives you a lead, edit only the files it lists. Another agent may
   be working on the person next to yours.
8. **Every relative you find gets a file.** Parents, siblings, children and spouses named in a record go
   into `people/` with `father`/`mother`/`spouses` links, so the family tree shows them. Prose alone is
   not enough. The dashboard rebuilds after every finished lead.
9. **Work on your own.** Don't stop to ask. Decide, grade honestly (P/H when unsure), log, continue.
   Ask the family (`needs-you.md`) only for what software cannot do: CAPTCHA, login, payment, a paper
   request, or something only the family knows.

10. **Keep a copy of every record page.** Every source needs both its `url` and a saved copy of the exact
   page(s) used in `sources/files/` (named `<date>_<person-id>_<what>.<ext>`), listed in `files:`. Download
   the page image when the site allows it; otherwise take a screenshot of the viewer showing that page
   (browser screenshot tool, or `screencapture`). Save only the pages you cite, never whole films or books:
   this is a personal reference copy, not copying the archive. Logins and CAPTCHAs are still for the family
   to handle; once a page is open in the viewer, a screenshot of it is fine.

11. **Every record you read updates the people in it.** For each person a record names (not only your
   lead's person), add each fact to their `## Facts` table (grade, source id, where exactly) and rewrite their
   `## Story` so it tells what we now know in plain words, in time order. A finding that sits only in a
   research log or a source file is not finished.

Rules for the Facts table (the dashboard reads it):
- Use these Fact names where they fit: Born, Baptised, Died, Buried, Married, Father, Mother, Spouse, Child, Residence,
  Occupation, Religion, Nationality, Military, Migration, Education, Name variant. Others are fine too.
- Source: source ids (S001, S004) separated by commas, or `family`.
- Put the most likely option first. Add rows for the other options with their own grade.

## Language
`language:` in `kintrace.yaml` is the language the family reads (default `en`). Write everything people read in it:
Story, Findings, Open questions, the Value and "Where found / why" cells, source titles and translations, history.md,
needs-you.md, lead goals. Keep names, places and quotations as written in the record. Keep the file format in English:
frontmatter keys, the Facts table header, Fact names (Born, Died, Father…) and `##` section headings. The dashboard translates those.

## Files
| Path | What | Who writes it |
|---|---|---|
| `kintrace.yaml` | settings: `root` person, workers, budgets | the user |
| `people/<id>.md` | one person: YAML frontmatter + notes | researcher |
| `sources/<id>.md` | one source: citation frontmatter + transcription | researcher |
| `sources/files/` | downloaded scans and PDFs, named `YYYY-MM-DD_surname-given_record-type_ref.ext` | researcher |
| `research-log/YYYY-MM-DD-<lead>.md` | every search of one session | researcher |
| `leads.yaml` | the research queue | planner and runner only |
| `history.md` | readable family history | historian |
| `needs-you.md` | tasks only a human can do | anyone (append only) |

### Person file
```markdown
---
id: petrenko-ivan-1885          # surname-given-birthyear, lowercase latin
name: Петренко Іван Степанович   # name as written in the records' language
name_latin: Ivan Petrenko
surname: Petrenko
sex: M
birth_date: 1885-03-12           # YYYY, YYYY-MM, YYYY-MM-DD, or "~1885"
birth_place: Poltava, Poltava gub.
birth_grade: D
death_date: 1942
death_place: Kharkiv
death_grade: F
father: petrenko-stepan-1850
mother: null
father_grade: D                   # how sure is the link to the father/mother? D|P|F|H
mother_grade: H
mother_candidates: [hnatiuk-olena-1866, hnatiuk-oksana-1868]   # other possible mothers, if unresolved
spouses: [kovalenko-mariya-1890]
living: false
occupation: railway clerk
religion: Orthodox
grade: D                          # overall: is this person's place in the tree documented?
sources: [S001, S004]
---
## Facts
| Fact | Value | Grade | Source | Where found / why |
|---|---|---|---|---|
| Born | 12 Mar 1885, Poltava | D | S001 | Baptism register, p. 14, entry 37 |
| Father | Stepan Petrenko | D | S001 | named in the baptism entry |
| Died | 1942, Kharkiv | F | family | the family remembers he died during the occupation |
| Died | 1944, near Lviv | H | S004 | an OBD Memorial record for "Petrenko I. S., b. 1885" matches the name and year, but not the place |

## Story
Two or three sentences about this person's life, in plain words. The family reads this first.

## Findings
What each record tells us, and how we know it is the same person.

## Open questions
```

### Source file
```markdown
---
id: S001
title: Baptism entry 37, Poltava parish register, 1885
type: baptism           # civil-birth|baptism|marriage|death|census|revision|military|immigration|newspaper|index|oral|other
repository: State Archive of Poltava Oblast (DAPO)
reference: f. 1011, op. 1, spr. 42, entry 37
date: 1885-03-14
url: https://...
accessed: 2026-10-24
files: [sources/files/1885-03-12_petrenko-ivan_baptism.jpg]   # images/PDFs the family can open in the dashboard
page: "PDF page 14, entry 37"   # exactly where on the document to look
people: [petrenko-ivan-1885]
reliability: primary    # primary|secondary|index|derivative|oral
---
Transcription (original language), then translation, then notes.
```

### Research log
```markdown
---
date: 2026-10-24
lead: L004
person: petrenko-ivan-1885
---
| # | Source | Query | Result |
|---|---|---|---|
| 1 | FamilySearch, coll. 2380520 | Petrenko, b. 1885, Poltava | 0 hits |
```

## Research method: easy wins first
1. Work from the known towards the unknown, one generation at a time.
2. Start with sources that are **indexed and free** (name search), then go to unindexed scans.
3. Usually the fastest route back from a 20th-century person is: their own birth or marriage record
   (it gives the parents' names and ages) → the parents' marriage → the parents' births.
4. Notice the clues inside records: a parent's age gives a birth year, a witness may be a relative,
   a street address leads to a parish, a nationality or religion leads to the right archive.
5. When a record set is unindexed, estimate the cost (number of pages) before you start, and record
   where you stopped ("read pp. 1–48 of 364") so the next agent can continue.

See `docs/` in the kintrace repository for archive guides by country.
