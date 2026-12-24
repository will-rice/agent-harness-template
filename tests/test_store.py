"""Tests for result storage."""

from pathlib import Path

import pytest

from agent_harness.result import Result
from agent_harness.store import ResultStore


def make_result(trial: int) -> Result:
    """Build a result, with a line separator that must not split the record."""
    return Result(task_id="t", agent_id="a", trial=trial, score=1, output="x\u2028y")


def test_torn_final_line_is_dropped(tmp_path: Path) -> None:
    """A record cut short by a crash is removed before appending."""
    store = ResultStore(tmp_path, {})
    store.append(make_result(0))
    with store.path.open("ab") as file:
        file.write(b'{"task_id": "t", "agen')
    assert store.load() == [make_result(0)]
    store.append(make_result(1))
    assert store.load() == [make_result(0), make_result(1)]


def test_corrupt_line_is_an_error(tmp_path: Path) -> None:
    """Damage anywhere else is not silently ignored."""
    store = ResultStore(tmp_path, {})
    store.path.write_bytes(b"broken\n")
    with pytest.raises(ValueError):
        store.load()
