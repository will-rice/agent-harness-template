"""Tests for aggregation."""

from itertools import combinations
from statistics import fmean

import pytest

from agent_harness.result import Result, Status
from agent_harness.summary import compare, summarize


def make_results(scores: dict[str, list[float | None]]) -> list[Result]:
    """Build results, using None for infrastructure errors."""
    return [
        Result(
            task_id=task_id,
            agent_id="agent",
            trial=trial,
            score=score,
            status=Status.INFRA_ERROR if score is None else Status.OK,
        )
        for task_id, task_scores in scores.items()
        for trial, score in enumerate(task_scores)
    ]


def test_tasks_are_weighted_equally() -> None:
    """The mean and standard error are over tasks, not pooled trials."""
    summary = summarize(make_results({"a": [1, 1, 1, 1], "b": [0]}))
    assert summary.mean_score == 0.5
    assert summary.stderr == pytest.approx(0.5)


def test_unscored_trials_are_excluded_but_reported() -> None:
    """Infrastructure errors do not lower the score, but they are visible."""
    summary = summarize(make_results({"a": [1, None], "b": [None]}))
    assert (summary.tasks, summary.unscored_tasks) == (1, 1)
    assert summary.mean_score == 1.0
    assert summary.stderr is None
    assert summary.statuses == {Status.OK: 1, Status.INFRA_ERROR: 2}


def test_pass_metrics_match_enumeration() -> None:
    """The estimators equal the average over every choice of k trials."""
    scores: list[float | None] = [1, 1, 1, 0, 0]
    summary = summarize(make_results({"a": scores}), k=2)
    pairs = list(combinations(scores, 2))
    assert summary.pass_at_k == pytest.approx(fmean(any(pair) for pair in pairs))
    assert summary.pass_hat_k == pytest.approx(fmean(all(pair) for pair in pairs))


def test_pass_metrics_need_k_trials() -> None:
    """The metrics are undefined if any task has fewer than k scored trials."""
    summary = summarize(make_results({"a": [1, 1], "b": [1, None]}), k=2)
    assert summary.pass_at_k is None
    assert summary.pass_hat_k is None


def test_empty() -> None:
    """No results give no score rather than 0."""
    assert summarize([]).mean_score is None


def test_compare_pairs_by_task() -> None:
    """A constant improvement on shared tasks has no paired error."""
    a = make_results({"easy": [1.0], "hard": [0.5], "only_a": [0]})
    b = make_results({"easy": [0.75], "hard": [0.25]})
    comparison = compare(a, b)
    assert comparison.tasks == 2
    assert comparison.mean_difference == pytest.approx(0.25)
    assert comparison.stderr == pytest.approx(0)


def test_mixed_agents_are_rejected() -> None:
    """Pooling two agents by mistake is an error."""
    results = make_results({"a": [1, 0]})
    results[1].agent_id = "other"
    with pytest.raises(ValueError, match="single agent"):
        summarize(results)
