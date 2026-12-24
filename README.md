# Agent Harness Template

A batteries-included template for building AI agent evaluation harnesses using modern Python tooling.

## Features

- **Protocol-based Design**: Small `Agent` and `Task` protocols
- **Hard Timeouts and Concurrency**: Each trial runs in its own process, which is killed at the deadline along with its subprocesses
- **Isolated Grading**: The agent's process receives the task input, never the grader
- **Honest Failure Accounting**: Agent failures score 0; infrastructure and grader failures are reported separately
- **Resumable Runs**: Results are appended to a crash-safe JSONL log
- **Repeated Trials**: Task-level standard errors, pass@k, pass^k and paired comparisons
- **Modern Tooling**: Built with `uv` for fast dependency management
- **Code Quality**: Pre-configured with `ruff`, `ty`, `pytest`, and `pre-commit` hooks

## Project Structure

```
.
├── src/agent_harness/
│   ├── agent.py               # Agent protocol, AgentOutput, TrialContext, InfraError
│   ├── config.py              # Pydantic configuration
│   ├── harness.py             # Main Harness class
│   ├── process.py             # Killable process per call
│   ├── result.py              # Result and Status models
│   ├── store.py               # JSONL result log
│   ├── summary.py             # Aggregation and comparison
│   ├── task.py                # Task protocol
│   └── scripts/
│       └── run.py             # Entry point script
├── tests/                     # Test files
├── pyproject.toml             # Project metadata and dependencies
├── .pre-commit-config.yaml    # Pre-commit hooks configuration
└── .env.example               # Example environment variables
```

## Quick Start

### 1. Install uv

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. Use this template for a new project

When creating a new project from this template:

1. Clone or fork this repository
2. Rename the `src/agent_harness` directory to your project name:
   ```bash
   mv src/agent_harness src/your_project_name
   ```
3. Update `pyproject.toml`:
   - Change `name = "agent_harness"` to your project name
   - Update `module-name = ["agent_harness"]` to your project name
   - Update `known-first-party` for ruff's import sorting
   - Update the `run` script path in `[project.scripts]`
4. Update import statements in Python files to use your new project name

### 3. Install dependencies

```bash
uv sync
```

### 4. Set up environment variables

Copy the example environment file and add your API keys:

```bash
cp .env.example .env
# Edit .env and add your API keys
```

### 5. Install pre-commit hooks

```bash
uv run pre-commit install
```

## Usage

### Running the Harness

Run the entry point script, which evaluates a toy agent:

```bash
uv run run
```

### Implementing Your Agent and Task

```python
# my_eval.py
from agent_harness.agent import AgentOutput, TrialContext
from agent_harness.config import HarnessConfig
from agent_harness.harness import Harness
from agent_harness.summary import summarize


class MyAgent:
    name = "my-agent-v1"

    def run(self, task_input: object, context: TrialContext) -> AgentOutput:
        # Your agent logic here. Create API clients here, not in __init__.
        return AgentOutput(output="4", metadata={"input_tokens": 12})


class MyTask:
    id = "addition-001"
    input = "What is 2 + 2?"

    def evaluate(self, output: object) -> float:
        return float(output == "4")


if __name__ == "__main__":
    config = HarnessConfig(trials=5, max_workers=4, output_dir="runs/my-agent-v1")
    results = Harness(config).run(MyAgent(), [MyTask()])
    print(summarize(results, k=3))
```

- Agents, tasks and outputs must be picklable, so define classes at module level and keep the `__main__` guard.
- Raise `InfraError` for problems that are not the agent's fault, such as rate limits. Any other exception scores 0.
- `context.seed` is the same for every agent on a given trial. It does not make a hosted model deterministic.
- Before trusting a new task, check that an agent that does nothing scores 0 and one that returns the known answer scores 1.

### Trial Statuses

| Status         | Meaning                                      | Score    |
| -------------- | -------------------------------------------- | -------- |
| `ok`           | The output was graded                        | 0 to 1   |
| `agent_error`  | The agent raised an exception                | 0        |
| `timeout`      | The agent exceeded the timeout               | 0        |
| `crashed`      | The agent's process died, e.g. out of memory | 0        |
| `infra_error`  | `InfraError`, or the process could not start | Unscored |
| `grader_error` | The grader raised, hung or gave a bad score  | Unscored |

Unscored trials are left out of the averages, so always report `statuses` next to the score.

### Resuming a Run

Running again with the same `output_dir` skips trials that have a score and reruns unscored ones. You can add tasks or trials to an existing run. A different agent name, seed, timeout or debug setting is refused. Changes to the code are not detected, so rename the agent or task when you change it.

### Reading the Summary

`summarize` averages each task's trials first and then averages over tasks. `stderr` is across tasks and is unreliable when there are few of them. Use `compare(results_a, results_b)` to compare two agents on the same tasks.

### Limits

- Processes are not a security sandbox. Run untrusted agents in containers.
- A killed agent cannot clean up, so remote sandboxes or API calls may keep running.
- On Windows, only the agent's own process is killed, not its subprocesses.

## Development

### Running Tests

```bash
uv run pytest
```

### Type Checking

```bash
uv run ty check src/
```

### Linting and Formatting

```bash
uv run ruff check src/
uv run ruff format src/
```

### Pre-commit Hooks

Pre-commit hooks will automatically run on every commit to ensure code quality. To run manually:

```bash
uv run pre-commit run --all-files
```

## Configuration

| `HarnessConfig` field | Default | Meaning                                                         |
| --------------------- | ------- | --------------------------------------------------------------- |
| `trials`              | `1`     | Attempts per task                                               |
| `max_workers`         | `1`     | Trials to run at once                                           |
| `timeout`             | `60.0`  | Seconds allowed for the agent, and again for the grader         |
| `seed`                | `42`    | Base for the per-trial seeds                                    |
| `output_dir`          | `None`  | Where to log results; `None` keeps them in memory               |
| `debug`               | `False` | Run in-process, let exceptions propagate and enforce no timeout |

## Dependencies

Core dependencies:

- **Pydantic**: Data validation and configuration
- **python-dotenv**: Environment variable management

Development tools:

- **ruff**: Fast Python linter and formatter
- **ty**: Static type checker
- **pytest**: Testing framework
- **pre-commit**: Git hooks for code quality

## Build System

This project uses `uv_build` as the build backend. To build the project:

```bash
uv build
```

## License

See [LICENSE](LICENSE) file for details.

## Contributing

1. Create a new branch for your feature
2. Make your changes
3. Ensure all tests pass and pre-commit hooks succeed
4. Submit a pull request
