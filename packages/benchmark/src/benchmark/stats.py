"""Statistics helpers: bootstrap confidence intervals over items, percentiles, variance."""

from __future__ import annotations

import math
import random
import statistics
from collections.abc import Callable, Sequence

BOOTSTRAP_SAMPLES = 2000
CI_LEVEL = 0.95
SEED = 20240601


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear interpolation between order statistics (the numpy default)."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    low, high = math.floor(pos), math.ceil(pos)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def bootstrap_ci(
    values: Sequence[float],
    statistic: Callable[[Sequence[float]], float | None] = lambda v: sum(v) / len(v),
    *,
    samples: int = BOOTSTRAP_SAMPLES,
    level: float = CI_LEVEL,
    seed: int = SEED,
) -> tuple[float, float] | None:
    """Percentile bootstrap interval of `statistic` over the resampled values. Returns None for
    fewer than two values. The unit of resampling is the caller's choice; the harness resamples
    questions, because repetitions of one question are not independent."""
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    n = len(values)
    stats: list[float] = []
    for _ in range(samples):
        draw = [values[rng.randrange(n)] for _ in range(n)]
        value = statistic(draw)
        if value is not None:
            stats.append(value)
    if not stats:
        return None
    alpha = (1 - level) / 2
    return (percentile(stats, alpha) or 0.0, percentile(stats, 1 - alpha) or 0.0)


def rate_summary(values: Sequence[float | None]) -> dict[str, float | int | list[float] | None]:
    """Mean, sample size and bootstrap interval of a per question score. None values (the metric
    does not apply to the question) are dropped."""
    known = [float(v) for v in values if v is not None]
    if not known:
        return {"value": None, "n": 0, "ci": None}
    ci = bootstrap_ci(known)
    return {
        "value": round(sum(known) / len(known), 4),
        "n": len(known),
        "ci": [round(ci[0], 4), round(ci[1], 4)] if ci else None,
    }


def latency_summary(
    values_ms: Sequence[float], per_question_ms: Sequence[float] | None = None
) -> dict[str, float | int | list[float] | None]:
    """Percentiles over every run. The interval of the median resamples `per_question_ms` (the
    mean latency of each question) when given, because repetitions are not independent."""
    if not values_ms:
        return {"p50": None, "p95": None, "mean": None, "n": 0, "p50_ci": None}
    ci = bootstrap_ci(list(per_question_ms or values_ms), lambda v: percentile(v, 0.5))
    return {
        "p50": round(percentile(values_ms, 0.5) or 0.0, 1),
        "p95": round(percentile(values_ms, 0.95) or 0.0, 1),
        "mean": round(statistics.fmean(values_ms), 1),
        "n": len(values_ms),
        "p50_ci": [round(ci[0], 1), round(ci[1], 1)] if ci else None,
    }


def variance(values: Sequence[float]) -> float | None:
    return statistics.pvariance(values) if len(values) > 1 else None
