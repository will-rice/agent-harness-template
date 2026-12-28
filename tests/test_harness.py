"""Tests for the harness."""

import logging

import pytest

from agent_harness.harness import Harness


class EchoTask:
    """Task that scores 1 when the agent returns its ID."""

    def __init__(self, task_id: str) -> None:
        """Store the task ID."""
        self.id = task_id

    def evaluate(self, output: object) -> float:
        """Score 1 when the output is the task ID."""
        return float(output == self.id)


class FailsOnBadAgent:
    """Agent that raises on the task named "bad" and echoes other task IDs."""

    def run(self, task: object) -> object:
        """Return the task ID, or raise for the task named "bad"."""
        assert isinstance(task, EchoTask)
        if task.id == "bad":
            raise ValueError("agent broke")
        return task.id


def test_failing_task_is_logged_and_does_not_stop_the_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failing task yields a failed result and a logged traceback."""
    results = Harness().run(FailsOnBadAgent(), [EchoTask("bad"), EchoTask("good")])

    assert [(r.task_id, r.score, r.output, r.error) for r in results] == [
        ("bad", 0.0, None, "agent broke"),
        ("good", 1.0, "good", None),
    ]
    [record] = caplog.records
    assert (record.name, record.levelno) == ("agent_harness.harness", logging.ERROR)
    assert "bad" in record.getMessage()
    assert "Traceback (most recent call last)" in caplog.text
    assert "ValueError: agent broke" in caplog.text
