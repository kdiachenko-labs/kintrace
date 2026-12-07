# Similar projects, and what kintrace takes from them

Surveyed December 2026. Projects change quickly, so check each repository for its current state.

| Project | What it is | Strengths | Gaps kintrace fills |
|---|---|---|---|
| [autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy) (MIT) | Prompt library, Obsidian vault templates and archive guides for Claude Code | Excellent methodology: confidence tiers, a two-source rule, logging negative results, 24 archive guides | No runner, no parallel agents, no auto-resume, no prioritization, no tree view |
| [ArchiveKin](https://codeberg.org/manojpardeshi/archivekin) (Apache-2.0) | "Evidence-first" research OS with a nine-role agent team | Strict provenance: a claim → citation → file checksum chain, human authorization before "verified" | No overnight runner, no lead ranking, no family-tree view |
| [Kinbook](https://github.com/flexpa/kinbook) (MIT, preview) | Agent-first SQLite tree with MCP, CLI, GEDCOM 7 and FHIR export | A real data model, an interactive tree viewer | No evidence grading in the model, no autonomous research loop |
| [claude-auto-resume](https://github.com/terryso/claude-auto-resume) (MIT) | Shell script that waits out a usage limit and continues | Simple reset detection | One session only, uses `--dangerously-skip-permissions`, nothing genealogy-specific |
| [gedcom-mcp-server](https://github.com/brianjbeach/gedcom-mcp-server), GedcomMCP | MCP servers that query a GEDCOM file | Let an agent read an existing tree | Read-only, no research |
| [Gramps Web](https://github.com/gramps-project/gramps-web), [Topola](https://github.com/PeWu/topola-viewer), webtrees | Mature open-source genealogy apps and viewers | Rich charts, collaboration | No AI research. kintrace exports GEDCOM so you can continue there |

## Features kintrace adopted

- **From autoresearch-genealogy:** the D/P/F/H evidence grades (similar tiers), "log negative results", the two-identifier match rule, skipping living people, archive guides as a contribution path.
- **From ArchiveKin:** separate agent roles, with a verifier that may only downgrade or flag and never invent; human sign-off for merges; precise locators (fond/opys/sprava, page or image).
- **From Kinbook:** a single-file offline tree viewer, GEDCOM export, and the warning that the research brief must ask for a URL for every fact.
- **From claude-auto-resume:** parsing the reset time from the limit message. kintrace adds several parallel sessions, `--resume <session_id>` per lead, budgets, and a safer permission model.

## New in kintrace

1. **An expected-value queue.** `p_success × value ÷ cost × 0.7^attempts`, with dependencies between leads, set by a planner agent working from a calibrated rubric.
2. **Collision-free parallelism.** Each worker owns one person and their parents' files for the session.
3. **A resumable night.** State in `.kintrace/state.json`, interrupted leads resumed by Claude session id, a rolling 5-hour token budget so overnight work doesn't use up your day.
4. **`needs-you.md`.** A tidy human-in-the-loop queue for CAPTCHA and login sites, instead of an agent trying to get around them.
5. **The gaps view.** Unknown ancestors are drawn as dashed boxes with their open-lead count, so you can see where research is needed.
