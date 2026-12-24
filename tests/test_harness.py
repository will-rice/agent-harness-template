"""Tests for running trials."""

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from agent_harness.agent import AgentOutput, InfraError, TrialContext
from agent_harness.config import HarnessConfig
from agent_harness.harness import Harness, derive_seed
from agent_harness.result import Result, Status


@dataclass
class EchoTask:
    """Pass when the output equals the input."""

    id: str = "task"
    input: object = "hello"

    def evaluate(self, output: object) -> float:
        """Compare output with input."""
        return float(output == self.input)


class BadGraderTask(EchoTask):
    """A task whose grader misbehaves as its input describes."""

    def evaluate(self, output: object) -> float:
        """Raise, hang or return an invalid score."""
        if output == "raise":
            raise RuntimeError("broken grader")
        if output == "hang":
            time.sleep(60)
        return float("nan") if output == "nan" else 2.0


@dataclass
class FunctionAgent:
    """Wrap a module-level function as an agent."""

    function: Callable[[object, TrialContext], object]
    name: str = "agent"

    def run(self, task_input: object, context: TrialContext) -> AgentOutput:
        """Call the function."""
        return AgentOutput(output=self.function(task_input, context))


def echo(task_input: object, context: TrialContext) -> object:
    """Return the input."""
    return task_input


def seed(task_input: object, context: TrialContext) -> object:
    """Return the seed."""
    return context.seed


def fail(task_input: object, context: TrialContext) -> object:
    """Fail like a buggy agent."""
    raise RuntimeError("agent bug")


def rate_limited(task_input: object, context: TrialContext) -> object:
    """Fail for a reason that is not the agent's fault."""
    raise InfraError("rate limited")


def crash(task_input: object, context: TrialContext) -> object:
    """Kill the process."""
    os._exit(7)


def unpicklable(task_input: object, context: TrialContext) -> object:
    """Return something that cannot leave the process."""
    return threading.Lock()


def surrogate(task_input: object, context: TrialContext) -> object:
    """Return text that is not valid Unicode."""
    return "\ud800"


def spin(task_input: object, context: TrialContext) -> object:
    """Never return and refuse to be interrupted."""
    while True:
        try:
            time.sleep(0.01)
        except BaseException:
            pass


def spawn_and_hang(task_input: object, context: TrialContext) -> object:
    """Start a subprocess, record its pid and hang."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(str(task_input)).write_text(str(child.pid))
    time.sleep(60)
    return None


def rendezvous(task_input: object, context: TrialContext) -> object:
    """Succeed only if both trials are running at the same time."""
    directory = Path(str(task_input))
    (directory / str(context.trial)).touch()
    while len(list(directory.iterdir())) < 2:
        time.sleep(0.01)
    return task_input


def log_call(task_input: object, context: TrialContext) -> object:
    """Record that the agent ran; report an outage while a marker file exists."""
    directory = Path(str(task_input))
    with (directory / "calls").open("a") as file:
        file.write(f"{context.trial}\n")
    if context.trial == 1 and (directory / "outage").exists():
        raise InfraError("outage")
    return task_input


def run_one(
    function: Callable[[object, TrialContext], object],
    task: EchoTask | None = None,
    timeout: float = 30,
) -> Result:
    """Run a single trial."""
    harness = Harness(HarnessConfig(timeout=timeout))
    [result] = harness.run(FunctionAgent(function), [task or EchoTask()])
    return result


def test_success() -> None:
    """A successful trial records its score, output, seed and duration."""
    result = run_one(echo)
    assert (result.status, result.score) == (Status.OK, 1.0)
    assert result.output == "hello"
    assert result.seed == derive_seed(42, "task", 0)
    assert result.duration_s is not None


@pytest.mark.parametrize(
    ("function", "status", "score", "error"),
    [
        (fail, Status.AGENT_ERROR, 0.0, "agent bug"),
        (unpicklable, Status.AGENT_ERROR, 0.0, "pickle"),
        (crash, Status.CRASHED, 0.0, "7"),
        (rate_limited, Status.INFRA_ERROR, None, "rate limited"),
    ],
)
def test_agent_failures(
    function: Callable[[object, TrialContext], object],
    status: Status,
    score: float | None,
    error: str,
) -> None:
    """Agent failures score 0 and infrastructure failures are unscored."""
    result = run_one(function)
    assert (result.status, result.score) == (status, score)
    assert error in (result.error or "")


@pytest.mark.parametrize("mode", ["raise", "nan", "too large", "hang"])
def test_grader_failures_are_unscored(mode: str) -> None:
    """A broken grader must not count against the agent."""
    timeout = 1 if mode == "hang" else 30
    result = run_one(echo, BadGraderTask(input=mode), timeout=timeout)
    assert (result.status, result.score) == (Status.GRADER_ERROR, None)
    assert result.output == mode
    assert result.error


def test_timeout_stops_uncooperative_agent() -> None:
    """The timeout is enforced even if the agent ignores exceptions."""
    result = run_one(spin, timeout=1)
    assert (result.status, result.score) == (Status.TIMEOUT, 0.0)
    assert result.duration_s is not None and 1 <= result.duration_s < 5


@pytest.mark.skipif(os.name != "posix", reason="uses process groups")
def test_timeout_kills_subprocesses(tmp_path: Path) -> None:
    """Subprocesses started by an agent die with it."""
    pid_file = tmp_path / "pid"
    result = run_one(spawn_and_hang, EchoTask(input=str(pid_file)), timeout=1)
    assert result.status is Status.TIMEOUT
    pid = pid_file.read_text()
    for _ in range(100):
        state = subprocess.run(
            ["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True
        ).stdout.strip()
        if not state or state.startswith("Z"):
            return
        time.sleep(0.05)
    pytest.fail(f"Subprocess {pid} survived")


def test_trials_run_concurrently(tmp_path: Path) -> None:
    """Two workers run two trials at once."""
    harness = Harness(HarnessConfig(trials=2, max_workers=2, timeout=30))
    results = harness.run(FunctionAgent(rendezvous), [EchoTask(input=str(tmp_path))])
    assert [result.status for result in results] == [Status.OK, Status.OK]


def test_seeds_are_stable_and_distinct() -> None:
    """Seeds are reproducible, and results are ordered by task and trial."""
    assert derive_seed(42, "a", 0) == 1502719207
    harness = Harness(HarnessConfig(trials=2, max_workers=4))
    results = harness.run(FunctionAgent(seed), [EchoTask("a"), EchoTask("b")])
    order = [(result.task_id, result.trial) for result in results]
    assert order == [("a", 0), ("a", 1), ("b", 0), ("b", 1)]
    expected = [str(derive_seed(42, task_id, trial)) for task_id, trial in order]
    assert [result.output for result in results] == expected
    assert len(set(expected)) == 4


def test_debug_propagates_exceptions() -> None:
    """Debug mode runs in-process and does not swallow errors."""
    harness = Harness(HarnessConfig(debug=True))
    with pytest.raises(RuntimeError, match="agent bug"):
        harness.run(FunctionAgent(fail), [EchoTask()])
    [result] = harness.run(FunctionAgent(lambda x, _: x), [EchoTask()])
    assert result.score == 1.0


def test_invalid_input_is_rejected() -> None:
    """Problems that would affect every trial fail up front."""
    with pytest.raises(ValueError, match="unique"):
        Harness().run(FunctionAgent(echo), [EchoTask(), EchoTask()])
    with pytest.raises(Exception, match="lambda"):
        Harness().run(FunctionAgent(lambda x, _: x), [EchoTask()])


def test_resume_reruns_only_unscored_trials(tmp_path: Path) -> None:
    """Scored trials are reused and infrastructure failures are retried."""
    (tmp_path / "outage").touch()
    config = HarnessConfig(trials=2, output_dir=tmp_path / "run")
    agent, tasks = FunctionAgent(log_call), [EchoTask(input=str(tmp_path))]
    first = Harness(config).run(agent, tasks)
    assert [result.score for result in first] == [1.0, None]

    (tmp_path / "outage").unlink()
    # More trials may be added to an existing run.
    second = Harness(config.model_copy(update={"trials": 3})).run(agent, tasks)
    assert [result.score for result in second] == [1.0, 1.0, 1.0]
    assert second[0] == first[0]
    assert (tmp_path / "calls").read_text().split() == ["0", "1", "1", "2"]


def test_resume_rejects_different_settings(tmp_path: Path) -> None:
    """Results from different settings are never mixed."""
    Harness(HarnessConfig(output_dir=tmp_path)).run(FunctionAgent(echo), [])
    with pytest.raises(ValueError, match="different settings"):
        config = HarnessConfig(output_dir=tmp_path, seed=1)
        Harness(config).run(FunctionAgent(echo), [])


def test_invalid_unicode_is_logged(tmp_path: Path) -> None:
    """Undecodable output must not abort the run."""
    config = HarnessConfig(output_dir=tmp_path)
    [result] = Harness(config).run(FunctionAgent(surrogate), [EchoTask()])
    assert result.output == "?"


def test_missing_main_guard_is_reported(tmp_path: Path) -> None:
    """A script without a main guard fails instead of running recursively."""
    script = tmp_path / "script.py"
    script.write_text(
        "from agent_harness.harness import Harness\n"
        "from agent_harness.scripts.run import UnreliableAgent, UppercaseTask\n"
        "print(Harness().run(UnreliableAgent(), [UppercaseTask('a')])[0].status)\n"
    )
    done = subprocess.run(
        [sys.executable, script], capture_output=True, text=True, timeout=60
    )
    assert done.stdout.strip() == "infra_error"
    assert "guard" in done.stderr
