# Runtime patterns and repository tooling for the agent harness template

Researched 2026-12-24. Evidence labels used below:

- **[doc]** read in a primary source. docs.python.org, docs.astral.sh, docs.github.com and arxiv.org were unreachable from this session, so Python, uv and GitHub docs were read from their source repositories (CPython 3.13 and 3.14 branches, `astral-sh/uv` main, `github/docs` main) and papers through alphaXiv. Links point to the public page or source file.
- **[experiment]** run locally on 2026-12-24 on Linux, CPython 3.13.18, single runs. Nothing was tested on macOS or Windows.
- **[repo]** observed in this repository at commit `984273b`.

## 1. Concurrency and a hard per-trial timeout in Python 3.13

### Takeaway

Only a process can be stopped at a deadline; threads and `asyncio.to_thread` work cannot, and coroutines stop only if they cooperate. For a sync `Agent.run`, the soundest simple design is one fresh process per trial, supervised by a single-threaded parent loop that kills the process group at the deadline. A prototype handled all ten test cases in 3.13 using only the standard library.

### Cited Findings

**Current state of the repo**

- `HarnessConfig` declares `max_workers`, `timeout`, `seed` and `debug`, but `Harness.run` reads none of them. It is a sequential loop. The README example sets `max_workers=4, timeout=30.0`, which has no effect. [repo] — [harness.py](https://github.com/will-rice/agent-harness-template/blob/main/src/agent_harness/harness.py), [config.py](https://github.com/will-rice/agent-harness-template/blob/main/src/agent_harness/config.py)
- Exceptions become `score=0.0` with `error=str(e)`, so an infrastructure failure is averaged in as an agent failure unless the consumer checks `error`. `agent.run` and `task.evaluate` share one `try`, so a grader bug is also recorded as an agent failure. [repo] — [harness.py](https://github.com/will-rice/agent-harness-template/blob/main/src/agent_harness/harness.py)

**What a timeout actually stops**

| Mechanism                                                           | At the deadline                                                                   | Evidence                                                                                                                                                    |
| ------------------------------------------------------------------- | --------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ThreadPoolExecutor` + `result(timeout=)`                           | Caller gets `TimeoutError`. The thread keeps running and holds its worker slot.   | Timeout at 1.0 s; `cancel()` returned `False`; the 4 s job still finished; the next queued task started only at 4.0 s; process exited at 4.1 s [experiment] |
| `asyncio.timeout` around `to_thread(fn)`                            | The await is cancelled, the thread is not.                                        | Timeout fired at 1.0 s; `asyncio.run` did not return until 4.0 s, when the thread ended [experiment]                                                        |
| `asyncio.timeout` around a coroutine that makes a blocking call     | Nothing happens until the call returns.                                           | `time.sleep(3)` under a 1 s timeout ended at 3.0 s and raised **no** `TimeoutError` [experiment]                                                            |
| `asyncio.timeout` around a coroutine that swallows `CancelledError` | Cancellation is lost.                                                             | Ran to 4.0 s under a 1 s timeout with no `TimeoutError` [experiment]                                                                                        |
| `ProcessPoolExecutor` + `result(timeout=)`                          | Caller gets `TimeoutError`. The worker keeps running and blocks interpreter exit. | `cancel()` returned `False`; process exited at 4.1 s even after `shutdown(wait=False, cancel_futures=True)` [experiment]                                    |
| Killing one pool worker                                             | The whole pool breaks.                                                            | Both the killed job and an unrelated running job raised `BrokenProcessPool` [experiment]                                                                    |
| Daemon thread                                                       | Does not block exit, but still runs until exit.                                   | Process exited while the worker was alive [experiment]                                                                                                      |
| Dedicated `Process` + `SIGKILL` to its group                        | Stopped, including subprocesses in that group.                                    | See the prototype below [experiment]                                                                                                                        |

**Documented limits**

- Threads: "All threads enqueued to `ThreadPoolExecutor` will be joined before the interpreter can exit", and "it is recommended that `ThreadPoolExecutor` not be used for long-running tasks." [doc] — [concurrent.futures 3.13](https://docs.python.org/3.13/library/concurrent.futures.html#threadpoolexecutor)
- `Future.cancel()` returns `False` if the call is currently executing. [doc] — [concurrent.futures 3.13](https://docs.python.org/3.13/library/concurrent.futures.html#concurrent.futures.Future.cancel)
- `shutdown(cancel_futures=True)` does not cancel running futures, and regardless of `wait`, "the entire Python program will not exit until all pending futures are done executing." [doc, read in 3.14] — [Executor.shutdown](https://docs.python.org/3/library/concurrent.futures.html#concurrent.futures.Executor.shutdown)
- Daemon threads "are abruptly stopped at shutdown. Their resources (such as open files, database transactions, etc.) may not be released properly." [doc] — [threading 3.13](https://docs.python.org/3.13/library/threading.html#thread-objects)
- `asyncio.timeout` works by cancelling the current task and converting `CancelledError` to `TimeoutError`, so the `TimeoutError` can only be caught _outside_ the context manager. [doc] — [asyncio tasks 3.13](https://docs.python.org/3.13/library/asyncio-task.html#asyncio.timeout)
- `asyncio.wait_for` waits until the future is actually cancelled, "so the total wait time may exceed the _timeout_." [doc] — [asyncio tasks 3.13](https://docs.python.org/3.13/library/asyncio-task.html#asyncio.wait_for)
- `TaskGroup` and `asyncio.timeout` "might misbehave if a coroutine swallows `asyncio.CancelledError`." [doc] — [asyncio tasks 3.13](https://docs.python.org/3.13/library/asyncio-task.html#task-cancellation)
- `terminate_workers()` and `kill_workers()` on `ProcessPoolExecutor` are "Added in version 3.14". Both act on **all** living workers and then shut the executor down, so even on 3.14 they are not a per-trial timeout. [doc] — [concurrent.futures 3.14](https://docs.python.org/3/library/concurrent.futures.html#concurrent.futures.ProcessPoolExecutor.terminate_workers). `hasattr(executor, "kill_workers")` is `False` on 3.13.18 [experiment].
- `ProcessPoolExecutor` needs picklable callables, arguments and results, and an importable `__main__`; it does not work in the interactive interpreter. [doc] — [concurrent.futures 3.13](https://docs.python.org/3.13/library/concurrent.futures.html#processpoolexecutor)
- `Process.terminate()` sends `SIGTERM`; exit handlers and `finally` clauses do not run, and descendant processes "will _not_ be terminated -- they will simply become orphaned." `kill()` is the same with `SIGKILL`. [doc] — [multiprocessing 3.13](https://docs.python.org/3.13/library/multiprocessing.html#multiprocessing.Process.terminate)
- Terminating a process that is using a shared pipe, queue, lock or semaphore can corrupt it or deadlock other processes. [doc] — [multiprocessing 3.13](https://docs.python.org/3.13/library/multiprocessing.html#multiprocessing.Process.terminate)
- `Process.join(timeout)` returns `None` whether or not the process ended; check `exitcode`. [doc] — [multiprocessing 3.13](https://docs.python.org/3.13/library/multiprocessing.html#multiprocessing.Process.join)
- Daemonic processes may not create child processes. [doc] — [multiprocessing 3.13](https://docs.python.org/3.13/library/multiprocessing.html#multiprocessing.Process.daemon)
- A process that has put items on a `Queue` waits for the feeder thread to flush before it terminates. [doc] — [multiprocessing guidelines 3.13](https://docs.python.org/3.13/library/multiprocessing.html#programming-guidelines)
- `subprocess.run(timeout=)` does kill and wait for its direct child; `Popen.communicate(timeout=)` does not kill it. [doc] — [subprocess 3.13](https://docs.python.org/3.13/library/subprocess.html#subprocess.run)

**Start methods**

- 3.13 defaults: `fork` on POSIX except macOS, `spawn` on macOS and Windows. Forking a multithreaded process "is problematic" and raises `DeprecationWarning` when detected (3.12+). [doc] — [multiprocessing 3.13](https://docs.python.org/3.13/library/multiprocessing.html#contexts-and-start-methods)
- 3.14 changed the POSIX default to `forkserver`; `fork` is no longer the default anywhere. [doc] — [multiprocessing 3.14](https://docs.python.org/3/library/multiprocessing.html#contexts-and-start-methods)
- With `spawn` or `forkserver` the main module must be safely importable, so scripts need `if __name__ == "__main__":`. [doc] — [multiprocessing guidelines 3.13](https://docs.python.org/3.13/library/multiprocessing.html#programming-guidelines)

**Prototype results: one process per trial** [experiment]

- Ten jobs, 5 workers, 2 s timeout, under both `spawn` and `forkserver`. All five hung jobs were reported as timeouts at 2.0 s: a CPU spin, a sleep, a loop catching `BaseException`, a job ignoring `SIGTERM`, and a job that had started its own subprocess. That subprocess was gone afterwards.
- Other outcomes were told apart: raised exception, hard exit (`os._exit(7)` reported as crashed with code 7), unpicklable return value (reported as an error), and a 5 MB result returned intact.
- Ctrl-C with three live trials: the parent exited in 0.02 s and left no trial subprocess behind.
- Overhead per trivial trial: about 34 ms with `spawn`, 3 ms with `forkserver`, 1 ms with `fork`. These exclude the import cost of real agent SDKs.

**Core of the prototype**

```python
def _child(conn, fn, args):
    if os.name == "posix":
        os.setsid()                       # own process group, so killpg reaches subprocesses
    try:
        msg = ("ok", fn(*args))
    except BaseException as e:
        msg = ("error", f"{type(e).__name__}: {e}")
    try:
        conn.send(msg)
    except Exception as e:                # unpicklable output
        conn.send(("error", f"unserialisable: {type(e).__name__}: {e}"))
    conn.close()

def _kill(p):
    if os.name == "posix":
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    p.kill()

def run_all(ctx, jobs, max_workers, timeout):      # ctx = mp.get_context("spawn")
    todo, live = deque(jobs), {}                   # conn -> (key, process, deadline)
    try:
        while todo or live:
            while todo and len(live) < max_workers:
                key, fn, args = todo.popleft()
                recv, send = ctx.Pipe(duplex=False)
                p = ctx.Process(target=_child, args=(send, fn, args))
                p.start()
                send.close()                       # so a dead child gives EOFError
                live[recv] = (key, p, time.monotonic() + timeout)
            nearest = min(d for _, _, d in live.values())
            ready = set(wait(list(live), max(0, nearest - time.monotonic())))
            now = time.monotonic()
            for conn in [c for c, (_, _, d) in live.items() if c in ready or d <= now]:
                key, p, _ = live[conn]
                if conn in ready:
                    try:
                        status, payload = conn.recv()
                    except EOFError:
                        p.join(1)
                        status, payload = "crashed", p.exitcode
                else:
                    status, payload = "timeout", None
                _kill(p); p.join(); conn.close(); del live[conn]
                yield key, status, payload
    finally:                                       # Ctrl-C or consumer stops early
        for conn, (_, p, _) in live.items():
            _kill(p); p.join(); conn.close()
```

`wait` is `multiprocessing.connection.wait`.

### Inferences

- **Recommended design.** Keep `Agent.run` synchronous. Run each trial in a new process from an explicit `mp.get_context("spawn")`, with one pipe per trial, `SIGKILL` to the group at the deadline, and one single-threaded parent that also owns the results file. One pipe per process avoids the documented shared-pipe corruption, and a single parent thread makes Ctrl-C cleanup simple.
- **`spawn` over `forkserver` as the default.** It behaves the same on every platform. 34 ms is negligible next to LLM calls. Offer `forkserver` only if heavy imports make startup matter.
- **Async agents need no second code path.** A user's `run` can call `asyncio.run(...)` inside its own process, and the process kill covers code that ignores cancellation. Inside the agent, `asyncio.timeout` remains useful as a soft limit for clean shutdown.
- **Offer in-process mode for debugging only** (`max_workers=0` or a `debug` flag). State that `timeout` is not enforced there. Do not silently accept a timeout that cannot be enforced.
- **Document the picklability contract.** Agent, task and output must be picklable and defined at module level. Clients, locks and open connections should be created inside `run`, or the agent should be passed as a factory. Lambdas and notebook-defined classes will fail.
- **Use an explicit status field**, for example `ok | error | timeout | crashed`, separate from `score`, with `score=None` when no grade exists. Run `evaluate` in the child too if graders can hang, and record grader failures separately.
- **Known limits to document:**
  - The clock includes interpreter startup and imports, because it starts at `p.start()`.
  - A subprocess that calls `setsid` itself (for example `start_new_session=True`) escapes `killpg`. Containers or cgroups are the stronger boundary.
  - A killed agent runs no cleanup, so remote work such as in-flight API calls, containers and cloud sandboxes is not cancelled and may still bill.
  - If the parent itself is `SIGKILL`ed, children are orphaned.
  - Windows has no `killpg`, so only the direct child is killed there.
  - After a message becomes readable, `recv()` blocks until all of it arrives. A child stopped mid-send could delay the loop.
- `asyncio` + `TaskGroup` would suit an async-only, trusted, I/O-bound harness with cheaper concurrency, but it cannot offer a _hard_ timeout.

### Gaps

- Windows and macOS behaviour was not tested.
- No memory or CPU limits were tested (`resource.setrlimit` or containers would be the options to examine).

## 2. Crash-safe JSONL logs and resume

### Takeaway

Have one parent process append one complete line per finished trial, then flush and `fsync`. On resume, cut off any partial last line _before_ appending, skip trials by a stable key, and refuse to resume if the config fingerprint differs.

### Cited Findings

- To force data to disk, "first do `f.flush()`, and then do `os.fsync(f.fileno())`". [doc] — [os.fsync](https://docs.python.org/3.13/library/os.html#os.fsync)
- `os.replace` is atomic on success (a POSIX requirement) but may fail across filesystems. [doc] — [os.replace](https://docs.python.org/3.13/library/os.html#os.replace)
- Appending straight after a partial last line merges the new record into the broken line: one line became unparsable and the new record was lost. Truncating to the last `\n` first recovered records 0-2, and the resumed record 3 was then read back correctly. [experiment]
- Cost per 2 KB record: 0.006 ms with flush only, 0.105 ms with `fsync`, on this VM's disk. [experiment]
- `str.splitlines()` splits on U+2028, which JSON may contain unescaped. A 4-line file was read as 7 lines, while splitting the bytes gave 4. [experiment]
- `agent_id=repr(agent)` is not a usable resume key: the default `repr` of a class instance includes its memory address, which changes between runs. [repo] — [harness.py](https://github.com/will-rice/agent-harness-template/blob/main/src/agent_harness/harness.py)

**Repair-then-append pattern used in the experiment**

```python
def load_and_repair(path: Path) -> list[dict]:
    data = path.read_bytes() if path.exists() else b""
    end = data.rfind(b"\n") + 1
    if end != len(data):                      # torn final line
        with path.open("r+b") as f:
            f.truncate(end); f.flush(); os.fsync(f.fileno())
    return [json.loads(line) for line in data[:end].splitlines()]

def append(f: BinaryIO, record: Result) -> None:   # opened "ab", parent only
    f.write(record.model_dump_json().encode() + b"\n")
    f.flush()
    os.fsync(f.fileno())
```

The experiment used `json.dumps`; `model_dump_json()` is the pydantic equivalent for the template and was not itself run.

### Inferences

- **`fsync` per trial is affordable.** Trials take seconds, `fsync` took about 0.1 ms here. Flush alone survives a crash of the Python process; `fsync` is what covers an OS crash or power loss.
- **A bad line in the middle is different from a torn tail.** Only the tail is an expected crash artefact. Raise on any earlier unparsable line rather than skipping it.
- **Run layout:** `runs/<run_id>/config.json` + `results.jsonl`. Write `config.json` once, to a temporary file in the same directory, `fsync`, then `os.replace`.
- **Trial key:** `(agent_name, task_id, trial_index)` with an explicit `agent_name`. Reject duplicate task IDs at startup, since they would collide.
- **What counts as completed:** keys whose status is `ok`. Retrying `error`, `timeout` and `crashed` should be an explicit option, because silently retrying failures until they pass inflates scores. If retries append a second line for a key, define which one counts (last wins) and keep both for audit.
- **Config mismatch:** store a SHA-256 over canonical JSON of the fields that change results (seed, timeout, trial count, agent name and version, task-set hash), and exclude operational ones such as `max_workers` and `debug`. On mismatch, fail with a field-level diff and suggest a new run directory. Also record package version, git commit and Python version for provenance.
- **Schema evolution:** put a `schema_version` in `config.json`.
- **Two concurrent runs on one directory** would interleave repairs and appends. Use a new directory per run by default, or a lock file.

### Gaps

- Real power-loss durability was not tested. `fsync` guarantees also depend on filesystem and hardware, and a newly created file may need its directory synced too.
- SQLite was not evaluated as an alternative.

## 3. Per-trial seeding

### Takeaway

Derive each seed from a SHA-256 of `(base_seed, task_id, trial_index)`. Never use built-in `hash()`, and never draw seeds in scheduling order.

### Cited Findings

- `str` and `bytes` hashes are salted; they are constant within a process but "not predictable between repeated invocations of Python." Randomisation has been on by default since 3.3. [doc] — [object.\_\_hash\_\_](https://docs.python.org/3.13/reference/datamodel.html#object.__hash__)
- `hash('task-1')` gave `6826012564076034717` and `1063447458240899102` in two consecutive interpreters. [experiment]
- The derivation below gave distinct seeds for trials 0 and 1 of one task, and kept `("a", "b1")` and `("ab", "1")` distinct. [experiment]

```python
def derive_seed(base_seed: int, task_id: str, trial: int) -> int:
    payload = json.dumps([base_seed, task_id, trial], separators=(",", ":")).encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:4], "big")
```

### Inferences

- **JSON-encode the parts** rather than concatenating strings, so different tuples cannot produce the same bytes.
- **Seeds do not depend on `max_workers`, task order, or resume**, because nothing is drawn from a shared generator.
- **32 bits** fits common seed parameters. Mask to 31 bits if a target requires a signed 32-bit integer.
- **For paired comparisons, leave the agent name out**, so every agent gets the same seed on the same trial.
- **Pass the seed explicitly and store it in the result.** The current `Agent.run(task)` has no way to receive one. A small trial context (`seed`, `trial_index`, `workdir`) is the natural extension. Seeding global `random` in the child is safe with one process per trial and unsafe with threads.
- **A seed does not make a hosted LLM deterministic.** Describe it as controlling harness-side and task-side randomness; repeated trials are still needed.

### Gaps

- Provider-side `seed` parameter behaviour was not researched.

## 4. uv, packaging and CI

### Takeaway

Move the dev tools into `[dependency-groups] dev`, drop `pydocstyle`, bound `uv_build`, add `py.typed`, and use `setup-uv` pinned by commit SHA. As of 2026-12-24 the current releases are `actions/checkout` v7.0.1 and `astral-sh/setup-uv` v10.4.2, and `setup-uv` has no moving major tag after v7.

### Cited Findings

**Dependencies**

- `pre-commit`, `pydocstyle`, `pytest`, `ruff` and `ty` are in `[project].dependencies`. The built wheel lists all of them as `Requires-Dist`, so anyone installing the package gets them. [repo, experiment] — [pyproject.toml](https://github.com/will-rice/agent-harness-template/blob/main/pyproject.toml)
- Development dependencies "will _not_ be included in the project requirements when published", and use the PEP 735 `[dependency-groups]` table. The `dev` group is synced by default by `uv run` and `uv sync`. [doc] — [uv dependencies](https://docs.astral.sh/uv/concepts/projects/dependencies/#development-dependencies)
- Tested on a scratch copy: after moving the tools to `dev` and removing `pydocstyle`, the wheel required only `pydantic` and `python-dotenv`; `uv sync --locked`, pytest, ruff and ty passed; `--no-default-groups` removed the dev tools. `uv run` commands in the README and hooks need no change. [experiment]
- `pydocstyle` is not called anywhere; ruff's `D` rules are already enabled with the Google convention. The latest `pydocstyle` release is 6.3.0, from 2023-01-17. [repo] — [PyPI](https://pypi.org/project/pydocstyle/)

**Build backend and layout**

- uv's docs use `requires = ["uv_build>=0.14.0,<0.15"]` and say an upper bound "ensures that your package continues to build correctly as new versions are released." The repo has `uv_build>=0.12.18` with no upper bound. [doc, repo] — [uv build backend](https://docs.astral.sh/uv/concepts/build-backend/)
- Current uv is 0.14.0, released 2026-12-17. — [PyPI](https://pypi.org/project/uv/)
- A single root module at `src/<package_name>/__init__.py` is the default. [doc] — [uv build backend](https://docs.astral.sh/uv/concepts/build-backend/#modules)
- `uv init --lib` creates a `src` layout and a `py.typed` marker "to indicate to consumers that types can be read from the library". The `src` layout isolates the library from `python` invocations in the project root. [doc] — [uv init](https://docs.astral.sh/uv/concepts/projects/init/#libraries)
- The repo has the `src` layout but no `py.typed`. An added `py.typed` was included in the wheel with no extra configuration. [repo, experiment]

**Action versions** (from `git ls-remote --tags`, 2026-12-24)

| Action                                                                   | In repo                 | Latest                                   | Commit                                     |
| ------------------------------------------------------------------------ | ----------------------- | ---------------------------------------- | ------------------------------------------ |
| [actions/checkout](https://github.com/actions/checkout/releases)         | `v4`                    | v7.0.1 (`v7` tag exists)                 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| [astral-sh/setup-uv](https://github.com/astral-sh/setup-uv/releases)     | not used (`curl \| sh`) | v10.4.2 (**no** `v8`, `v9` or `v10` tag) | `36300bab3f61b84e19f32b6bd26b7897f3c7e951` |
| [actions/setup-python](https://github.com/actions/setup-python/releases) | `v5`                    | v7.1.0 (`v7` tag exists)                 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| [actions/setup-node](https://github.com/actions/setup-node/releases)     | `v4`                    | v7.2.0 (`v7` tag exists)                 | `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce` |

- `uses: astral-sh/setup-uv@v10` will therefore fail to resolve. Use the full version or, better, the SHA.
- checkout v7.0.0 blocks checking out fork PRs under `pull_request_target` and `workflow_run`. This repo uses `push` and `pull_request`, so it is not affected. [doc] — [checkout changelog](https://github.com/actions/checkout/blob/main/CHANGELOG.md)

**Pinning and caching**

- GitHub's guidance is "Pin actions to a full-length commit SHA", and to use a tag "only if you trust the creator", because a tag can be moved or deleted. [doc] — [GitHub secure use reference](https://docs.github.com/en/actions/reference/security/secure-use)
- uv's guide pins by SHA with a version comment and, "for most users", recommends `version: latest-known` with `require-checksums: true`. The uv version then changes only when the action pin changes. [doc] — [uv GitHub Actions guide](https://docs.astral.sh/uv/guides/integration/github/), [setup-uv version docs](https://github.com/astral-sh/setup-uv/blob/main/docs/advanced-version-configuration.md)
- `enable-cache` defaults to `auto`: on for GitHub-hosted runners except release, tag push, `pull_request_target` and `workflow_run` events. The key already covers `pyproject.toml` and `uv.lock`, so no separate `actions/cache` step is needed. [doc] — [setup-uv README](https://github.com/astral-sh/setup-uv#inputs)
- `setup-uv` must run after `actions/checkout` when it needs repository files, and it does not install project dependencies. [doc, read at v9.0.0] — [setup-uv FAQ](https://github.com/astral-sh/setup-uv#faq)
- `setup-python` is optional. uv can install Python itself; `setup-python` can be about 1 s faster because GitHub caches versions on the runner. [doc] — [setup-uv FAQ](https://github.com/astral-sh/setup-uv#faq)
- Dependabot can update `uv.lock` through `package-ecosystem: "uv"`; uv's docs note some use cases do not work yet. [doc] — [uv Dependabot guide](https://docs.astral.sh/uv/guides/integration/dependabot/)

### Inferences

**Suggested `pyproject.toml` changes**

```toml
dependencies = ["pydantic>=2.13.5", "python-dotenv>=1.2.3"]

[dependency-groups]
dev = ["pre-commit>=4.6.2", "pytest>=9.1.1", "ruff>=0.16.8", "ty>=0.0.83"]

[build-system]
requires = ["uv_build>=0.14.0,<0.15"]
build-backend = "uv_build"
```

The `uv_build` line follows uv's docs and was not built here. Remove `python-dotenv` as well if nothing uses it; no module currently imports it.

**Suggested CI steps** (not run on GitHub)

```yaml
steps:
  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
    with:
      persist-credentials: false
  - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2
    with:
      version: latest-known
      require-checksums: true
      python-version: "3.13"
  - run: uv sync --locked
  # keep setup-node and the prettier install: the prettier hook is still configured
  - run: uv run --locked pre-commit run --all-files
```

- Keep the job name `ci`. The workflow comment says the "Main" ruleset requires that check name, and that a matrix would change it.
- `--locked` makes CI fail when `uv.lock` is out of date. The current `uv run` would update it silently.
- The `curl | sh` install is unpinned and uncached. The `npm install prettier prettier-plugin-toml` step is also unpinned.
- Add Dependabot entries for both `uv` and `github-actions`; SHA pins go stale without an updater.
- The console script is named `run`, which is generic enough to collide in a shared environment. A project-specific name is safer in a template.
- `tests/test_dummy.py` only asserts `True`, so green CI says nothing about the harness. Test timeout, crash, unpicklable output, torn-tail resume, config mismatch and seed stability.
- Renaming takes several manual edits (directory, `name`, `module-name`, isort setting, script path, imports). The README omits `known-first-party`. A short rename script or a CI check for leftover names would reduce mistakes.

### Gaps

- Release notes for setup-uv v8, v9 and v10 were not reachable, so the reason for dropping major tags is unknown and breaking changes were only checked through docs and `action.yml`.
- The proposed workflow has not been executed.

## 5. AGENTS.md / CLAUDE.md for a template

### Takeaway

Evidence does not show that context files raise task success; the most consistent finding is that agents follow them, including when they are stale. Ship a short, hand-written `AGENTS.md` with only the commands and constraints an agent could not infer, and keep it accurate.

### Cited Findings

**Format and tool support**

- AGENTS.md is "a simple, open format for guiding coding agents", with examples covering environment tips, testing and PR instructions. — [agents.md repository](https://github.com/agentsmd/agents.md)
- Claude Code v2.1.277 or later reads `AGENTS.md` directly when there is no `CLAUDE.md` or `CLAUDE.local.md` in the working directory or above. If a `CLAUDE.md` exists, only that is read, unless it imports `AGENTS.md`. In some sessions `AGENTS.md` cannot be read, and the docs recommend importing it from a `CLAUDE.md` there. [doc] — [Claude Code memory docs](https://code.claude.com/docs/en/memory)
- The same docs advise under 200 lines per file, instructions "concrete enough to verify", and note that these files are context, "not enforced configuration". Imports do not reduce context cost. [doc] — [Claude Code memory docs](https://code.claude.com/docs/en/memory)

**Evidence on effectiveness (all preprints or workshop papers)**

| Study                                                             | Setup                                                                  | Result                                                                                                                                                                                                                    |
| ----------------------------------------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Gloaguen et al., v3, Sep 2026](https://arxiv.org/abs/2602.11988) | 4 agent/model pairs; SWE-bench Lite and 138 Python tasks from 12 repos | Developer-written files: +2.4% success (p = 0.21, not significant). LLM-generated: -0.5% and -2% (not significant), with 20-23% higher cost. Developer files beat LLM-generated ones (p = 0.038) but cost up to 19% more. |
| [Lulla et al., Mar 2026](https://arxiv.org/abs/2601.20404)        | Codex only; 124 small PRs from 10 repos, paired                        | Median runtime -28.6%, median output tokens -16.6%. Correctness was not evaluated.                                                                                                                                        |
| [Khatri, Jul 2026](https://arxiv.org/abs/2607.27250)              | Claude Code and Codex; 288 runs, 17 tasks, 3 repos                     | No detectable effect on correctness. Small sample: minimum detectable effect above 30 points.                                                                                                                             |
| [Xu and Wu, Oct 2026](https://arxiv.org/abs/2610.30571)           | Claude Code and Codex; 40 synthetic projects, 320 runs                 | When the file contradicted the code, 90.1% of choices followed the stale file. A user-level sentence giving existing code precedence cut this sharply: 91.4% then followed the code.                                      |

- The efficiency results conflict: Gloaguen et al. report higher cost, Lulla et al. lower runtime and output tokens. They differ in agents, tasks and metrics.
- Gloaguen et al. found that repository overviews did not help agents reach the relevant files sooner, and that instructions are followed: `uv` was used 1.6 times per task when mentioned and under 0.01 times when not. They recommend human-written files containing only requirements not already in the README. — [arXiv 2602.11988](https://arxiv.org/abs/2602.11988)
- With all other documentation removed, LLM-generated files improved success by 2.7% on average. — [arXiv 2602.11988](https://arxiv.org/abs/2602.11988)

### Inferences

- **Include one, but justify it by behaviour, not by success rate.** It is a reliable way to make agents use `uv` and run the right checks. Do not claim in the README that it improves agent performance.
- **Suggested content, roughly 30 lines:**
  - Commands: `uv sync`, `uv run pytest`, `uv run pre-commit run -a`; add packages with `uv add`, dev tools with `uv add --dev`.
  - Invariants the code cannot state clearly: agents and tasks must be picklable; only the parent writes results; never use `hash()` for seeds; never score an infrastructure failure as an agent failure; results files are append-only.
  - After creating a project from the template: what to rename and which sections to rewrite.
- **Leave out** the directory tree, feature list and anything already in the README. The README's own tree is another copy that can go stale.
- **Staleness matters more for a template**, because every derived repo inherits the file. After a rename, `agent_harness` paths in it would be wrong, and the evidence is that agents would still follow them. Avoid paths where possible and include the file in the rename step.
- **One source of truth:** make `AGENTS.md` canonical and add a one-line `CLAUDE.md` containing `@AGENTS.md`, which also covers older Claude Code versions.
- **Enforce hard rules in tooling** (ruff, ty, tests, CI). The context file should point to those checks.

### Gaps

- No study found tests context files in _template_ repositories or in newly created projects.
- The studies are mostly Python and use specific model versions, so results may not carry over to current models.
- About 15 more 2026 papers on instruction files appeared in search and were not read.
