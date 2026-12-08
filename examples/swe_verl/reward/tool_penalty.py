"""The test result minus 0.03 for every tool call error, at most 0.3 in total."""

from __future__ import annotations

from examples.swe_verl.reward.call_errors import count_call_errors
from rllm.eval.types import EvalOutput, Signal
from rllm.hooks import FromTaskEvaluation
from rllm.sandbox.protocol import Sandbox
from rllm.types import Episode, Evaluator, Task

PENALTY_PER_ERROR = 0.03
MAX_PENALTY = 0.3


class ToolPenaltyEvaluator:
    """Subtract the tool call penalty from the reward of a task's verifier."""

    def __init__(self, verifier: Evaluator) -> None:
        self.verifier = verifier

    def evaluate(self, task: Task, episode: Episode) -> EvalOutput:
        output = self.verifier.evaluate(task, episode)
        if "error" in output.metadata:
            # A verifier that gives no reward means a broken environment: the engine retries the
            # rollout and leaves it out of training if it keeps failing.
            raise RuntimeError(f"verifier failed on {task.id}: {output.metadata['error']}")
        errors = count_call_errors(episode)
        return EvalOutput(
            reward=output.reward - min(MAX_PENALTY, PENALTY_PER_ERROR * errors),
            is_correct=output.is_correct,
            signals=[*output.signals, Signal(name="tool_call_errors", value=float(errors))],
            metadata=output.metadata,
        )


class ToolPenaltyEvaluation(FromTaskEvaluation):
    """Score each task with its own verifier, less the tool call penalty."""

    def resolve(self, task: Task, sandbox: Sandbox | None, kind: str, config: dict) -> Evaluator:
        return ToolPenaltyEvaluator(super().resolve(task, sandbox, kind, config))
