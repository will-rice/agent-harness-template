"""Configuration for the agent harness."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class HarnessConfig(BaseModel):
    """Configuration for the agent harness.

    Attributes:
        trials: Independent attempts per task.
        max_workers: Trials to run concurrently.
        timeout: Hard limit in seconds, applied to the agent and grader separately.
        seed: Base seed from which every trial seed is derived.
        output_dir: Where to log results. Reusing a directory resumes that run.
        debug: Run sequentially in this process and let exceptions propagate.
            `max_workers` and `timeout` are not applied.
    """

    model_config = ConfigDict(extra="forbid")

    trials: int = Field(default=1, ge=1)
    max_workers: int = Field(default=1, ge=1)
    timeout: float = Field(default=60.0, gt=0)
    seed: int = 42
    output_dir: Path | None = None
    debug: bool = False
