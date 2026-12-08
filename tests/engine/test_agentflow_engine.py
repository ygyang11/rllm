import asyncio

import pytest

from rllm.agents.agent import Episode, Trajectory
from rllm.data.utils import task_from_row
from rllm.engine.agentflow_engine import AgentFlowEngine
from rllm.eval.types import EvalOutput
from rllm.workflows.workflow import TerminationReason


class _Agent:
    def __init__(self):
        self.config = None

    async def arun(self, task, config):
        self.config = config
        return Episode(
            id=task.id,
            termination_reason=TerminationReason.ERROR,
            trajectories=[Trajectory(name="solver")],
        )


class _Evaluator:
    def evaluate(self, task, episode):
        return EvalOutput(reward=0.0, is_correct=False)


class _Gateway:
    """Minimal gateway double; stocked traces are returned for every session."""

    def __init__(self, traces=None):
        self.created = None
        self.deleted = None
        self._traces = traces or []

    async def acreate_session(self, session_id, is_validation=False, sampling_params=None):
        self.created = (session_id, is_validation)

    def get_session_url(self, session_id, public=True):
        return f"http://gateway/{session_id}"

    async def aget_traces(self, session_id):
        return self._traces

    async def adelete_session(self, session_id):
        self.deleted = session_id

    async def adelete_sessions(self, session_ids):
        self.deleted = session_ids[-1] if session_ids else None


def test_run_single_passes_validation_flag_and_preserves_termination_reason():
    agent = _Agent()
    gateway = _Gateway()
    engine = AgentFlowEngine(
        agent_flow=agent,
        evaluator=_Evaluator(),
        gateway=gateway,
        model="test-model",
        n_parallel_tasks=1,
        val_sampling_params={"temperature": 0.1},
    )
    task = task_from_row({"question": "q"}, "task")

    try:
        episode = asyncio.run(engine._run_single(task, "task:0", is_validation=True))
    finally:
        engine.shutdown()

    assert gateway.created == ("task:0", True)
    assert agent.config.is_validation is True
    assert agent.config.session_uid == "task:0"
    assert episode.termination_reason == TerminationReason.ERROR


def _empty_token_trace(session_id: str):
    from rllm_model_gateway.models import TraceRecord

    return TraceRecord(
        trace_id=f"t-{session_id}",
        session_id=session_id,
        model="m",
        messages=[{"role": "user", "content": "Q"}],
        response_message={"role": "assistant", "content": "A"},
        prompt_token_ids=[],  # empty → corrupts loss math if it reaches training
        completion_token_ids=[],
        logprobs=[],
        finish_reason="stop",
        metadata={},
    )


@pytest.mark.parametrize("is_validation", [False, True])
def test_strict_enrichment_follows_is_validation(is_validation):
    """Training rollouts must reject empty token IDs (EnrichMismatchError →
    retry); validation tolerates them (evaluators read message text). The old
    ``strict = hooks is None`` proxy silently disabled this for sandboxed
    training, which always has hooks."""

    @__import__("rllm").rollout(name="noop")
    def noop_flow(task, config):
        return None

    gateway = _Gateway(traces=[_empty_token_trace("task:0")])
    engine = AgentFlowEngine(
        agent_flow=noop_flow,
        evaluator=_Evaluator(),
        gateway=gateway,
        model="test-model",
        n_parallel_tasks=1,
        retry_limit=1,
    )
    task = task_from_row({"question": "q"}, "task")

    try:
        if is_validation:
            episode = asyncio.run(engine._run_single(task, "task:0", is_validation=True))
            assert episode is not None
        else:
            from rllm.engine.agentflow_engine import EnrichMismatchError

            with pytest.raises(EnrichMismatchError):
                asyncio.run(engine._run_single(task, "task:0", is_validation=False))
    finally:
        engine.shutdown()


def test_needs_env_flow_must_declare_env_param():
    """Binding a needs_env flow whose run() lacks the keyword-only ``env``
    parameter fails at construction, not mid-rollout."""
    from rllm.sandbox.sandboxed_flow import SandboxedAgentFlow

    class _LegacyFlow(SandboxedAgentFlow):
        def run(self, task, config):  # no env param
            return None

    with pytest.raises(TypeError, match="keyword-only 'env'"):
        AgentFlowEngine(
            agent_flow=_LegacyFlow(),
            evaluator=_Evaluator(),
            gateway=_Gateway(),
            model="test-model",
            n_parallel_tasks=1,
        )


def test_env_flow_receives_sandbox_and_container_url():
    """A needs_env flow gets the hook-provisioned sandbox as ``env`` and, when
    its LLM client runs in-sandbox on docker, a container-reachable URL."""
    from rllm.sandbox.sandboxed_flow import SandboxedAgentFlow

    seen = {}

    class _EnvFlow(SandboxedAgentFlow):
        llm_inside_env = True

        def run(self, task, config, *, env):
            seen["env"] = env
            seen["base_url"] = config.base_url
            return None

    sandbox = object()

    class _Hooks:
        def setup(self, task, agent_flow, uid):
            from rllm.engine.agentflow_engine import TaskContext

            return TaskContext(evaluator=_Evaluator(), env=sandbox, env_backend="docker")

    class _LoopbackGateway(_Gateway):
        def get_session_url(self, session_id, public=True):
            return f"http://127.0.0.1:9131/sessions/{session_id}/v1"

    engine = AgentFlowEngine(
        agent_flow=_EnvFlow(),
        evaluator=None,
        gateway=_LoopbackGateway(),
        model="test-model",
        n_parallel_tasks=1,
        hooks=_Hooks(),
    )
    task = task_from_row({"question": "q"}, "task")
    try:
        asyncio.run(engine._run_single(task, "task:0", is_validation=True))
    finally:
        engine.shutdown()

    assert seen["env"] is sandbox
    assert seen["base_url"].startswith("http://host.docker.internal:9131/")


def _tagged_trace(i: int, tag: str | None):
    """A trace whose request carried tag in the X-Agent header (none when tag is None)."""
    from rllm_model_gateway.models import TraceRecord

    return TraceRecord(
        trace_id=f"t{i}",
        session_id="task:0",
        model="m",
        messages=[{"role": "user", "content": f"Q{i}"}],
        response_message={"role": "assistant", "content": f"A{i}"},
        prompt_token_ids=[1, 2, i],
        completion_token_ids=[3, i],
        logprobs=[-0.1, -0.2],
        finish_reason="stop",
        metadata={"request_headers": {"x-agent": tag}} if tag is not None else {},
    )


def _header_key(trace):
    return trace.metadata.get("request_headers", {}).get("x-agent")


def test_enrich_splits_steps_by_trace_key_in_first_seen_order():
    from rllm.engine.agentflow_engine import enrich_episode_with_traces

    tags = ["main", "main", "explore", None, "main", "explore"]
    traces = [_tagged_trace(i, tag) for i, tag in enumerate(tags)]
    raw = Episode(trajectories=[Trajectory(name="cli", metadata={"origin": "cli"})])

    episode = enrich_episode_with_traces(raw, traces, "task:0", {}, trace_key=_header_key)

    assert [t.name for t in episode.trajectories] == ["cli"] * 3
    assert [t.metadata for t in episode.trajectories] == [
        {"origin": "cli", "trace_key": "main"},
        {"origin": "cli", "trace_key": "explore"},
        {"origin": "cli", "trace_key": None},
    ]
    assert [[s.prompt_ids[-1] for s in t.steps] for t in episode.trajectories] == [[0, 1, 4], [2, 5], [3]]
    assert episode.metrics["steps_collected"] == 6


@pytest.mark.parametrize("trace_key", [None, lambda trace: "main"])
def test_enrich_keeps_one_trajectory_without_distinct_keys(trace_key):
    from rllm.engine.agentflow_engine import enrich_episode_with_traces

    traces = [_tagged_trace(i, "main") for i in range(3)]
    raw = Episode(trajectories=[Trajectory(name="cli")])

    episode = enrich_episode_with_traces(raw, traces, "task:0", {}, trace_key=trace_key)

    assert len(episode.trajectories) == 1
    assert episode.trajectories[0].uid == raw.trajectories[0].uid
    assert "trace_key" not in (episode.trajectories[0].metadata or {})
    assert len(episode.trajectories[0].steps) == 3


def test_engine_splits_by_the_flows_trace_key_and_shares_the_reward():
    class _TaggingFlow:
        name = "tagging"

        def run(self, task, config):
            return None

        def trace_key(self, trace):
            return _header_key(trace)

    class _OneEvaluator:
        def evaluate(self, task, episode):
            return EvalOutput(reward=1.0, is_correct=True)

    traces = [_tagged_trace(i, tag) for i, tag in enumerate(["main", "compact", "main"])]
    engine = AgentFlowEngine(
        agent_flow=_TaggingFlow(),
        evaluator=_OneEvaluator(),
        gateway=_Gateway(traces=traces),
        model="test-model",
        n_parallel_tasks=1,
    )
    task = task_from_row({"question": "q"}, "task")
    try:
        episode = asyncio.run(engine._run_single(task, "task:0", is_validation=False))
    finally:
        engine.shutdown()

    assert [(t.name, t.metadata["trace_key"], len(t.steps), t.reward) for t in episode.trajectories] == [
        ("tagging", "main", 2, 1.0),
        ("tagging", "compact", 1, 1.0),
    ]


def test_rollout_logger_brackets_the_agent_and_the_evaluator(tmp_path):
    """Snapshot after setup, agent files before the evaluator, verifier output and summary after."""
    from rllm.engine.agentflow_engine import TaskContext
    from rllm.sandbox.sandboxed_flow import SandboxedAgentFlow

    events = []

    class _RolloutLogger:
        def rollout_dir(self, uid, step, mode, epoch):
            return tmp_path / f"{mode}_{step}_{epoch}" / uid

        def begin(self, sandbox, task, dest):
            events.append(("begin", task.metadata["workdir"], dest.relative_to(tmp_path).as_posix()))

        def save_agent(self, sandbox, task, paths, dest):
            events.append(("save_agent", task.metadata["workdir"], tuple(paths)))

        def finish(self, sandbox, episode, task, dest, step, mode, epoch):
            events.append(("finish", step, mode, "time/evaluator_s" in episode.metrics))

    class _Flow(SandboxedAgentFlow):
        stdout_log_path = "/tmp/out.log"
        output_paths = ("/root/record.jsonl",)

        def run(self, task, config, *, env):
            events.append(("agent",))

    class _RecordingEvaluator:
        def evaluate(self, task, episode):
            events.append(("evaluate",))
            return EvalOutput(reward=1.0, is_correct=True)

    class _Hooks:
        def setup(self, task, agent_flow, uid):
            return TaskContext(evaluator=_RecordingEvaluator(), env=object(), env_backend="local")

    engine = AgentFlowEngine(agent_flow=_Flow(), evaluator=None, gateway=_Gateway(), model="m", n_parallel_tasks=1, hooks=_Hooks(), rollout_logger=_RolloutLogger())
    engine.set_training_step(7, mode="train", epoch=0)
    task = task_from_row({"question": "q", "workdir": "/repo"}, "task")
    try:
        asyncio.run(engine._run_single(task, "task:0", is_validation=True))
    finally:
        engine.shutdown()

    assert events == [
        ("begin", "/repo", "train_7_0/task:0"),
        ("agent",),
        ("save_agent", "/repo", ("/tmp/out.log", "/root/record.jsonl")),
        ("evaluate",),
        ("finish", 7, "train", True),
    ]


@pytest.mark.parametrize(
    "environment, allowed",
    [
        (None, True),
        ({"network_mode": "public"}, True),
        ({"network_mode": "no-network"}, False),
        ({"allow_internet": False}, False),
        ({"network_mode": "public", "allow_internet": False}, True),  # network_mode wins
        ({"network_mode": "allowlist"}, True),
    ],
)
def test_allows_internet_reads_the_tasks_environment(environment, allowed):
    from rllm.eval._resolution import _allows_internet
    from rllm.types import Task

    metadata = {} if environment is None else {"environment": environment}
    assert _allows_internet(Task(id="t", instruction="", metadata=metadata)) is allowed


@pytest.mark.parametrize(
    "environment, backend, isolated",
    [
        ({"network_mode": "no-network"}, "docker", True),
        (None, "docker", False),
        ({"network_mode": "no-network"}, "modal", False),
    ],
)
def test_docker_sandbox_of_a_no_network_task_is_isolated_before_the_agent_runs(environment, backend, isolated):
    from rllm.engine.agentflow_engine import TaskContext
    from rllm.sandbox.backends.docker import GatewayNetwork
    from rllm.sandbox.sandboxed_flow import SandboxedAgentFlow

    class _Sandbox:
        network = None

        def isolate(self, network):
            self.network = network

    class _NetworkGateway(_Gateway):
        def docker_network(self):
            return GatewayNetwork(9090)

    sandbox, seen = _Sandbox(), {}

    class _Flow(SandboxedAgentFlow):
        llm_inside_env = True

        def run(self, task, config, *, env):
            seen["network"] = env.network
            seen["base_url"] = config.base_url

    class _Hooks:
        def setup(self, task, agent_flow, uid):
            return TaskContext(evaluator=_Evaluator(), env=sandbox, env_backend=backend)

    engine = AgentFlowEngine(agent_flow=_Flow(), evaluator=None, gateway=_NetworkGateway(), model="m", n_parallel_tasks=1, hooks=_Hooks())
    row = {"question": "q"} if environment is None else {"question": "q", "environment": environment}
    try:
        asyncio.run(engine._run_single(task_from_row(row, "task"), "task:0", is_validation=True))
    finally:
        engine.shutdown()

    assert seen["network"] == ("rllm-gateway-9090" if isolated else None)
    # Only the relay is reachable once isolated, whatever host the gateway advertises.
    assert seen["base_url"] == ("http://host.docker.internal:9090/sessions/task:0/v1" if isolated else "http://gateway/task:0")
