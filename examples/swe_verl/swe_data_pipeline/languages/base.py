"""What a language brings: which changed files are source and tests, its dependency files, and
the Dockerfile tasks in it start from."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

INSTALL_MARK = "# --- install ---"   # splits a Dockerfile template into its two parts


@dataclass(frozen=True)
class Language:
    sources: tuple[str, ...]          # source file extensions: only these count toward sizes
    tests: re.Pattern[str]            # test paths: they go to test.patch, the rest to gold.patch
    runnable: re.Pattern[str]         # test files that run alone: the test_files of a task
    dependencies: tuple[str, ...]     # dependency files, as globs: diffed for a reference
    dockerfile: Path                  # base and repo layers ({repo}, {base}); install layer

    def layers(self) -> tuple[str, str]:
        """The Dockerfile template's two parts: base and repo layers, and the install layer."""
        head, _, tail = self.dockerfile.read_text().partition(INSTALL_MARK + "\n")
        return head, tail
