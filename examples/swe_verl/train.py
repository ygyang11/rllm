"""Train a model in the Arktor harness with GRPO on local SWE tasks."""

import hydra

from examples.swe_verl.reward import ToolPenaltyEvaluation
from rllm.data import Dataset
from rllm.harnesses.arktor import ArktorHarness
from rllm.hooks import SandboxTaskHooks
from rllm.tasks.loader import BenchmarkLoader
from rllm.trainer import AgentTrainer


def load_tasks(path: str) -> Dataset:
    return Dataset(BenchmarkLoader.load(path).tasks)


@hydra.main(config_path="pkg://rllm.trainer.config", config_name="unified", version_base=None)
def main(config):
    arktor = config.arktor
    harness = ArktorHarness(
        max_steps=arktor.max_steps,
        arktor_config={
            "llm": {"max_tokens": config.rllm.data.max_response_length},
            "memory": {
                "max_tokens": arktor.context_length,
                "compression": {"threshold": arktor.compact_at / arktor.context_length},
            },
        },
    )

    trainer = AgentTrainer(
        config=config,
        train_dataset=load_tasks(config.train_data),
        val_dataset=load_tasks(config.val_data),
        agent_flow=harness,
        hooks=SandboxTaskHooks(evaluation=ToolPenaltyEvaluation(), sandbox_backend="docker"),
        sandbox_concurrency=config.rllm.workflow.n_parallel_tasks,
        backend="verl",
    )
    trainer.train()


if __name__ == "__main__":
    main()
