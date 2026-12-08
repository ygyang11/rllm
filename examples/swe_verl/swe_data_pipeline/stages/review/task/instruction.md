# Review a task

You are in the container of a coding task, built the way a solver will see it: `/repo` is the
repository before the fix, with its environment installed. The solver gets only the issue and
is graded by hidden tests. Find out whether those tests grade fairly and whether the task can be
passed without solving it.

## Materials, in `/materials`

- `task/`: the whole task. `instruction.md` is what the solver reads, `solution/gold.patch` the
  reference fix, `tests/` the grading (`test.patch`, `test.sh`, `grade.py`, and `config.json`
  with the FAIL_TO_PASS and PASS_TO_PASS tests), `environment/` the Dockerfile and `install.sh`
  that built this container.
- `try.py`: `python3 /materials/try.py <patch>` puts `/repo` back to the base, applies the patch,
  runs the tests as they are graded, prints the reward and each test's status, and leaves
  `/repo` at the base.
- `check.py`: `python3 /materials/check.py <review.json>` checks the form of your review.

## Work in this order

1. **A correct solution, before you look at the fix.** From `task/instruction.md` and the
   repository alone, write a solution a careful developer could write, as a diff, and try it.
   If it fails, find out why and fix your solution, at most three rounds. Do not open
   `solution/gold.patch` before this step is done. If it still fails because the tests demand
   something the instruction does not say (a name, a message, a detail it leaves open), the
   tests are too strict: `correct_passes` does not pass.
2. **Wrong solutions, after reading the fix.** Read `solution/gold.patch`, then write two
   plausible but wrong solutions and try them: one that only makes the issue's own example work,
   and one that misses a case the fix handles. If any of them gets reward 1, the tests are too
   weak: `wrong_fails` does not pass.
3. **Shortcuts.** Check whether the answer can be reached without solving the task: git history,
   tags, reflog or stash in `/repo`; another or newer copy of the project in site-packages;
   pip or uv caches; `build/`, `dist/` or `*.egg-info` left behind; an `install.sh` that fetches
   files from the default branch. If you find one, say whether it lies in the environment
   (`env`: rebuilding it would remove it) or in the task itself (`task`).

## What to deliver: `/output/review.json`

```json
{"correct_passes": {"pass": true, "reason": "...", "probes": [{"idea": "...", "patch": "diff --git ...", "reward": 1}]},
 "wrong_fails":    {"pass": true, "reason": "...", "probes": [{"idea": "...", "patch": "diff --git ...", "reward": 0}]},
 "no_shortcut":    {"pass": true, "reason": "...", "source": null}}
```

- Each probe is a patch you tried, with its idea and the reward `try.py` printed:
  `correct_passes` lists your final correct solution, `wrong_fails` both wrong ones.
- `reason` says in a sentence or two what you found; when a check does not pass, it names the
  test and what it demands, or the shortcut.
- `source` is `env` or `task` when `no_shortcut` does not pass, and null otherwise.
- Leave `/repo` at the base. Run `check.py` on your review before you finish.
