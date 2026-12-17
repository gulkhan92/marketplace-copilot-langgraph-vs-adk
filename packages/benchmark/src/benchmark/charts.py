"""Charts as standalone SVG files, written without a plotting library so the report can be
rebuilt anywhere. Colors are a blue and an orange that stay distinct for color-blind readers, every
bar carries its value as text, and the background is opaque so the image reads in a dark page."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from html import escape
from pathlib import Path

COLORS = {"langgraph": "#1F5FBF", "adk": "#D9822B"}
LABELS = {"langgraph": "LangGraph", "adk": "Google ADK"}
INK, GRID, BG = "#1B2430", "#D5DAE1", "#FFFFFF"
FONT = 'font-family="Inter, Helvetica, Arial, sans-serif"'

Point = tuple[float, float | None, float | None]  # value, interval low, interval high


def _svg(width: int, height: int, title: str, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
        f"<title>{escape(title)}</title>"
        f'<rect width="{width}" height="{height}" fill="{BG}"/>'
        f'<text x="16" y="26" {FONT} font-size="15" font-weight="600" fill="{INK}">{escape(title)}</text>'
        f"{body}</svg>\n"
    )


def _legend(series: Sequence[str], x: int, y: int) -> str:
    out = []
    for i, name in enumerate(series):
        out.append(
            f'<rect x="{x + i * 130}" y="{y - 10}" width="12" height="12" fill="{COLORS[name]}"/>'
            f'<text x="{x + i * 130 + 18}" y="{y}" {FONT} font-size="12" fill="{INK}">{LABELS[name]}</text>'
        )
    return "".join(out)


def grouped_bars(
    title: str,
    categories: Sequence[str],
    series: dict[str, Sequence[Point | None]],
    *,
    axis_max: float = 1.0,
    fmt: Callable[[float], str] = lambda v: f"{v * 100:.0f}%",
    ticks: int = 4,
) -> str:
    """Horizontal grouped bars with an optional interval whisker per bar."""
    label_w, right, top = 260, 80, 64
    bar_h, gap, group_gap = 14, 3, 14
    names = list(series)
    group_h = len(names) * (bar_h + gap) + group_gap
    width = 840
    height = top + len(categories) * group_h + 30
    plot_w = width - label_w - right
    scale = plot_w / axis_max if axis_max else 1.0
    body = [_legend(names, 16, 48)]
    for t in range(ticks + 1):
        x = label_w + plot_w * t / ticks
        body.append(
            f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{height - 24}" stroke="{GRID}" stroke-width="1"/>'
            f'<text x="{x:.1f}" y="{height - 8}" {FONT} font-size="11" fill="{INK}" text-anchor="middle">{escape(fmt(axis_max * t / ticks))}</text>'
        )
    for c, category in enumerate(categories):
        y0 = top + c * group_h
        body.append(
            f'<text x="{label_w - 8}" y="{y0 + bar_h + 2}" {FONT} font-size="12" fill="{INK}" text-anchor="end">{escape(category)}</text>'
        )
        for s, name in enumerate(names):
            point = series[name][c]
            y = y0 + s * (bar_h + gap)
            if point is None:
                body.append(
                    f'<text x="{label_w + 4}" y="{y + bar_h - 3}" {FONT} font-size="11" fill="#5B6675">no data</text>'
                )
                continue
            value, lo, hi = point
            w = max(0.0, min(value, axis_max) * scale)
            body.append(
                f'<rect x="{label_w}" y="{y}" width="{w:.1f}" height="{bar_h}" fill="{COLORS[name]}"/>'
            )
            if lo is not None and hi is not None:
                xl, xh = label_w + max(0, lo) * scale, label_w + min(hi, axis_max) * scale
                ym = y + bar_h / 2
                body.append(
                    f'<line x1="{xl:.1f}" y1="{ym}" x2="{xh:.1f}" y2="{ym}" stroke="{INK}" stroke-width="1.5"/>'
                    f'<line x1="{xl:.1f}" y1="{ym - 4}" x2="{xl:.1f}" y2="{ym + 4}" stroke="{INK}" stroke-width="1.5"/>'
                    f'<line x1="{xh:.1f}" y1="{ym - 4}" x2="{xh:.1f}" y2="{ym + 4}" stroke="{INK}" stroke-width="1.5"/>'
                )
            tx = (
                label_w
                + (min(hi, axis_max) if hi is not None else min(value, axis_max)) * scale
                + 6
            )
            body.append(
                f'<text x="{tx:.1f}" y="{y + bar_h - 3}" {FONT} font-size="11" fill="{INK}">{escape(fmt(value))}</text>'
            )
    return _svg(width, height, title, "".join(body))


def radar(
    title: str, labels: Sequence[str], series: dict[str, Sequence[float]], top: int = 5
) -> str:
    width, height, cx, cy, radius = 1040, 660, 520, 340, 200
    n = len(labels)
    body = [_legend(list(series), 16, 48)]

    def point(i: int, value: float) -> tuple[float, float]:
        angle = -math.pi / 2 + 2 * math.pi * i / n
        r = radius * value / top
        return cx + r * math.cos(angle), cy + r * math.sin(angle)

    for ring in range(1, top + 1):
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (point(i, ring) for i in range(n)))
        body.append(f'<polygon points="{pts}" fill="none" stroke="{GRID}" stroke-width="1"/>')
        body.append(
            f'<text x="{cx + 4}" y="{cy - radius * ring / top + 4:.1f}" {FONT} font-size="10" fill="#5B6675">{ring}</text>'
        )
    for i, label in enumerate(labels):
        x, y = point(i, top)
        lx, ly = point(i, top + 0.45)
        anchor = "middle" if abs(lx - cx) < 20 else ("start" if lx > cx else "end")
        body.append(
            f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>'
            f'<text x="{lx:.1f}" y="{ly + 4:.1f}" {FONT} font-size="11" fill="{INK}" text-anchor="{anchor}">{escape(label)}</text>'
        )
    for name, values in series.items():
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (point(i, v) for i, v in enumerate(values)))
        body.append(
            f'<polygon points="{pts}" fill="{COLORS[name]}" fill-opacity="0.18" stroke="{COLORS[name]}" stroke-width="2"/>'
        )
    return _svg(width, height, title, "".join(body))


def write(path: Path, svg: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8")
