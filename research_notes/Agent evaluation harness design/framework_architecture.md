# Core architecture and API design of open-source agent evaluation harnesses

_Checked 2026-12-24 by reading cloned source. Links are pinned to the commit read. Inspect AI: commit `d343f8f` (2026-12-24, latest changelog release 0.3.298, 2026-12-16). Harbor: `40e9424` (2026-12-22, v0.31.0). SWE-bench: `02e7a74` (2026-09-02, v5.0.2). HAL: `16bb03e` (2026-07-01). OpenAI evals: `8eac7a7` (2026-04-14, v3.0.1.post1). Terminal-Bench: `567c989` (2026-12-22). No code was executed; behaviour is read from source and docs._

## How do the harnesses define task, agent, scorer, trial, environment and log? Which concepts recur?

### Takeaway

All five split the problem into task data, a callable agent, a separate grader, and a per-attempt record. Inspect and Harbor make the repeated attempt (epoch/trial) a first-class record; SWE-bench, HAL and OpenAI evals key records by task or sample only. The template already has the right task/agent/result split; its main missing concept is the attempt.

### Cited Findings

**Vocabulary map** (sources in the bullets below)

| Concept     | Inspect AI                   | Harbor                     | SWE-bench                        | HAL                                  | OpenAI evals              |
| ----------- | ---------------------------- | -------------------------- | -------------------------------- | ------------------------------------ | ------------------------- |
| Work item   | `Sample` in a `Task` dataset | Task directory             | dataset instance (`instance_id`) | entry in benchmark dict              | sample in JSONL           |
| Agent       | `Solver` / `Agent` protocol  | `BaseAgent`                | none: takes a predictions file   | `module.function` path               | `CompletionFn` / `Solver` |
| Grader      | `Scorer` -> `Score`          | Verifier -> `rewards` dict | test run -> `resolved`           | `evaluate_output()` over all outputs | inside `eval_sample()`    |
| One attempt | sample + `epoch`             | `Trial`                    | one per instance/model/run_id    | one per task/run_id                  | one per sample            |
| Run         | `eval()` -> `EvalLog`        | `Job`                      | `run_id`                         | `run_id`                             | `RunSpec.run_id`          |
| Isolation   | `SandboxEnvironment`         | `BaseEnvironment`          | Docker container (or Modal)      | local subprocess, Docker or Azure VM | none in core `Eval`       |

- **Inspect**: `Solver` is a `Protocol` with `async __call__(state, generate) -> TaskState` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/solver/_solver.py). `Scorer` is a `Protocol` with `async __call__(state, target) -> Score | None` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/scorer/_scorer.py)
- Inspect's `Score` has `value`, `answer`, `explanation`, `reason`, `metadata` (plus edit `history`), not a bare float — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/scorer/_metric.py)
- **Harbor** core concepts: task, dataset, agent, sandbox, verifier, trial, job, trajectory. "A trial is one agent's attempt at completing one task"; a job is a collection of trials run in parallel — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/docs-mintlify/core-concepts/index.mdx)
- Harbor's agent method is `async run(instruction, environment, context) -> None`. The agent writes usage into the mutable `AgentContext`, ideally _as it executes_, so partial data survives a timeout — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/agents/base.py)
- Harbor's verifier runs `tests/test.sh`, which writes `reward.txt` (single number) or `reward.json` (named metrics) — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/docs-mintlify/tasks/verifier.mdx)
- **Terminal-Bench** now runs on Harbor (`harbor run -d terminal-bench/terminal-bench@latest -k 5 --agent oracle ...`). The README says to run the oracle solutions 5x first to confirm tasks work in your environment — [Source](https://github.com/harbor-framework/terminal-bench/blob/567c989ec147751f955f5e29f6c2d57a51f636f2/README.md)
- **SWE-bench** harness grades existing predictions (`instance_id`, `model_name_or_path`, `model_patch`); it does not run the agent. A `gold` predictions path uses the reference patches — [Source](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/swebench/harness/run_evaluation.py)
- **HAL**: agents are given as `--agent_function module.function` — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/cli.py). Benchmarks subclass `BaseBenchmark` and implement `evaluate_output(agent_output, run_id)`. The base class strips declared ground-truth keys before the agent sees a task, and warns if none are declared — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/benchmarks/base_benchmark.py)
- **OpenAI evals**: subclasses implement `eval_sample(sample, rng)` and `run(recorder)`. `SolverEval` creates a new solver copy per sample so stateful agents do not interfere — [Source](https://github.com/openai/evals/blob/8eac7a7de5215c907fbddc30efdaf316913eccdd/evals/eval.py)

### Inferences

- **The template's `run(task: object)` passes the grader to the agent.** The `Task` object carries `evaluate()`, so an agent can reach the answer key. HAL strips ground truth and Harbor uploads tests only after the agent runs. A small fix is for `Task` to expose a `prompt`/`input` and for the harness to pass only that. This is an API-breaking change, but the template has only a dummy test to break.
- A fresh agent per attempt (OpenAI evals' copy, Harbor's `Trial.create` per attempt) argues for accepting an agent _factory_, or at least documenting that `run` must be stateless and thread-safe.
- `agent_id=repr(agent)` in the template is unsafe as a persistent key: a default `repr` contains a memory address that changes between runs. Harbor requires a named agent. Add `id` (or `name`) to the protocol.

### Gaps

- METR Vivaria, lm-evaluation-harness, DeepEval, Braintrust and other harnesses were not examined, so "converge" means across these five codebases only.

## What are the exact APIs and defaults for repeated trials, concurrency, limits, retries and error handling?

### Takeaway

Defaults are conservative: one attempt per task everywhere examined, zero sample/trial retries in Inspect and Harbor, and bounded concurrency. The strongest design lesson is that agent failures (including timeouts) are gradable outcomes, while infrastructure failures are kept out of the score, or at least flagged, rather than silently recorded as 0.

### Cited Findings

**Defaults**

| Setting         | Inspect AI                           | Harbor                                                                 | SWE-bench                       | HAL                                       | OpenAI evals                 |
| --------------- | ------------------------------------ | ---------------------------------------------------------------------- | ------------------------------- | ----------------------------------------- | ---------------------------- |
| Repeats         | `epochs=1`                           | `n_samples=1` (`-k`)                                                   | none                            | none in `hal-eval`                        | none in core `Eval`          |
| Concurrency     | `max_samples` = max_connections (10) | `n_concurrent_trials=4`                                                | `--max_workers 4`               | `--max_concurrent 1`                      | 10 threads (`EVALS_THREADS`) |
| Time limit      | `time_limit=None`                    | per task; agent `timeout_sec=None`, scaled by `timeout_multiplier=1.0` | `--timeout 1800` s (tests only) | `--task_timeout 2700` s                   | none in core `Eval`          |
| Attempt retries | `retry_on_error`: none               | `retry.max_retries=0`                                                  | none                            | 3 attempts, transient only (local runner) | none in core `Eval`          |
| On error        | `fail_on_error=True` (abort)         | record and continue                                                    | log and continue                | record `"ERROR: ..."`                     | exception propagates         |

- Inspect signatures and docstring defaults (`epochs`, `fail_on_error`, `continue_on_fail`, `retry_on_error`, `score_on_error`, `message_limit`, `token_limit`, `turn_limit`, `time_limit`, `working_limit`, `cost_limit`, `max_samples`) — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/_eval/eval.py); `DEFAULT_EPOCHS = 1`, `DEFAULT_MAX_CONNECTIONS = 10` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/_util/constants.py)
- Harbor `JobConfig` and `RetryConfig` (exponential backoff: `min_wait_sec=1.0`, `wait_multiplier=1.0`, `max_wait_sec=60.0`). `n_attempts` is now a deprecated alias for `n_samples` — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/models/job/config.py); task-level agent `timeout_sec` — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/models/task/config.py)
- SWE-bench CLI defaults — [Source](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/swebench/harness/run_evaluation.py). HAL CLI defaults — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/cli.py). OpenAI evals threads (its async path defaults to `concurrency=32`) — [Source](https://github.com/openai/evals/blob/8eac7a7de5215c907fbddc30efdaf316913eccdd/evals/eval.py)

**Repeated trials and aggregation**

- Inspect runs each sample `epochs` times, then reduces per sample _before_ computing metrics. Default reducer is `mean`; others include `pass_at_{k}` (at least one success in k), `pass_k_{k}` (all k succeed) and `at_least_{k}` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/metrics.qmd)
- Harbor computes `pass_at_k` per task, then averages over tasks; only for single 0/1 rewards and only over trials with a valid reward — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/utils/pass_at_k.py)
- HAL has no repeat flag in `hal-eval`; its reliability suite repeats runs by calling `hal-eval` K times — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/reliability_eval/reliability_evaluation_changes.md)

**Limits and timeouts**

- Inspect: "Sample limits don't result in errors, but rather an early exit"; samples that hit limits are still scored — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/setting-limits.qmd). The limit hit is stored in a `limit` field separate from `error` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/log/_log.py)
- Harbor records `AgentTimeoutError` but still runs the verifier, and the reward counts — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/docs-mintlify/jobs/error-classification.mdx)
- HAL (local runner) runs each task in a subprocess and kills it at the timeout. Its transient-error check matches "timed out", so a timed-out task is retried, up to 3 attempts in total — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/utils/local_runner.py)
- Python: `Future.result(timeout=...)` only bounds the wait. A running call cannot be cancelled, and `ThreadPoolExecutor` threads are joined before the interpreter can exit. Python 3.14 documents `ProcessPoolExecutor.terminate_workers()` / `kill_workers()` — [Source](https://raw.githubusercontent.com/python/cpython/3.14/Doc/library/concurrent.futures.rst)

**Error handling**

- Inspect `fail_on_error`: `True` aborts on first sample error (default), `False` never, 0-1 is a tolerated proportion, >1 a tolerated count. Errored samples are _not scored_ unless `score_on_error=True` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/handling-errors.qmd)
- Inspect warns that retrying errored samples risks distribution shift, because inputs that trigger agent bugs get re-rolled more often. Retried errors are kept in `error_retries` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/handling-errors.qmd)
- Inspect's scoring policy: with one correct, one incorrect, one scoring error and one unparsable grader verdict, accuracy is 0.5, i.e. failures to score leave the denominator — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/scoring-policy.qmd)
- Harbor classifies each exception type by three booleans: `should_retry`, `should_grade`, `has_valid_reward`. Agent timeout, non-zero agent exit and context overflow are graded, valid and not retried. Sandbox failures are retried and never valid. API rate limits are retried, graded, not valid. Unlisted types default to all three true. Invalid rewards enter neither numerator nor denominator of the mean — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/docs-mintlify/jobs/error-classification.mdx)
- SWE-bench v5 takes the opposite approach on the denominator: it tags likely infrastructure failures from logs (`infra_failure_ids`, `ambiguous_failure_ids`) but only as advice; instances stay in unresolved/error — [Source](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/swebench/harness/infra_failure.py)

**Seeds**

- OpenAI evals derives a per-sample RNG from the string `f"{sample_id}:{seed}"`, so results do not depend on execution order; default seed 20220722 — [Source](https://github.com/openai/evals/blob/8eac7a7de5215c907fbddc30efdaf316913eccdd/evals/eval.py)
- Inspect's `--seed` is a model generation option, supported only by some providers (OpenAI, Google, Groq, Mistral, HuggingFace, vLLM) — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/options.qmd)

### Inferences

- **The template's `score=0.0` on any exception is its most consequential flaw.** It makes a harness bug, a rate limit, and a wrong answer look the same. Suggested change: `score: float | None = None`, with `None` for errored runs, and a summary that reports the error count beside the mean. Dropping errors silently would inflate scores, so both numbers must be shown.
- Agent errors and grader errors should be distinguished, since the current single `try` covers both `agent.run` and `task.evaluate`. A cheap version is a `status` literal such as `"ok" | "agent_error" | "timeout" | "eval_error"`.
- Timeouts need a policy choice. Inspect and Harbor grade whatever state exists; the template's agent returns its output only at the end, so there is usually nothing to grade. Counting a timeout as a failed attempt (score 0, `status="timeout"`) matches Harbor's and Inspect's intent that timeouts stay in the denominator.
- **`max_workers`, `timeout`, `seed` and `debug` are declared but unused in the template's `Harness.run`.** Implement or delete them. With threads, `timeout` cannot stop the agent, only stop waiting for it, and a hung thread also blocks interpreter exit. Real enforcement needs a process per attempt (picklable agents and tasks) or a cooperative async agent. For a 100-line template: threads for `max_workers`, with the soft-timeout limitation documented, or a subprocess if hard kills matter.
- Starting the timeout clock at submission would charge queue time to the task; it must start when the attempt starts.
- A per-attempt seed (`f"{seed}:{task_id}:{trial}"`) is the simplest way to make `seed` meaningful under concurrency. Changing Python's global `random` seed inside threads would not be safe.

### Gaps

- Whether HAL's retrying of timeouts is intended is not stated in the code read.
- HAL's Docker and VM runners were not checked for the same retry behaviour.

## What result records and logs do they persist, and how do they resume an interrupted run?

### Takeaway

Every harness writes per-attempt results to disk during the run, and all five can skip finished work on a re-run (OpenAI evals only at whole-eval granularity). HAL's append-only JSONL is the closest match to a small template; Harbor adds the important safety check of refusing to resume under a changed config.

### Cited Findings

**Records**

- Inspect `EvalSample`: `id`, `epoch`, `input`, `target`, `messages`, `output`, `scores`, `metadata`, `events`, `model_usage`, `started_at`, `completed_at`, `total_time`, `working_time`, `uuid`, `error`, `error_retries`, `limit`. `EvalLog` holds `version`, `status` (starts as `"started"`), `eval`, `plan`, `results`, `stats`, `error`, `samples`. The `eval` spec includes `config`, git `revision` and `packages` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/log/_log.py)
- Inspect `EvalError` stores `message` and `traceback` — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/src/inspect_ai/_util/error.py)
- Inspect's default log format is binary `.eval` (about 1/8 the size of JSON, incremental sample access); `.json` is the alternative — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/eval-logs.qmd)
- Harbor `TrialResult`: `schema_version`, `id`, `task_name`, `trial_name`, `task_checksum`, `config`, `agent_info` (name, version, model), `agent_result`, `verifier_result`, `exception_info`, start/finish times, and separate timings for environment setup, agent setup, agent execution and verifier. `ExceptionInfo` has type, message, traceback, time — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/models/trial/result.py)
- Harbor `AgentContext` usage fields are all optional: `n_input_tokens`, `n_cache_tokens`, `n_output_tokens`, `cost_usd`, `metadata` — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/models/agent/context.py)
- HAL appends one `{task_id: output}` line per finished task to `{run_id}_RAW_SUBMISSIONS.jsonl` under a lock, with timings in a second JSONL — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/utils/local_runner.py). Its final `{run_id}_UPLOAD.json` holds config, run command, results, total cost, git info, an agent directory hash and wall-clock times — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/benchmarks/base_benchmark.py)
- SWE-bench writes `report.json` per instance under run_id/model/instance_id, plus run metadata recording the dataset graded against — [Source](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/swebench/harness/run_evaluation.py). The run-level `results.json` lists IDs by outcome (completed, resolved, unresolved, error, incomplete) — [Source](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/swebench/harness/reporting.py)
- OpenAI evals writes JSONL: a `spec` line, then events (`run_id`, `event_id`, `sample_id`, `type`, `data`, `created_by`, `created_at`), then a `final_report` line — [Source](https://github.com/openai/evals/blob/8eac7a7de5215c907fbddc30efdaf316913eccdd/evals/record.py)

**Resume**

- **HAL**: `--continue_run` with the same `--run_id` reads the JSONL, skips tasks whose value does not start with `"ERROR"`, tolerates malformed lines, and re-runs the rest — [Source](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/agent_runner.py)
- **Harbor**: the job directory is the unit of resume. It compares the saved `config.json` and raises `FileExistsError` if the config differs (ignoring location, job name and `debug`), deletes trial directories with no `result.json`, and loads the rest — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/job.py). `harbor job resume` re-runs only `CancelledError` trials by default; `--filter-error-type` adds others — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/cli/jobs.py)
- **SWE-bench**: re-running with the same `run_id` skips any instance that has a `report.json`. Errored or timed-out instances never write one, so they are re-run — [Source](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/swebench/harness/run_evaluation.py)
- **OpenAI evals**: only the set runner `oaievalset` has `--resume` ("Resume from last checkpoint"); it tracks completed eval commands, not samples — [Source](https://github.com/openai/evals/blob/8eac7a7de5215c907fbddc30efdaf316913eccdd/evals/cli/oaievalset.py)
- **Inspect**: `eval_retry()` writes a new log and reuses completed samples — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/_errors_and_retries.md). `eval_set()` scopes completed work to a dedicated log directory; re-running the same command continues, and adding epochs runs only the additions — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/eval-sets.qmd). After a hard crash it recovers unflushed samples from a separate buffer database kept for 3 days — [Source](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/handling-errors.qmd)

### Inferences

- A minimal equivalent: append `Result.model_dump_json()` plus newline as each attempt finishes, written only by the coordinating thread (so no lock is needed), and on start skip keys already present. The key must be `(agent_id, task_id, trial)`, not `task_id` alone, or trials and agents collide.
- Two resume rules worth copying: ignore a truncated last line (HAL), and refuse to resume under a changed config (Harbor). The config comparison should cover only score-affecting fields; `max_workers` and `debug` should be free to change.
- Whether resume re-runs errors is a policy choice, and the harnesses differ: HAL and SWE-bench re-run all errors, Harbor only cancellations. Re-running harness errors but not timeouts fits the `status` field suggested above.
- Minimum useful additions to `Result`: `trial: int`, `status`, `duration_s`, `error_type` + traceback, and a free-form `metadata: dict` for tokens and cost.

### Gaps

- Resume behaviour was read from code and docs, not tested by interrupting real runs.

## Which features are essential for a minimal template and which would be overkill?

### Takeaway

This section is judgement based on the findings above, not a claim made by any source. Fix score-on-error first, make the existing config fields work, then add trials, JSONL with resume, and a summary. Leave out sandboxes, plugin registries, retries with backoff, and viewers.

### Cited Findings

- Features present in at least four of the five codebases: a stable per-item ID, a run ID or run directory, bounded concurrency, and on-disk per-item results (see tables and sources above; for example [HAL runner](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/utils/local_runner.py), [Harbor queue](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/trial/queue.py))
- Harbor's trial queue is a semaphore around "run attempt, check errors, back off, retry", which shows the core scheduling idea is small — [Source](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/src/harbor/trial/queue.py)

### Inferences

**Adopt, in priority order**

| #   | Change                                                                                                     | Precedent                            | Rough size |
| --- | ---------------------------------------------------------------------------------------------------------- | ------------------------------------ | ---------- |
| 1   | `score: float \| None`, `None` on error; separate agent and grader errors; keep error type and traceback   | Inspect, Harbor                      | ~15 lines  |
| 2   | Make `max_workers` and `timeout` work, or remove them; `debug=True` re-raises (cf. Inspect `debug_errors`) | all / Inspect                        | ~20 lines  |
| 3   | `trials: int = 1` in config and `trial` in `Result`                                                        | Inspect `epochs`, Harbor `n_samples` | ~5 lines   |
| 4   | Append-only JSONL and skip-completed resume, with a config check                                           | HAL, Harbor                          | ~25 lines  |
| 5   | `summarize()`: mean per task, then across tasks; error count; number of tasks and trials                   | Inspect reducers, Harbor stats       | ~15 lines  |
| 6   | Agent `id`; pass the agent a task input rather than the grader                                             | Harbor, HAL                          | ~5 lines   |
| 7   | `duration_s` and `metadata` on `Result`                                                                    | Inspect, Harbor                      | ~3 lines   |

Line counts are estimates, not measured.

**Optional, one line of docs each**

- Automatic retries: off by default in Inspect and Harbor, and Inspect warns of bias. Let the agent's own API client handle transient API errors.
- Oracle and no-op agents as a sanity check (Terminal-Bench oracle, SWE-bench `gold`). Useful as an example or a test, and no new API is needed.
- Token, message and cost limits: the harness cannot enforce these without seeing model calls. Record them in `metadata`.

**Overkill for a ~100-line template**

- Sandbox abstraction (leave it to the task or agent, and say in the README that nothing is isolated), registries and decorators, multi-scorer and custom-reducer systems, event transcripts and trajectory formats, binary logs and viewers, crash-recovery databases, per-exception policy tables, hosted uploads.
- If those are needed, use Inspect AI or Harbor instead of growing the template.

### Gaps

- No source directly evaluates what a minimal harness should contain.
- Statistical reporting (confidence intervals, clustered errors) was not covered here.
