"""Result data models."""

from enum import StrEnum

from pydantic import BaseModel, Field, JsonValue


class Status(StrEnum):
    """How a trial ended.

    Agent failures score 0. Infrastructure and grader failures say nothing about
    the agent, so they have no score and are reported separately.
    """

    OK = "ok"
    AGENT_ERROR = "agent_error"
    TIMEOUT = "timeout"
    CRASHED = "crashed"
    INFRA_ERROR = "infra_error"
    GRADER_ERROR = "grader_error"


class Result(BaseModel):
    """Result of one trial of an agent on a task."""

    task_id: str
    agent_id: str
    trial: int = 0
    seed: int | None = None
    status: Status = Status.OK
    score: float | None = Field(default=None, ge=0, le=1)
    output: str | None = None
    error: str | None = None
    duration_s: float | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
