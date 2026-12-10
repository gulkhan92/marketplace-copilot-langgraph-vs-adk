"""Date range and period helpers."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Compare = Literal["none", "previous_period", "previous_year"]


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def shift_year(value: date, years: int = -1) -> date:
    year = value.year + years
    day = min(value.day, calendar.monthrange(year, value.month)[1])
    return date(year, value.month, day)


def comparison_range(current: DateRange, mode: Compare) -> DateRange | None:
    if mode == "previous_year":
        return DateRange(shift_year(current.start), shift_year(current.end))
    if mode == "previous_period":
        end = current.start - timedelta(days=1)
        return DateRange(end - timedelta(days=current.days - 1), end)
    return None


def auto_grain(current: DateRange) -> Literal["day", "week", "month"]:
    if current.days <= 92:
        return "day"
    if current.days <= 400:
        return "week"
    return "month"


def period_start(value: date, grain: str) -> date:
    if grain == "day":
        return value
    if grain == "week":
        return value - timedelta(days=value.weekday())
    if grain == "month":
        return value.replace(day=1)
    if grain == "quarter":
        return date(value.year, 3 * ((value.month - 1) // 3) + 1, 1)
    if grain == "year":
        return date(value.year, 1, 1)
    raise ValueError(f"unknown grain {grain}")


def next_period(value: date, grain: str) -> date:
    if grain == "day":
        return value + timedelta(days=1)
    if grain == "week":
        return value + timedelta(days=7)
    months = {"month": 1, "quarter": 3, "year": 12}[grain]
    total = value.year * 12 + (value.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def fill_periods(current: DateRange, grain: str) -> list[date]:
    """Every period start from the one containing the range start to the one containing the end."""
    periods: list[date] = []
    cursor = period_start(current.start, grain)
    while cursor <= current.end:
        periods.append(cursor)
        cursor = next_period(cursor, grain)
    return periods


def moving_average(values: list[float | None], window: int) -> list[float | None]:
    """Trailing mean over a full window. Earlier points and windows with gaps are None."""
    result: list[float | None] = []
    for i in range(len(values)):
        chunk = values[max(0, i - window + 1) : i + 1]
        if len(chunk) < window or any(v is None for v in chunk):
            result.append(None)
        else:
            result.append(sum(v for v in chunk if v is not None) / window)
    return result


def delta(current: float | None, previous: float | None) -> tuple[float | None, float | None]:
    if current is None or previous is None:
        return None, None
    change = current - previous
    pct = change / previous if previous else None
    return change, pct
