# Build the environment of a task

You are in the container of a coding task. `/repo` is the repository at the commit just before a
pull request was merged. Make the repository installable and its tests runnable, so that the
task's tests fail on this commit and pass once the pull request's fix is applied.

## Materials, in `/materials`

- `task/`: the task. `instruction.md` is the issue, `solution/gold.patch` the fix,
  `tests/test.patch` the tests the pull request added or changed, `tests/test_files.txt` the test
  files to run, and `environment/Dockerfile` how the image you are in was built.
- `validate.py`: runs the tests the way they will be graded (see below).
- `reference/`, if present: a task of the same repository and version that was built before:
  its `install.sh`, `test_cmd.txt`, `notes.md`, and `dependencies.diff`, how the dependency files
  changed since. Start from it.
- `previous/`, if present: the last attempt at this task, with why it was not accepted
  (`check.json` and logs), and for a rebuild, `findings.md`, the problem a review found. Fix that
  first.

## What to deliver, in `/output`

- `install.sh`: installs everything the tests need, including dependencies the fix adds (see
  the dependency files in `solution/gold.patch`). It runs as root in `/repo`, once, in a fresh
  image built from the same Dockerfile, with network access, and nothing else you did in this
  container survives, so it must do all of it, non-interactively.
- `build.json`:
  ```json
  {"status": "ok", "reason": "...", "test_cmd": "...", "notes": "..."}
  ```
  - `status`: `ok` when the environment works and some test fails without the fix and passes
    with it; `no_f2p` when the environment works but no such test exists; `unbuildable` when
    the tests cannot run here at all.
  - `reason`: one or two sentences on why.
  - `test_cmd`: runs the test files appended to it and writes JUnit XML to `$JUNIT_XML`, for
    example `python -m pytest -p no:cacheprovider -o junit_family=xunit1 --junitxml=$JUNIT_XML`.
  - `notes`: at most ten lines of facts the next build of this repository can use, such as the
    Python version, system packages, and pinned dependencies.

## How to check your work

Run `install.sh` here as you write it, then
`python3 /materials/validate.py "<test_cmd>"`. It runs the tests once on the base and three times
with the fix, and prints FAIL_TO_PASS (fail before, pass after), PASS_TO_PASS, and the flaky tests
it dropped. It leaves `/repo` at the base. After you finish, the same check runs again on its
own copy of the task, so deliver only what it confirms.

## Rules

- If the project is a package, install it from `/repo` in editable mode (`pip install -e .` or
  `uv pip install -e .`); the check confirms this. Never install it from PyPI or another
  source, and never fetch files from the repository's default branch: the newer code may
  contain the fix. A dependency that requires the project itself must not pull in a released
  copy of it.
- Use the Python 3.12 in the image, or the version the project needs through
  `uv python install` and a virtual environment that `test_cmd` uses.
- Do not change the tests, the fix, or the repository's code, and do not replace the tools the
  grading runs, such as git; change only the environment.
- Before you declare `no_f2p`, pin the dependencies to versions released before this commit:
  a bug fixed upstream may not reproduce with newer ones.
- Declare `unbuildable` only when the tests need a GPU, an external service that cannot run in
  this container, or credentials. Quote the error in `reason`.
