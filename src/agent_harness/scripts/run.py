"""Main run script for the agent harness. Replace the toy agent and task."""

import random
from dataclasses import dataclass

from dotenv import load_dotenv

from agent_harness.agent import AgentOutput, TrialContext
from agent_harness.config import HarnessConfig
from agent_harness.harness import Harness
from agent_harness.summary import summarize


@dataclass(frozen=True)
class UppercaseTask:
    """Ask for a word in upper case."""

    word: str

    @property
    def id(self) -> str:
        """Return the task identifier."""
        return f"uppercase-{self.word}"

    @property
    def input(self) -> str:
        """Return the prompt."""
        return f"Write this word in upper case: {self.word}"

    def evaluate(self, output: object) -> float:
        """Return 1 for an exact match."""
        return float(output == self.word.upper())


class UnreliableAgent:
    """A stand-in for a model that gets the answer right most of the time."""

    name = "unreliable-v1"

    def run(self, task_input: object, context: TrialContext) -> AgentOutput:
        """Answer correctly about 80% of the time."""
        word = str(task_input).rsplit(" ", 1)[-1]
        correct = random.Random(context.seed).random() < 0.8
        return AgentOutput(output=word.upper() if correct else word)


def main() -> None:
    """Main entry point for the agent harness."""
    load_dotenv()
    config = HarnessConfig(trials=5, max_workers=4, timeout=30.0)
    tasks = [UppercaseTask(word) for word in ("agent", "harness", "template")]
    results = Harness(config).run(UnreliableAgent(), tasks)
    print(summarize(results, k=3).model_dump_json(indent=2))


if __name__ == "__main__":
    main()
