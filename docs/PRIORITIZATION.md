# How kintrace decides what to research first

Each lead is **one person and one question** ("find Ivan's parents"). The planner agent gives each lead three numbers:

| | Range | Meaning |
|---|---|---|
| `p_success` | 0–1 | the chance a researcher *documents* the answer in one session |
| `value` | 1–5 | 5 = a new generation, 4 = links a branch, 3 = a key event, 2 = a supporting detail, 1 = story colour |
| `cost` | 1–5 | 1 = one indexed search … 5 = a broad sweep of unindexed scans |

```
priority = p_success × value ÷ cost × 0.7^attempts × (1 + 0.15 × leads waiting on this one)
```

- **Failed attempts decay** a lead's priority by 30% each, so a stubborn lead doesn't eat every night, but it isn't forgotten either.
- **Dependencies** (`after: [L004]`) hold a lead back until its prerequisite is done. For example: find the marriage first, then the bride's parents.
- **Unblocking bonus.** Leads that others wait on rank a little higher.
- **Heuristic defaults.** Leads without estimates get a guess from the person's data (era, known place, known parents),
  so `kintrace gaps --add` gives a usable queue even before the planner runs.

### Why expected value per effort
In genealogy the cheap wins (one database search) often unlock the expensive ones. A soldier's record can give a
birthplace, which gives a parish, which gives the baptism. Ranking by value per effort finds the documents that make
later searches cheap. The planner re-estimates after each night, using what the researchers reported.
