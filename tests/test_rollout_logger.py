"""RolloutLogger: a rollout's agent files, workdir diff, verifier output and summary."""

import base64
import io
import json
import subprocess
import tarfile
from pathlib import Path

import pytest

from rllm.types import Episode, Step, Task, Trajectory
from rllm.utils import rollout_logger as rollout_logger_mod
from rllm.utils.rollout_logger import RolloutLogger
from rllm.workflows.workflow import TerminationReason


class _HostSandbox:
    """Runs a sandbox's commands on this machine, with the snapshot stage moved under tmp_path."""

    def __init__(self, stage: Path):
        self.stage = str(stage)

    def exec(self, command, timeout=None, user=None):
        command = command.replace("/tmp/rllm-rollout", self.stage)
        return subprocess.run(command, shell=True, capture_output=True, text=True, check=True).stdout


def _task(workdir: Path) -> Task:
    return Task(id="t", instruction="", metadata={"workdir": str(workdir)})


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.py").write_text("x = 1\n")
    (repo / ".gitignore").write_text("build/\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo


@pytest.fixture
def sandbox(tmp_path):
    return _HostSandbox(tmp_path / "stage")


def test_diff_covers_the_rollouts_changes_only(tmp_path, repo, sandbox):
    (repo / "setup.txt").write_text("left by setup\n")  # before the snapshot: not the agent's
    logger, dest = RolloutLogger(str(tmp_path / "logs")), tmp_path / "rollout"
    (dest / "agent").mkdir(parents=True)
    (dest / "agent" / "stale.log").write_text("from an earlier attempt\n")
    logger.begin(sandbox, _task(repo), dest)
    assert not dest.exists()

    (repo / "a.py").write_text("x = 2\n")
    (repo / "new.py").write_text("y = 1\n")
    (repo / "build").mkdir()
    (repo / "build" / "out.bin").write_bytes(b"\x00\x01")
    _git(repo, "add", "new.py")  # staged in the repo's own index
    status_before = _git(repo, "status", "--porcelain")
    logger.save_agent(sandbox, _task(repo), [], dest)

    diff = (dest / "agent" / "diff.patch").read_text()
    assert "-x = 1\n+x = 2" in diff
    assert "+++ b/new.py" in diff
    assert "setup.txt" not in diff and "build/" not in diff
    assert _git(repo, "status", "--porcelain") == status_before
    assert _git(repo, "rev-list", "--count", "HEAD").strip() == "1"


def test_diff_is_empty_without_changes_and_absent_outside_git(tmp_path, repo, sandbox):
    logger = RolloutLogger(str(tmp_path / "logs"))
    logger.begin(sandbox, _task(repo), tmp_path / "unchanged")
    logger.save_agent(sandbox, _task(repo), [], tmp_path / "unchanged")
    assert (tmp_path / "unchanged" / "agent" / "diff.patch").read_bytes() == b""

    plain = tmp_path / "plain"
    plain.mkdir()
    logger.begin(sandbox, _task(plain), tmp_path / "no-git")
    logger.save_agent(sandbox, _task(plain), [], tmp_path / "no-git")
    assert not (tmp_path / "no-git" / "agent" / "diff.patch").exists()


def test_save_agent_copies_files_and_directories(tmp_path, sandbox):
    outputs = tmp_path / "outputs"
    (outputs / "sessions" / "nested").mkdir(parents=True)
    (outputs / "stdout.log").write_text("done\n")
    (outputs / "sessions" / "nested" / "record.jsonl").write_text("{}\n")
    dest = tmp_path / "rollout"

    paths = [str(outputs / "stdout.log"), str(outputs / "sessions") + "/", str(outputs / "missing"), None]
    RolloutLogger(str(tmp_path / "logs")).save_agent(sandbox, _task(outputs), paths, dest)

    assert (dest / "agent" / "stdout.log").read_text() == "done\n"
    assert (dest / "agent" / "sessions" / "nested" / "record.jsonl").read_text() == "{}\n"
    assert not (dest / "agent" / "missing").exists()


class _ArchiveSandbox:
    """Answers every command with a crafted archive of a directory named out."""

    def __init__(self, members: dict[str, bytes], symlink: str):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
            for name, data in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            link = tarfile.TarInfo("out/link")
            link.type, link.linkname = tarfile.SYMTYPE, symlink
            tar.addfile(link)
        self.out = base64.b64encode(buffer.getvalue()).decode()

    def exec(self, command, timeout=None, user=None):
        return self.out


def test_copy_out_writes_regular_files_inside_dest_only(tmp_path):
    sandbox = _ArchiveSandbox({"out/ok.txt": b"ok", "out/../escape.txt": b"x", "/abs.txt": b"x", "other/x.txt": b"x"}, symlink=str(tmp_path))

    rollout_logger_mod._copy_out(sandbox, "/somewhere/out", tmp_path / "dest")

    assert [p.relative_to(tmp_path).as_posix() for p in sorted(tmp_path.rglob("*")) if p.is_file()] == ["dest/ok.txt"]
    assert not (tmp_path / "dest" / "link").exists()


def test_finish_saves_verifier_output_and_summary(tmp_path, monkeypatch, sandbox):
    verifier = tmp_path / "verifier-src"
    verifier.mkdir()
    (verifier / "reward.txt").write_text("1\n")
    (verifier / "test_output.txt").write_text("2 passed\n")
    monkeypatch.setattr(rollout_logger_mod, "_VERIFIER_DIR", str(verifier))
    episode = Episode(
        id="task-uuid:3",
        is_correct=True,
        termination_reason=TerminationReason.ENV_DONE,
        trajectories=[Trajectory(name="cli", steps=[Step()], reward=1.0, metadata={"trace_key": "main"})],
        metrics={"n_turns": 1.0},
    )
    logger = RolloutLogger(str(tmp_path / "logs"))
    dest = logger.rollout_dir(episode.id, step=7, mode="train", epoch=0)

    logger.finish(sandbox, episode, Task(id="repo__issue-1", instruction=""), dest, step=7)

    assert dest == tmp_path / "logs" / "rollouts" / "train_step_7_epoch_0" / "task-uuid_3"
    assert (dest / "verifier" / "reward.txt").read_text() == "1\n"
    assert (dest / "verifier" / "test_output.txt").read_text() == "2 passed\n"
    summary = json.loads((dest / "rollout.json").read_text())
    assert {k: summary[k] for k in ("training_step", "mode", "episode_id", "task_id", "rollout_idx", "is_correct", "termination_reason")} == {
        "training_step": 7,
        "mode": "train",
        "episode_id": "task-uuid:3",
        "task_id": "repo__issue-1",
        "rollout_idx": "3",
        "is_correct": True,
        "termination_reason": "env_done",
    }
    assert summary["trajectories"][0] | {"uid": None} == {"name": "cli", "uid": None, "reward": 1.0, "num_steps": 1, "metadata": {"trace_key": "main"}}
    assert summary["metrics"] == {"n_turns": 1.0}
