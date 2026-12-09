"""Background work with cancellation, without importing Tk.

Work runs on a daemon thread. Results are collected in a queue that the UI
drains from its own main loop. A generation counter marks results stale when the
user cancels or starts newer work, so old results are discarded, never shown.
"""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable


class JobError(Exception):
    """A failure with a message that is safe to show to the user."""


@dataclass
class JobResult:
    generation: int
    label: str
    value: Any = None
    error: str | None = None
    cancelled: bool = False


class JobRunner:
    """Submit one job at a time; poll from the UI loop."""

    def __init__(self) -> None:
        self.results: queue.Queue[JobResult] = queue.Queue()
        self._generation = 0
        self._lock = threading.Lock()
        self.busy = False
        self.label = ""

    @property
    def generation(self) -> int:
        return self._generation

    def submit(self, work: Callable[[], Any], label: str = "") -> int:
        """Start ``work``. Returns the generation that identifies its result."""
        with self._lock:
            self._generation += 1
            generation = self._generation
        self.busy = True
        self.label = label

        def worker() -> None:
            try:
                value = work()
            except JobError as exc:
                self.results.put(JobResult(generation, label, error=str(exc)))
            except Exception as exc:  # noqa: BLE001 - surfaced, not swallowed
                self.results.put(JobResult(generation, label, error=_describe(exc)))
            else:
                self.results.put(JobResult(generation, label, value=value))

        threading.Thread(target=worker, name=f"lingua-job-{generation}", daemon=True).start()
        return generation

    def cancel(self) -> None:
        """Mark every running job stale. Their results are dropped on poll."""
        with self._lock:
            self._generation += 1
        self.busy = False
        self.label = ""

    def poll(self) -> JobResult | None:
        """Return the next usable result, or ``None``."""
        try:
            result = self.results.get_nowait()
        except queue.Empty:
            return None
        if result.generation != self._generation:
            result.cancelled = True
            return result
        self.busy = False
        self.label = ""
        return result


def _describe(exc: Exception) -> str:
    if isinstance(exc, (OSError, ValueError)):
        return f"Could not finish that task: {exc}"
    return "That task failed. Check the details and try again."
