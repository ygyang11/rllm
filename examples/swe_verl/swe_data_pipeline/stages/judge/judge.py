"""judge: an LLM scores how clearly each issue specifies what its tests check. A 0 keeps the
task as it is, a 1 keeps it with a note appended to the instruction, a 2 or 3 drops it."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, model_validator

from swe_data_pipeline.clients import bench
from swe_data_pipeline.clients.llm import LLM, FatalLLMError
from swe_data_pipeline.harbor_task.task import metadata
from swe_data_pipeline.params import Judge
from swe_data_pipeline.run.stage import Stage
from swe_data_pipeline.stages.judge.prompts import PROMPT, SYSTEM
from swe_data_pipeline.utils.progress import Progress

MAX_PATCH = 40_000                     # characters of each patch the judge sees


class Verdict(BaseModel):
    score: Literal[0, 1, 2, 3]
    reason: str
    note: str                          # for a 1 only; empty otherwise
    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def _note_for_one(self) -> Verdict:
        if self.score == 1 and not self.note.strip():
            raise ValueError("a score of 1 needs the note")
        return self


def run(stage: Stage) -> None:
    """Judge the pending tasks, judge.concurrency at once. A call that keeps failing is recorded
    as error; a FatalLLMError stops the stage."""
    params: Judge = stage.params                            # type: ignore[assignment]
    llm = LLM(bench.judge_endpoint())
    tasks = stage.pending()
    progress = Progress("judge", len(tasks))
    with ThreadPoolExecutor(params.concurrency) as pool:
        futures = [pool.submit(_judge, stage, llm, task, progress) for task in tasks]
        try:
            for future in futures:
                future.result()
        except FatalLLMError:
            pool.shutdown(cancel_futures=True)
            raise


def _judge(stage: Stage, llm: LLM, task: str, progress: Progress) -> None:
    src = stage.source(task)
    instruction = (src / "instruction.md").read_text()
    prompt = PROMPT.format(repo=metadata(src)["repo"], issue=instruction,
                           gold=(src / "solution" / "gold.patch").read_text()[:MAX_PATCH],
                           test=(src / "tests" / "test.patch").read_text()[:MAX_PATCH])
    try:
        verdict, tokens = llm.complete(prompt, Verdict, system=SYSTEM)
    except RuntimeError as e:
        if isinstance(e, FatalLLMError):
            raise
        stage.record({"task": task, "passed": False, "reason": "error", "detail": str(e)[:500]})
        progress.done(f"{task}: error")
        return
    if verdict.score == 0:
        stage.save_task(task, src)
    elif verdict.score == 1:
        noted = f"{instruction.rstrip()}\n\n{verdict.note.strip()}\n"
        stage.save_task(task, src, {"instruction.md": noted})
    stage.record({"task": task, "passed": verdict.score <= 1,
                  "reason": None if verdict.score <= 1 else f"score_{verdict.score}",
                  "score": verdict.score, "detail": verdict.reason, "tokens": tokens})
    progress.done(f"{task}: score {verdict.score}")
