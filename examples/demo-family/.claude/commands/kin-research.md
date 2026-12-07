---
description: Research the top leads now, in parallel, inside this session
argument-hint: "[number of leads, default 3]"
---
Run a research round inside this session, without the overnight runner:

1. Run `kintrace next -n 10` and pick the top ${ARGUMENTS:-3} leads that don't share a person or that person's parents.
2. Set those leads to `status: in_progress` in `leads.yaml`.
3. Dispatch one **researcher** subagent per lead **in parallel**, in a single message with several Agent calls.
   Give each one the lead id, goal, person file, planner notes and record sets, and remind it which files it may edit.
4. When they all report back, merge their `.kintrace/results/<lead>.json` into `leads.yaml`
   (status, p_success, last_result, new leads with fresh ids), and append any `needs_human` items to `needs-you.md`.
5. Run `kintrace build` and summarise what was found, with sources, and what to do next.
