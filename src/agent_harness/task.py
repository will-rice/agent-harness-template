"""Base task protocol."""

from typing import Protocol, runtime_checkable


@runtime_checkable
class Task(Protocol):
    """Protocol for tasks to evaluate agents on.

    Tasks must be picklable. The agent receives `input` only, never the task.
    """

    @property
    def id(self) -> str:
        """Return a unique, stable identifier. Change it when the task changes."""
        ...

    @property
    def input(self) -> object:
        """Return what the agent is given. Must not reveal the expected answer."""
        ...

    def evaluate(self, output: object) -> float:
        """Evaluate agent output and return a score between 0 and 1."""
        ...
