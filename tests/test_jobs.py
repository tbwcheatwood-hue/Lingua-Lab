"""Background work: results, failures, cancellation and stale results."""
from __future__ import annotations

import threading
import time

from core.jobs import JobError, JobRunner


def wait_for(runner, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = runner.poll()
        if result is not None:
            return result
        time.sleep(0.01)
    raise AssertionError("no result")


def test_successful_work_returns_its_value():
    runner = JobRunner()
    runner.submit(lambda: 42, "answer")
    result = wait_for(runner)
    assert result.value == 42 and result.error is None and not result.cancelled
    assert not runner.busy


def test_job_error_message_reaches_the_caller():
    runner = JobRunner()
    runner.submit(lambda: (_ for _ in ()).throw(JobError("no microphone")), "record")
    result = wait_for(runner)
    assert result.error == "no microphone"


def test_unexpected_failure_is_contained():
    runner = JobRunner()
    runner.submit(lambda: (_ for _ in ()).throw(RuntimeError("boom")), "crash")
    result = wait_for(runner)
    assert result.error and "boom" not in result.error


def test_cancel_marks_the_running_result_stale():
    runner = JobRunner()
    release = threading.Event()
    runner.submit(lambda: release.wait(2) and "late", "slow")
    runner.cancel()
    release.set()
    result = wait_for(runner)
    assert result.cancelled
    assert not runner.busy


def test_a_new_job_discards_the_previous_generation():
    runner = JobRunner()
    release = threading.Event()
    runner.submit(lambda: release.wait(2) and "old", "old")
    runner.submit(lambda: "new", "new")
    release.set()
    results = [wait_for(runner), wait_for(runner)]
    assert any(result.value == "new" for result in results)
    assert all(result.value != "old" or result.cancelled for result in results)
