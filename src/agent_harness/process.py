"""Run a function in a process that can be killed at a deadline.

Threads and coroutines cannot be forcibly stopped, so a hard timeout needs a
process. This is not a security sandbox: use containers for untrusted agents.
"""

import multiprocessing as mp
import os
import pickle
import signal
import threading
import time
import traceback
from collections.abc import Callable
from multiprocessing.connection import Connection
from multiprocessing.context import SpawnProcess
from typing import Literal, NamedTuple

from agent_harness.agent import InfraError

POLL_INTERVAL = 0.1


class Outcome(NamedTuple):
    """How a call ended, with its return value or an error description."""

    kind: Literal["ok", "error", "infra", "timeout", "crashed"]
    value: object = None
    error: str | None = None
    duration_s: float | None = None


def call_in_process(
    fn: Callable[..., object],
    args: tuple[object, ...],
    timeout: float,
    stop: threading.Event,
) -> Outcome:
    """Call `fn(*args)` in a fresh process, killing it after `timeout` seconds.

    The clock starts once the child has imported everything it needs. Startup has
    its own allowance of `timeout` seconds. Setting `stop` kills the child early.
    """
    context = mp.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_child, args=(sender, pickle.dumps((fn, args))))
    try:
        process.start()
        sender.close()  # Otherwise a dead child would never give us EOFError.
        startup = _receive(receiver, process, timeout, stop)
        if startup.kind != "ok":
            return Outcome("infra", error=f"Trial process failed to start: {startup}")
        started = time.monotonic()
        outcome = _receive(receiver, process, timeout, stop)
        return outcome._replace(duration_s=time.monotonic() - started)
    finally:
        _kill(process)
        receiver.close()


def _receive(
    receiver: Connection, process: SpawnProcess, timeout: float, stop: threading.Event
) -> Outcome:
    """Wait for the child's next message."""
    deadline = time.monotonic() + timeout
    while not receiver.poll(max(0, min(POLL_INTERVAL, deadline - time.monotonic()))):
        if stop.is_set():
            return Outcome("infra", error="Run interrupted")
        if time.monotonic() >= deadline:
            return Outcome("timeout", error=f"Exceeded {timeout} seconds")
    try:
        return Outcome(*receiver.recv())
    except EOFError:
        process.join(1)  # The pipe can close slightly before the process exits.
        return Outcome("crashed", error=f"Process exited with {process.exitcode}")
    except Exception:
        return Outcome("error", error=traceback.format_exc())


def _child(sender: Connection, payload: bytes) -> None:
    """Report readiness, then the outcome of the call."""
    if os.name == "posix":
        os.setsid()  # Own process group, so subprocesses are killed as well.
    try:
        fn, args = pickle.loads(payload)
    except BaseException:
        sender.send(("infra", None, traceback.format_exc()))
        return
    sender.send(("ok",))
    try:
        message = ("ok", fn(*args))
    except InfraError:
        message = ("infra", None, traceback.format_exc())
    except BaseException:
        message = ("error", None, traceback.format_exc())
    try:
        sender.send(message)
    except Exception:  # The return value cannot be pickled.
        sender.send(("error", None, traceback.format_exc()))


def _kill(process: SpawnProcess) -> None:
    """Kill the process and its group, then reap it."""
    if process.pid is None:
        return
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    process.kill()
    process.join()
