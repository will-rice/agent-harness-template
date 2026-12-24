"""Main harness module."""

import hashlib
import json
import multiprocessing as mp
import pickle
import threading
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed

from agent_harness.agent import Agent, AgentOutput, TrialContext
from agent_harness.config import HarnessConfig
from agent_harness.process import Outcome, call_in_process
from agent_harness.result import Result, Status
from agent_harness.store import ResultStore
from agent_harness.task import Task

AGENT_STATUS = {
    "error": Status.AGENT_ERROR,
    "timeout": Status.TIMEOUT,
    "crashed": Status.CRASHED,
    "infra": Status.INFRA_ERROR,
}


class Harness:
    """Harness for running and evaluating agents against tasks."""

    def __init__(self, config: HarnessConfig | None = None) -> None:
        """Initialize the harness with an optional config."""
        self.config = config or HarnessConfig()

    def run(self, agent: Agent, tasks: Sequence[Task]) -> list[Result]:
        """Run every trial and return results ordered by task, then trial.

        With `output_dir` set, trials that already have a score are not run again.
        Unscored ones (infrastructure and grader errors) are.
        """
        if mp.parent_process() is not None:
            raise RuntimeError(
                "Harness.run was called in a child process. Is your script missing "
                'an `if __name__ == "__main__":` guard?'
            )
        if len({task.id for task in tasks}) != len(tasks):
            raise ValueError("Task ids must be unique")
        if not self.config.debug:
            pickle.dumps((agent, tasks))  # Fail now rather than in every trial.

        trials = [
            (task, self._context(task, trial))
            for task in tasks
            for trial in range(self.config.trials)
        ]
        store = self._open_store(agent)
        done: dict[tuple[str, int], Result] = {}
        if store:
            for result in store.load():
                done[result.task_id, result.trial] = result
        pending = [
            (task, context)
            for task, context in trials
            if (previous := done.get((context.task_id, context.trial))) is None
            or previous.score is None
        ]
        for result in self._execute(agent, pending):
            if store:
                store.append(result)
            done[result.task_id, result.trial] = result
        return [done[context.task_id, context.trial] for _, context in trials]

    def _open_store(self, agent: Agent) -> ResultStore | None:
        if self.config.output_dir is None:
            return None
        # Tasks and trials can be added to a run; these would change its results.
        settings = self.config.model_dump(include={"seed", "timeout", "debug"})
        return ResultStore(self.config.output_dir, {"agent": agent.name, **settings})

    def _context(self, task: Task, trial: int) -> TrialContext:
        seed = derive_seed(self.config.seed, task.id, trial)
        return TrialContext(task_id=task.id, trial=trial, seed=seed)

    def _execute(
        self, agent: Agent, trials: list[tuple[Task, TrialContext]]
    ) -> Iterator[Result]:
        """Yield results as trials finish."""
        if self.config.debug:
            for task, context in trials:
                yield _run_in_debug(agent, task, context)
            return
        stop = threading.Event()
        # Each thread only supervises killable processes, so none can get stuck.
        with ThreadPoolExecutor(self.config.max_workers) as pool:
            try:
                futures = [
                    pool.submit(
                        _run_trial, agent, task, context, self.config.timeout, stop
                    )
                    for task, context in trials
                ]
                for future in as_completed(futures):
                    yield future.result()
            finally:
                stop.set()
                pool.shutdown(wait=False, cancel_futures=True)


def derive_seed(base_seed: int, task_id: str, trial: int) -> int:
    """Return a seed that is stable across runs, ordering and agents."""
    payload = json.dumps([base_seed, task_id, trial]).encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:4], "big") >> 1


def _run_trial(
    agent: Agent,
    task: Task,
    context: TrialContext,
    timeout: float,
    stop: threading.Event,
) -> Result:
    """Run the agent and then the grader, each in its own process."""
    # Passing only the input keeps the grader out of the agent's process.
    outcome = call_in_process(_attempt, (agent, task.input, context), timeout, stop)
    if not isinstance(outcome.value, AgentOutput):
        status = AGENT_STATUS[outcome.kind]
        score = None if status is Status.INFRA_ERROR else 0.0
        return _result(agent, context, outcome, status=status, score=score)
    grade = call_in_process(_grade, (task, outcome.value.output), timeout, stop)
    if not isinstance(grade.value, float):
        outcome = outcome._replace(error=grade.error)
        return _result(agent, context, outcome, status=Status.GRADER_ERROR, score=None)
    return _result(agent, context, outcome, status=Status.OK, score=grade.value)


def _run_in_debug(agent: Agent, task: Task, context: TrialContext) -> Result:
    """Run a trial in this process so that debuggers and tracebacks work."""
    started = time.monotonic()
    output = _attempt(agent, task.input, context)
    outcome = Outcome("ok", output, duration_s=time.monotonic() - started)
    score = _grade(task, output.output)
    return _result(agent, context, outcome, status=Status.OK, score=score)


def _attempt(agent: Agent, task_input: object, context: TrialContext) -> AgentOutput:
    output = agent.run(task_input, context)
    if not isinstance(output, AgentOutput):
        raise TypeError(f"Agent.run must return AgentOutput, got {type(output)}")
    return output


def _grade(task: Task, output: object) -> float:
    score = float(task.evaluate(output))
    if not 0 <= score <= 1:
        raise ValueError(f"Score must be between 0 and 1, got {score}")
    return score


def _result(
    agent: Agent,
    context: TrialContext,
    outcome: Outcome,
    *,
    status: Status,
    score: float | None,
) -> Result:
    output = outcome.value if isinstance(outcome.value, AgentOutput) else None
    return Result(
        task_id=context.task_id,
        agent_id=agent.name,
        trial=context.trial,
        seed=context.seed,
        status=status,
        score=score,
        output=_clean(str(output.output)) if output else None,
        error=_clean(outcome.error) if outcome.error else None,
        duration_s=outcome.duration_s,
        metadata=output.metadata if output else {},
    )


def _clean(text: str) -> str:
    """Replace lone surrogates, which cannot be written as UTF-8."""
    return text.encode(errors="replace").decode()
