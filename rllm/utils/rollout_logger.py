"""Save what each sandboxed rollout leaves behind, for review after the sandbox is gone."""

from __future__ import annotations

import base64
import io
import json
import logging
import posixpath
import shlex
import shutil
import tarfile
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rllm.sandbox.protocol import Sandbox
    from rllm.types import Episode, Task

logger = logging.getLogger(__name__)

_VERIFIER_DIR = "/logs/verifier"  # where harbor verifiers write their reward and output
_TIMEOUT = 600.0  # seconds, per sandbox command
_DIFF_MARK = "diff:"  # prefixes the diff, so an empty diff differs from no git repo

# Takes the workdir ($1, empty for the container's own) and "base" or "diff" ($2). Snapshots the
# files of the workdir's git repo as they stand, tracked or not and honoring .gitignore, into an
# index and object store under /tmp/rllm-rollout that borrow the repo's objects, so the repo's own
# index, objects and HEAD stay untouched. "base" keeps the snapshot's tree; "diff" prints the diff
# from that tree to a new snapshot, base64-encoded after the mark. Prints nothing outside a git
# repo or without a base.
_GIT_SNAPSHOT = r"""
set -e
if [ "$2" = base ]; then rm -f /tmp/rllm-rollout/base; elif [ ! -f /tmp/rllm-rollout/base ]; then exit 0; fi
git() { command git -c safe.directory='*' "$@"; }
cd "${1:-.}"
top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
git_dir=$(git rev-parse --absolute-git-dir)
mkdir -p /tmp/rllm-rollout/objects
export GIT_OBJECT_DIRECTORY=/tmp/rllm-rollout/objects
export GIT_ALTERNATE_OBJECT_DIRECTORIES="$git_dir/objects"
export GIT_INDEX_FILE=/tmp/rllm-rollout/index
cp "$git_dir/index" "$GIT_INDEX_FILE" 2>/dev/null || rm -f "$GIT_INDEX_FILE"
cd "$top"
git add -A
tree=$(git write-tree)
if [ "$2" = base ]; then
    echo "$tree" > /tmp/rllm-rollout/base
else
    printf 'diff:'
    git diff --binary --no-color --no-ext-diff "$(cat /tmp/rllm-rollout/base)" "$tree" | base64 | tr -d '\n'
fi
"""


class RolloutLogger:
    """Saves what each sandboxed rollout leaves behind, one directory per episode:

    ``<base_dir>/<subdirectory>/<mode>_step_<step>_epoch_<epoch>/<episode id>/`` holds

    - ``agent/``: the flow's output files, and ``diff.patch``, the workdir's changes from before
      the agent ran to before the verifier did
    - ``verifier/``: what the verifier wrote under ``/logs/verifier``
    - ``rollout.json``: the episode's summary, keyed like :class:`EpisodeLogger`'s episodes

    Each step is best effort: a failure is logged and the rollout goes on.
    """

    def __init__(self, base_dir: str, subdirectory: str = "rollouts"):
        self.log_dir = Path(base_dir) / subdirectory

    def rollout_dir(self, episode_id: str, step: int, mode: str = "train", epoch: int = 0) -> Path:
        """The directory of one episode, its id made filesystem-safe as EpisodeLogger does."""
        safe_id = str(episode_id).replace(":", "_").replace("/", "_")
        return self.log_dir / f"{mode}_step_{step}_epoch_{epoch}" / safe_id

    def begin(self, sandbox: Sandbox, task: Task, dest: Path) -> None:
        """Clear dest of an earlier attempt and snapshot the workdir before the agent runs."""
        shutil.rmtree(dest, ignore_errors=True)
        try:
            sandbox.exec(_git_command(task, "base"), timeout=_TIMEOUT, user="root")
        except Exception as e:
            logger.warning("[%s] workdir snapshot failed; the rollout gets no diff.patch: %s", dest.name, e)

    def save_agent(self, sandbox: Sandbox, task: Task, paths: Sequence[str | None], dest: Path) -> None:
        """Save ``agent/``: each of paths that is set, under its own name, and ``diff.patch``.

        Call before the verifier runs: verifiers commonly reset or patch test files.
        """
        agent_dir = dest / "agent"
        for path in filter(None, paths):
            try:
                _copy_out(sandbox, path, agent_dir / posixpath.basename(path.rstrip("/")))
            except Exception as e:
                logger.warning("[%s] could not save %s: %s", dest.name, path, e)
        try:
            out = sandbox.exec(_git_command(task, "diff"), timeout=_TIMEOUT, user="root")
            if out.startswith(_DIFF_MARK):
                agent_dir.mkdir(parents=True, exist_ok=True)
                (agent_dir / "diff.patch").write_bytes(base64.b64decode(out[len(_DIFF_MARK) :]))
        except Exception as e:
            logger.warning("[%s] could not take the workdir diff: %s", dest.name, e)

    def finish(self, sandbox: Sandbox, episode: Episode, task: Task, dest: Path, step: int, mode: str = "train", epoch: int = 0) -> None:
        """Save ``verifier/`` and ``rollout.json``; call after evaluation."""
        try:
            _copy_out(sandbox, _VERIFIER_DIR, dest / "verifier")
        except Exception as e:
            logger.warning("[%s] could not save the verifier output: %s", dest.name, e)
        try:
            summary = {
                "training_step": step,
                "epoch": epoch,
                "mode": mode,
                "episode_id": episode.id,
                "task_id": task.id,
                "rollout_idx": episode.id.rsplit(":", 1)[-1],
                "is_correct": episode.is_correct,
                "termination_reason": episode.termination_reason.value if episode.termination_reason else None,
                "trajectories": [{"name": t.name, "uid": t.uid, "reward": t.reward, "num_steps": len(t.steps), "metadata": t.metadata} for t in episode.trajectories],
                "metrics": episode.metrics,
                "metadata": episode.metadata,
                "finished_at": datetime.now(timezone.utc).isoformat(),
            }
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "rollout.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
        except Exception as e:
            logger.warning("[%s] could not write rollout.json: %s", dest.name, e)


def _git_command(task: Task, mode: str) -> str:
    return f"bash -c {shlex.quote(_GIT_SNAPSHOT)} rllm {shlex.quote(task.metadata.get('workdir') or '')} {mode}"


def _copy_out(sandbox: Sandbox, path: str, dest: Path) -> None:
    """Copy the file or directory at path in the sandbox to dest; nothing if there is none.

    Only regular files are written, and none outside dest: the sandbox's contents are untrusted.
    """
    parent, name = posixpath.split(path.rstrip("/"))
    quoted = shlex.quote(name)
    out = sandbox.exec(
        f"cd {shlex.quote(parent or '/')} && [ -e {quoted} ] && tar -czf - {quoted} | base64 | tr -d '\\n' || true",
        timeout=_TIMEOUT,
        user="root",
    )
    if not out.strip():
        return
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(out)), mode="r:gz") as tar:
        for member in tar.getmembers():
            parts = PurePosixPath(member.name).parts
            if not member.isfile() or not parts or parts[0] != name or ".." in parts:
                continue
            target = dest.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
