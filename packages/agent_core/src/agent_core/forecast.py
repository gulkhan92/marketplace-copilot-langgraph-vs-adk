"""Deterministic forecasting with statsmodels ETS. The language model, when it is involved,
only chooses the parameters and explains the result."""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from datetime import date

MIN_HISTORY = 12
SEASONAL_MIN = 24


class ForecastError(ValueError):
    """The series is too short or the model could not be fitted."""


@dataclass(frozen=True)
class ForecastRow:
    period: date
    value: float
    lower_80: float
    upper_80: float
    lower_95: float
    upper_95: float


@dataclass(frozen=True)
class ForecastResult:
    model: str
    seasonal_periods: int | None
    rows: list[ForecastRow]


def _add_months(value: date, months: int) -> date:
    total = value.year * 12 + (value.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def forecast_monthly(
    periods: list[date], values: list[float], horizon: int, *, non_negative: bool = True
) -> ForecastResult:
    if len(values) < MIN_HISTORY:
        raise ForecastError(
            f"At least {MIN_HISTORY} complete months are required, found {len(values)}."
        )
    import numpy as np
    import pandas as pd
    from statsmodels.tsa.exponential_smoothing.ets import ETSModel

    index = pd.DatetimeIndex([pd.Timestamp(p) for p in periods], freq="MS")
    series = pd.Series(values, index=index, dtype=float)
    seasonal = 12 if len(values) >= SEASONAL_MIN else None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = ETSModel(
                series,
                error="add",
                trend="add",
                damped_trend=True,
                seasonal="add" if seasonal else None,
                seasonal_periods=seasonal,
            )
            fitted = model.fit(disp=False, maxiter=200)
            prediction = fitted.get_prediction(start=len(series), end=len(series) + horizon - 1)
            wide = prediction.summary_frame(alpha=0.05)
            narrow = prediction.summary_frame(alpha=0.20)
    except Exception as exc:  # statsmodels raises several unrelated error types
        raise ForecastError(f"The model could not be fitted: {type(exc).__name__}.") from exc

    def clip(x: float) -> float:
        x = float(x)
        if not np.isfinite(x):
            raise ForecastError("The model produced a non-finite value.")
        return max(x, 0.0) if non_negative else x

    last = periods[-1]
    rows = [
        ForecastRow(
            period=_add_months(last, i + 1),
            value=clip(wide["mean"].iloc[i]),
            lower_80=clip(narrow["pi_lower"].iloc[i]),
            upper_80=clip(narrow["pi_upper"].iloc[i]),
            lower_95=clip(wide["pi_lower"].iloc[i]),
            upper_95=clip(wide["pi_upper"].iloc[i]),
        )
        for i in range(horizon)
    ]
    name = f"ETS(A,Ad,{'A' if seasonal else 'N'})"
    return ForecastResult(name, seasonal, rows)
