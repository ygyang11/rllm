# Analyze a task

You are in the container of a coding task: `/repo` is the repository before the fix, with its
environment installed. Work out what kinds of change solving the task needs and how long it
would take an experienced engineer, and answer the extra requirements, if any.

## Materials, in `/materials`

- `task/`: the whole task. `instruction.md` is what the solver reads, `solution/gold.patch` the
  reference fix, `tests/test.patch` and `tests/config.json` the tests that grade it.
- `taxonomy.json`: the types of change, each with the question that decides it, and the
  difficulty buckets.
- `extras.json`, if present: extra requirements, `[{"name": ..., "text": ...}]`.
- `previous/analysis.json`, if present: an earlier analysis of this task. Keep its types and
  difficulty and answer only the extra requirements.
- `check.py`: `python3 /materials/check.py <analysis.json> /materials` checks the form of yours.

## How to judge

- **Types.** Read the fix and the code around it in `/repo`, then go through the questions in
  `taxonomy.json`. List every type whose question a solver must answer yes to, with one sentence
  on which part of this task makes it so. Judge the change the task needs, not how the fix
  happens to be written.
- **Difficulty.** How long an experienced engineer who knows the language but not this
  repository would take to understand the issue and write a correct fix: `<15m`, `15m-1h`,
  `1h-4h` or `>4h`, with one sentence of why.
- **Extra requirements.** For each, `yes` or `no` on whether this task meets it, with one
  sentence of evidence.

## What to deliver: `/output/analysis.json`

```json
{"types": [{"type": "algorithm", "reason": "..."}],
 "difficulty": {"bucket": "1h-4h", "reason": "..."},
 "extras": [{"name": "...", "answer": "yes", "reason": "..."}]}
```

`extras` is empty when there is no `extras.json`. Run `check.py` before you finish.
