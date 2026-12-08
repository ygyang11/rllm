"""Progress lines: one as each item finishes, numbered against the total."""

from __future__ import annotations

import threading


class Progress:
    """Prints `<label> [i/n] <text>` as each of n items finishes; safe to call from threads."""

    def __init__(self, label: str, total: int) -> None:
        self._label = label
        self._total = total
        self._done = 0
        self._lock = threading.Lock()

    def done(self, text: str) -> None:
        with self._lock:
            self._done += 1
            print(f"{self._label} [{self._done}/{self._total}] {text}", flush=True)
