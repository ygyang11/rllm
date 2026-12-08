# SWE Data Pipeline

Turn merged GitHub pull requests into verifiable software engineering tasks for RL.

Agents do the work that needs judgment, from building each project's environment to reviewing
the tasks, and every result they hand in is checked by a script before it is used. Tasks use
the [Harbor](https://harborframework.com/docs/tasks) format, and the agent steps run on
[Arktor-Bench](https://github.com/ygyang11/Arktor-Bench-SelfEvolution).

## Pipeline

1. **Collect** merged pull requests that resolve an issue, from permissively licensed
   repositories.
2. **Build** each task's environment with an agent, then verify and build it on a fresh image.
3. **Judge** how clearly each issue specifies the expected behavior.
4. **Review** the tests for fairness and the environment for shortcuts.
5. **Analyze** the kinds of change each task needs and its difficulty, keeping long-horizon tasks.

## Quick start

On top of rLLM's environment, you need Docker, a GitHub token, and Arktor-Bench 0.2.1 or newer
configured with an `arktor` harness and a `run.judge` model. From `examples/swe_verl/`:

```bash
export GITHUB_TOKEN=$(gh auth token)
python -m swe_data_pipeline run ~/swe-data                       # a new round through every stage
python -m swe_data_pipeline stats ~/swe-data                     # what each stage kept and dropped
python -m swe_data_pipeline export ~/swe-data --out ~/swe-tasks  # the finished tasks as one dataset
```

- Running `run` again starts a new round in the same directory, skipping pull requests already
  collected.
- Each stage also runs on its own: `collect`, `build`, `judge`, `review`, `analysis`.
- `--tasks candidates` limits a command to the tasks given.
- `--run <round>` resumes a command that stopped partway.
- To change what is collected and kept, copy [params.example.yaml](params.example.yaml) into the
  data directory as `params.yaml`.

## Output

Each round adds a directory to every stage. A stage reads the tasks the stage before it passed
and keeps those it passes in `tasks/`:

```text
~/swe-data/
  params.yaml                   parameters for new rounds
  runs.jsonl                    each command, with the parameters it ran with and stage times
  collect/<round>/
    results.jsonl               one record per repository, with the outcome of each PR
    tasks/                      drafts: the issue, both patches, a Dockerfile without install
  build/<round>/
    results.jsonl               outcome of each attempt, FAIL_TO_PASS/PASS_TO_PASS counts, cost
    meta/<task>.<n>/            the meta-task of attempt n, for the agent
    gate/<task>.<n>/            the task assembled from attempt n
    work/                       Bench runs of the agent, and of the oracle and nop gate
    tasks/                      tasks with a working environment
  judge/<round>/
    results.jsonl               score and reason
    tasks/                      tasks whose issue is clear enough, with a note where needed
  review/<round>/
    results.jsonl               the check a task failed, and why
    meta/  work/                review meta-tasks and their Bench runs
    tasks/
  analysis/<round>/
    results.jsonl               types of change, difficulty, answers to extra requirements
    meta/  work/
    tasks/                      long-horizon tasks, labeled in task.toml
```

`export` copies the tasks of each round's last stage into one directory.
