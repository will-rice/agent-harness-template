"""Agent protocol and the data exchanged with agents."""

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field, JsonValue


class InfraError(Exception):
    """Raise from an agent when a trial failed for reasons outside its control.

    Examples are rate limits, provider outages and broken sandboxes. These trials
    are left unscored; any other exception counts as an agent failure (score 0).
    """


class TrialContext(BaseModel):
    """Per-trial information handed to the agent."""

    task_id: str
    trial: int
    seed: int


class AgentOutput(BaseModel):
    """What an agent returns from a trial.

    Use `metadata` for tokens, cost, model version, transcript paths and so on.
    """

    output: object
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


@runtime_checkable
class Agent(Protocol):
    """Protocol for agents to be evaluated.

    Agents are pickled into a fresh process per trial, so define them at module
    level and create clients or connections inside `run`.
    """

    @property
    def name(self) -> str:
        """Return a stable identifier. Change it when the agent changes."""
        ...

    def run(self, task_input: object, context: TrialContext) -> AgentOutput:
        """Attempt a task, given only its input, and return the output."""
        ...
