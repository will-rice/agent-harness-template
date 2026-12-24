# Fix scoring before adding harness features

The template already splits task, agent and result the way major harnesses do, but its scores can't be trusted yet. At commit 984273b, any exception becomes a score of 0.0, so a rate limit, a grader bug and a wrong answer look identical. Four config fields, including `timeout` and `max_workers`, do nothing. The agent also receives the object that grades it. Fix those three problems first, then add repeated trials, a crash-safe results log with resume, and a short summary with uncertainty. Leave out sandboxes, plugin registries, automatic retries and log viewers: anyone who needs them should use Inspect AI or Harbor. The priorities are a judgement drawn from five harness codebases and recent papers, because no source says what a minimal harness should contain.

## Three defects make current scores misleading

**Every failure scores zero.** [`harness.py`](https://github.com/will-rice/agent-harness-template/blob/984273bd322f1dad7d0d67e92d64c75445fe788b/src/agent_harness/harness.py) wraps both `agent.run` and `task.evaluate` in one `try` and records 0.0 on any exception. Inspect and Harbor instead ask who caused the failure. Agent failures and timeouts count against the agent, while infrastructure and grader failures leave the average ([Harbor](https://github.com/harbor-framework/harbor/blob/40e942491c849dadf9316b6e8ea66e7735ab33ad/docs-mintlify/jobs/error-classification.mdx), [Inspect](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/scoring-policy.qmd)). The size of the effect can be large: Anthropic measured infrastructure error rates from **5.8% down to 0.5%** on Terminal-Bench 2.0, depending only on resource limits ([Anthropic](https://www.anthropic.com/engineering/infrastructure-noise)). Practice is not unanimous, since SWE-bench flags likely infrastructure failures but keeps them in the denominator ([SWE-bench](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/swebench/harness/infra_failure.py)).

**The config promises limits it does not enforce.** `Harness.run` never reads `max_workers`, `timeout`, `seed` or `debug`, yet the README example sets the first two. Threads would not fix the timeout, because a running call can't be cancelled and its thread blocks interpreter exit ([Python docs](https://docs.python.org/3.13/library/concurrent.futures.html#threadpoolexecutor)). Only a separate process can be stopped reliably.

**The agent can reach its own grader.** `agent.run(task)` passes the whole `Task`, including `evaluate`. The Agentic Benchmark Checklist calls for isolating agents from ground truth ([Zhu et al.](https://arxiv.org/abs/2507.02825)), and HAL strips declared answer keys before the agent sees a task ([HAL](https://github.com/princeton-pli/hal-harness/blob/16bb03ebc11577fb5ea6dc8bb6c968387085e6aa/hal/benchmarks/base_benchmark.py)). This matters in practice: blocking leakage routes cut one model from **78.80% to 57.32%** on SWE-Bench Pro ([preprint](https://arxiv.org/abs/2609.08149)).

## Seven changes belong in the template

| Priority | Change                     | Design choice                                                                                                                                          |
| -------- | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1        | Separate status from score | `ok`, `agent_error`, `timeout` and `crashed` count (failures score 0). `infra_error` and `grader_error` get `score=None` and are reported as excluded. |
| 2        | Hide the grader            | Add `Task.prompt` and pass the agent only that, plus a small context holding seed and trial number.                                                    |
| 3        | Enforce limits             | Run one fresh `spawn` process per trial and kill its process group at the deadline. `debug=True` runs in-process, without a timeout.                   |
| 4        | Repeat trials              | Add `trials` to the config and `trial` to each result, with seeds from SHA-256 of base seed, task ID and trial.                                        |
| 5        | Persist and resume         | Append one JSONL line per trial, and refuse to resume if score-affecting config changed.                                                               |
| 6        | Summarise honestly         | Average within each task, then across tasks. Report the standard error, pass^k and excluded counts.                                                    |
| 7        | Identify and measure       | Replace `repr(agent)` with an explicit name. Record duration, error type, traceback and free-form metadata for tokens and cost.                        |

Two choices need care. The harness can't tell a provider outage from an agent bug, so agents need a dedicated exception to signal infrastructure trouble; **unknown exceptions should count against the agent**. Harbor also counts unlisted exceptions by default. Out-of-memory kills stay ambiguous, which is why `crashed` has its own status.

Process isolation has a price: agents, tasks and outputs must be picklable and defined at module level, so lambdas and notebook classes fail. In a local Linux prototype, all five hung test jobs stopped at the 2-second deadline and `spawn` added about 34 ms per trial. macOS and Windows were not tested. Killing a process also does not cancel remote work, which can keep billing.

On resume, rerun only missing and excluded trials. Harnesses differ here, but rerunning agent failures gives them extra chances, and Inspect warns that retries can shift the distribution of results ([Inspect](https://github.com/UKGovernmentBEIS/inspect_ai/blob/d343f8f4d185bbe80d5ce5d6f61de5baf4c887fe/docs/handling-errors.qmd)). Cut any partial last line before appending; in the local test, skipping that step lost the new record.

## Statistics should stay small but correct

The task, not the trial, is the independent unit. Pooling every trial understates uncertainty: in one worked 20-task, 20-trial example, the pooled standard error was **2.93 times too small** ([preprint](https://arxiv.org/abs/2611.19614)). Taking the standard error across task means fixes this in a few lines ([Miller](https://arxiv.org/abs/2411.00640)).

For consistency, use tau-bench's pass^k, the chance that all k attempts succeed, computed per task as C(c,k)/C(n,k) for c successes in n trials ([tau-bench](https://arxiv.org/abs/2406.12045)). It applies only to pass/fail scores and needs at least k valid trials.

Intervals are contested. Miller recommends the normal approximation, while Bowyer et al. show it under-covers on small samples and collapses to zero width at 0% or 100% ([Bowyer et al.](https://arxiv.org/abs/2503.01747)). A t-based interval, labelled approximate below about 100 tasks and suppressed when variance is zero, is a reasonable compromise, though no source validates it. Small suites catch large regressions only: under Miller's illustrative variances, 50 tasks with 5 trials each detect roughly a **17-point** difference at 80% power.

Cheap validity checks add more than further statistics. A do-nothing agent scored **38%** on tau-bench airline ([Zhu et al.](https://arxiv.org/abs/2507.02825)). Ship null and oracle agents as an example or test: the first should score near 0, the second 1.0.

## Repository fixes are cheap; framework features are not

Move `pre-commit`, `pytest`, `ruff` and `ty` out of runtime dependencies, where anyone installing the package gets them, into a `dev` group ([uv docs](https://docs.astral.sh/uv/concepts/projects/dependencies/#development-dependencies)). Drop `pydocstyle`, since ruff's `D` rules already cover it, and add an upper bound to `uv_build` plus a `py.typed` marker. In CI, replace `curl | sh` with `setup-uv` pinned by commit SHA, as GitHub advises ([GitHub](https://docs.github.com/en/actions/reference/security/secure-use)), and run with `--locked`. Keep the job name `ci`, which the branch ruleset requires. Replace the dummy test, which only asserts `True`, with tests of timeouts, crashes, resume and seeds.

A short `AGENTS.md` is optional. Developer-written files showed no significant gain in task success, although agents do follow them ([Gloaguen et al.](https://arxiv.org/abs/2602.11988)), including when stale ([Xu and Wu](https://arxiv.org/abs/2610.30571)). Limit it to commands and rules the code can't show.

| Leave out                                                     | Reason                                                                                                           |
| ------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| Sandbox layer                                                 | Large and environment-specific. State in the README that trials are not isolated from the filesystem or network. |
| Automatic retries                                             | Off by default in Inspect and Harbor. The agent's API client can handle transient errors.                        |
| Token and cost limits                                         | The harness can't see model calls, so it can only record usage.                                                  |
| Registries, multi-scorer systems, transcript formats, viewers | Inspect and Harbor already provide much of this.                                                                 |
| LLM-judge tooling                                             | Judges need calibration against human labels, which is specific to each project.                                 |

## Conclusion

The best version of this template stays small and makes no promise it can't keep. A `timeout` field that does nothing is worse than no field, because users will report results as if it worked. If the picklability requirement proves too restrictive, delete `timeout` rather than fake it with threads.

Hiding the grader closes the most direct leak, not every leak: an agent running on the same machine can still read task files. Results from untrusted or strongly optimising agents need container isolation and transcript review, and that is the point to move to a full framework.
