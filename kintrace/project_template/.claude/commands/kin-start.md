---
description: Interview me about what my family already knows and set up the tree
---
Help me start my family tree. Interview me in a friendly way, a few questions at a time, **in the language I write to you in**.

0. Which language should the family report be in? (Set `language:` in `kintrace.yaml`: en, uk, ru, pl, de… Use the language I'm writing in unless I say otherwise.)

1. Who am I? (This becomes the `root` person. Mark me `living: true`.)
2. My parents, grandparents and great-grandparents: names (in the original language too), approximate
   birth and death years, places, religion, nationality, occupations, migrations, wars, family stories.
3. Which documents, photos or papers does the family have at home? Ask me to put scans into `sources/files/`.
4. Which branch matters most to me, and are there family legends I want checked?

Then:
- Create `people/<id>.md` for everyone, grading what I told you as **F** (family information).
- Create `sources/<id>.md` for any home documents I describe or upload, and transcribe them.
- Set `root:` in `kintrace.yaml`.
- Run `kintrace gaps --add`, then act as the planner agent: estimate each lead (p_success, value, cost) and add `record_sets`.
- Run `kintrace build`, show me the top 5 leads, and explain how to start the overnight run (`kintrace night --until 07:00`).
