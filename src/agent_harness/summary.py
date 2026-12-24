"""Aggregate results into scores with uncertainty.

Trials of one task are not independent samples of performance, so everything here
is computed per task first and then averaged over tasks.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from math import comb, sqrt
from statistics import fmean, stdev

from pydantic import BaseModel

from agent_harness.result import Result, Status


class Summary(BaseModel):
    """Summary of one agent's results.

    Attributes:
        tasks: Tasks with at least one scored trial.
        unscored_tasks: Tasks with none, which are missing from every metric.
        statuses: Number of trials per status.
        mean_score: Mean over tasks of the mean trial score.
        stderr: Standard error of `mean_score` over tasks. None below two tasks.
            Unreliable with few tasks, and 0 when all tasks score the same.
        k: Number of attempts for the two metrics below.
        pass_at_k: Estimated chance that at least one of k trials passes.
        pass_hat_k: Estimated chance that all k trials pass (pass^k). Both are None
            unless every scored task has at least k scored trials.
    """

    tasks: int
    unscored_tasks: int
    statuses: dict[Status, int]
    mean_score: float | None
    stderr: float | None
    k: int
    pass_at_k: float | None
    pass_hat_k: float | None


class Comparison(BaseModel):
    """Paired comparison of two agents over the tasks both have scores for."""

    tasks: int
    mean_difference: float | None
    stderr: float | None


def summarize(
    results: Iterable[Result], k: int = 1, pass_threshold: float = 1.0
) -> Summary:
    """Summarize one agent's results. A trial passes at `pass_threshold`."""
    if k < 1:
        raise ValueError("k must be at least 1")
    results = list(results)
    scores = _scores_by_task(results)
    means = [fmean(task_scores) for task_scores in scores.values()]
    pass_at_k = pass_hat_k = None
    if scores and all(len(task_scores) >= k for task_scores in scores.values()):
        # Unbiased estimators from tau-bench (arXiv 2406.12045).
        any_pass, all_pass = [], []
        for task_scores in scores.values():
            n = len(task_scores)
            passes = sum(score >= pass_threshold for score in task_scores)
            any_pass.append(1 - comb(n - passes, k) / comb(n, k))
            all_pass.append(comb(passes, k) / comb(n, k))
        pass_at_k, pass_hat_k = fmean(any_pass), fmean(all_pass)
    return Summary(
        tasks=len(scores),
        unscored_tasks=len({result.task_id for result in results}) - len(scores),
        statuses=dict(Counter(result.status for result in results)),
        mean_score=fmean(means) if means else None,
        stderr=_stderr(means),
        k=k,
        pass_at_k=pass_at_k,
        pass_hat_k=pass_hat_k,
    )


def compare(a: Iterable[Result], b: Iterable[Result]) -> Comparison:
    """Compare two agents (a minus b), pairing by task to cancel task difficulty."""
    scores_a, scores_b = _scores_by_task(a), _scores_by_task(b)
    differences = [
        fmean(scores_a[task_id]) - fmean(scores_b[task_id])
        for task_id in scores_a
        if task_id in scores_b
    ]
    return Comparison(
        tasks=len(differences),
        mean_difference=fmean(differences) if differences else None,
        stderr=_stderr(differences),
    )


def _scores_by_task(results: Iterable[Result]) -> dict[str, list[float]]:
    results = list(results)
    if len({result.agent_id for result in results}) > 1:
        raise ValueError("Expected results from a single agent")
    scores = defaultdict(list)
    for result in results:
        if result.score is not None:
            scores[result.task_id].append(result.score)
    return dict(scores)


def _stderr(values: list[float]) -> float | None:
    return stdev(values) / sqrt(len(values)) if len(values) > 1 else None
