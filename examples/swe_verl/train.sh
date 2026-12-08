#!/usr/bin/env bash
# Train Qwen3.5-9B in the Arktor harness with GRPO, on one node of 8 x 80 GB A100.
set -euo pipefail

MODEL_PATH="${MODEL_PATH:-Qwen/Qwen3.5-9B}"
TRAIN_DATA="${TRAIN_DATA:?set TRAIN_DATA to a directory of training tasks}"
VAL_DATA="${VAL_DATA:?set VAL_DATA to a directory of validation tasks}"

args=(
    rllm/backend=verl
    model_engine=megatron
    +model.name="$MODEL_PATH"
    actor_rollout_ref.model.path="$MODEL_PATH"
    +train_data="$TRAIN_DATA"
    +val_data="$VAL_DATA"

    # Batch: 16 tasks x 8 rollouts
    rllm.data.train_batch_size=16
    rllm.rollout.n=8
    actor_rollout_ref.actor.ppo_mini_batch_size=16
    actor_rollout_ref.actor.optim.lr=1e-6
    rllm.trainer.total_epochs=1

    # GRPO without std normalization or KL
    rllm.algorithm.adv_estimator=grpo
    rllm.algorithm.norm_adv_by_std_in_grpo=false
    rllm.algorithm.rollout_correction.bypass_mode=true
    rllm.algorithm.eps_clip_high=0.28
    rllm.algorithm.loss_agg_mode=rollout-mean
    rllm.rejection_sample.filter_uniform_groups=true

    # Arktor: 200 steps, a 256K context compacted at 144K, 16K tokens per call
    +arktor.max_steps=200
    +arktor.context_length=262144
    +arktor.compact_at=147456
    rllm.data.max_response_length=16384
    rllm.gateway.trace_headers='[X-Arktor-Context]'

    # Rollouts: failed environments are retried, then left out
    rllm.workflow.n_parallel_tasks=128
    rllm.workflow.raise_on_error=false
    rllm.compact_filtering.enable=true
    rllm.episode_logging.log_rollouts=true

    # Training: TP 4 x DP 2, with full recompute
    trainer.nnodes=1
    trainer.n_gpus_per_node=8
    rllm.data.max_prompt_length=147456
    actor_rollout_ref.actor.megatron.tensor_model_parallel_size=4
    actor_rollout_ref.actor.megatron.sequence_parallel=true
    actor_rollout_ref.actor.megatron.override_transformer_config.recompute_granularity=full
    actor_rollout_ref.actor.megatron.override_transformer_config.recompute_method=uniform
    actor_rollout_ref.actor.megatron.override_transformer_config.recompute_num_layers=1
    actor_rollout_ref.actor.megatron.param_offload=true
    actor_rollout_ref.actor.megatron.optimizer_offload=true
    actor_rollout_ref.actor.use_dynamic_bsz=true
    actor_rollout_ref.actor.ppo_max_token_len_per_gpu=163840
    actor_rollout_ref.model.use_fused_kernels=true

    # Inference: one vLLM engine per GPU
    actor_rollout_ref.rollout.name=vllm
    actor_rollout_ref.rollout.tensor_model_parallel_size=1
    actor_rollout_ref.rollout.gpu_memory_utilization=0.85
    actor_rollout_ref.rollout.max_model_len=262144
    +actor_rollout_ref.rollout.engine_kwargs.vllm.enable_auto_tool_choice=true
    +actor_rollout_ref.rollout.engine_kwargs.vllm.tool_call_parser=qwen3_coder
    +actor_rollout_ref.rollout.engine_kwargs.vllm.reasoning_parser=qwen3

    # Validation: avg@3 before training, at step 128 and at the end
    rllm.rollout.n_val=3
    rllm.rollout.val.temperature=0.6
    rllm.rollout.val.top_p=0.95
    +rllm.rollout.val.top_k=20
    rllm.trainer.val_before_train=true
    rllm.trainer.test_freq=128

    # Checkpoints and logging
    rllm.trainer.save_freq=64
    rllm.trainer.logger='[console,wandb]'
    rllm.trainer.project_name=swe-verl
    rllm.trainer.experiment_name=qwen3.5-9b-arktor
)

python -u -m examples.swe_verl.train "${args[@]}" "$@"
