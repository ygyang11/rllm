# SWE-verl

Train Qwen3.5-9B as a software engineering agent in the [Arktor](https://github.com/ygyang11/Arktor)
harness, with GRPO on long-horizon tasks built by [swe_data_pipeline](swe_data_pipeline/).

## Quick start

Using rLLM's verl, Megatron and vLLM dependencies. From the repository root:

```bash
TRAIN_DATA=~/swe-tasks VAL_DATA=~/swebench bash examples/swe_verl/train.sh
```

[train.sh](train.sh) holds the whole configuration, set for one node of 8 × A100 80GB: batch and
algorithm, Arktor's budget, rollouts, training parallelism, inference and validation.
