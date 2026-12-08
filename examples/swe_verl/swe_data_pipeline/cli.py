"""The command line: the production commands, which run stages on a round, then stats and
export."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

app = typer.Typer(no_args_is_help=True,
                  help="Make coding tasks from GitHub pull requests: collect, build, judge, "
                       "review, analysis.")


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _execute(data: Path, command: str, run: str | None, tasks: str) -> None:
    """Run a production command, or exit on an error it expects."""
    from swe_data_pipeline.run.runner import execute
    try:
        execute(data, command, run=run, tasks=_split(tasks))
    except (ValueError, RuntimeError) as e:          # GitHub, Bench and model errors included
        typer.echo(f"{command}: {e}", err=True)
        raise typer.Exit(1) from e
    except KeyboardInterrupt:
        typer.echo(f"{command}: interrupted; run the same command with --run <round> to resume",
                   err=True)
        raise typer.Exit(130) from None


@app.command()
def run(data: Path, run: str | None = None, tasks: str = "") -> None:
    """Run every stage that is on, in order; by default on a new round."""
    _execute(data, "run", run, tasks)


@app.command()
def collect(data: Path, run: str | None = None, tasks: str = "") -> None:
    """Collect candidate PRs into drafts; by default on a new round."""
    _execute(data, "collect", run, tasks)


@app.command()
def build(data: Path, run: str | None = None, tasks: str = "") -> None:
    """Build the drafts' environments."""
    _execute(data, "build", run, tasks)


@app.command()
def judge(data: Path, run: str | None = None, tasks: str = "") -> None:
    """Score how clearly each issue specifies what its tests check."""
    _execute(data, "judge", run, tasks)


@app.command()
def review(data: Path, run: str | None = None, tasks: str = "") -> None:
    """Review each task for unfair tests and shortcuts, then rebuild those it sends back."""
    _execute(data, "review", run, tasks)


@app.command()
def analysis(data: Path, run: str | None = None, tasks: str = "") -> None:
    """Label each task and keep the long-horizon ones."""
    _execute(data, "analysis", run, tasks)


@app.command()
def stats(data: Path, stage: str = "", run: str = "") -> None:
    """Print what each stage did over the chosen rounds, and the funnel."""
    from swe_data_pipeline.report.stats import stats as summarize
    typer.echo(summarize(data, stages=_split(stage), runs=_split(run)))


@app.command()
def export(data: Path, out: Annotated[Path, typer.Option()], run: str = "",
           extra: str | None = None) -> None:
    """Copy the tasks each round's last stage passed into one dataset directory."""
    from swe_data_pipeline.report.export import export as copy
    try:
        count = copy(data, out, runs=_split(run), extra=extra)
    except ValueError as e:
        typer.echo(f"export: {e}", err=True)
        raise typer.Exit(1) from e
    typer.echo(f"export: {count} tasks -> {out}")
