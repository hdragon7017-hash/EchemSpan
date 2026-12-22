"""Suggest reviewable viewing limits for Li|Cu long-cycle CE scatter plots."""

from __future__ import annotations

from i18n import tr

from dataclasses import dataclass
from math import isfinite
from statistics import median

import cycling_native
from long_cycle_ce import Cycle


@dataclass(frozen=True)
class RangeSuggestion:
    cutoff: int
    onset: int | None
    reason: str



def ce_drawing_order(onsets) -> tuple[int, ...]:
    """Return sample indices back-to-front, ordered solely by decline onset.

    Unknown onsets are drawn behind all confirmed onsets; among confirmed
    onsets, the latest is drawn first and the earliest is drawn last. Equal or
    unknown onsets preserve input order. Best-sample and plot-cutoff choices
    do not participate in this display order.
    """
    starts = tuple(onsets)
    return tuple(sorted(range(len(starts)),
                        key=lambda index: (0, 0) if starts[index] is None else (1, -starts[index])))


def suggest_range(cycles: tuple[tuple[int, Cycle], ...], *, best: bool = False) -> RangeSuggestion:
    """Use valid measured values to suggest a view; all records remain available for review."""
    points = [
        (number, cycle.ce_percent) for number, cycle in cycles
        if cycle.ce_percent is not None and isfinite(cycle.ce_percent)
    ]
    return suggest_points(points, best=best)


def suggest_points(points: list[tuple[int, float]], *, best: bool = False) -> RangeSuggestion:
    """Apply the decline and display rules to a percentage-valued series."""
    if not points:
        return RangeSuggestion(0, None, tr('没有可绘制的完整正式循环', 'No complete formal cycles can be plotted'))
    last = points[-1][0]
    # A true zero can be reliable before any stable-window estimate is possible.
    rapid = next(
        ((previous_number, number) for j, (number, ce) in enumerate(points) if ce == 0
         for previous_number, previous in reversed(points[max(0, j - 3):j])
         if number - previous_number <= 3 and previous >= 50),
        None,
    )
    onset = _sustained_onset(points)
    if rapid and (onset is None or rapid[1] < onset):
        preceding, zero = rapid
        first_decline = next(
            (number for number, ce in points if preceding < number <= zero and ce < 50), zero
        )
        onset = first_decline
        if not best:
            return RangeSuggestion(zero, onset, tr("骤降至实测 0%（第 {cycle} 圈）",
                                                   "Rapid drop to measured 0% (cycle {cycle})").format(cycle=zero))
    if best and onset is not None:
        return RangeSuggestion(onset, onset, tr("最佳样品 · 首次持续下降起点（第 {cycle} 圈）",
                                                "Best sample · first sustained decline (cycle {cycle})").format(cycle=onset))
    if onset is None:
        return RangeSuggestion(last, None, tr('未确认持续下降 · 展示至最后一个有效圈', 'No sustained decline confirmed · show through the last valid cycle'))
    if rapid and 0 <= rapid[1] - onset <= 3 and not best:
        return RangeSuggestion(rapid[1], onset, tr("骤降至实测 0%（第 {cycle} 圈）",
                                                   "Rapid drop to measured 0% (cycle {cycle})").format(cycle=rapid[1]))
    after_onset = [(number, ce) for number, ce in points if number >= onset]
    for i, (number, ce) in enumerate(after_onset):
        if ce > 50:
            continue
        # Require a low tail near the crossing, avoiding isolated low values that recover.
        neighbours = [(n, v) for n, v in after_onset[i + 1:i + 5] if n <= number + 6]
        if sum(v <= 55 for _, v in neighbours) >= 2:
            return RangeSuggestion(number, onset, tr("缓降经过 50% · 第 {cycle} 圈实测 {ce:.2f}%",
                                                     "Gradual decline below 50% · cycle {cycle}: {ce:.2f}%").format(cycle=number, ce=ce))
    possible = next((n for n, y in after_onset if y <= 50), None)
    if possible is not None:
        return RangeSuggestion(last, onset, tr("第 {cycle} 圈跌破 50% 待复核 · 展示至最后有效圈",
                                               "Cycle {cycle} below 50%, review needed · show through last valid cycle").format(cycle=possible))
    return RangeSuggestion(last, onset, tr('已出现下降，尚无可信 50% 终点 · 展示至最后有效圈', 'Decline detected, with no reliable 50% crossing · show through the last valid cycle'))


def _sustained_onset(points: list[tuple[int, float]]) -> int | None:
    """Identify a stable reference and the first of three sustained rolling decreases."""
    native = cycling_native.decline(points)
    if native is not None:
        return native or None
    numbers = {number: ce for number, ce in points if 0 <= ce <= 105}
    if len(numbers) < 12:
        return None
    limit = min(points[-1][0], max(24, min(100, points[-1][0] // 3)))
    plateaus = []
    for first in range(1, limit - 7):
        window = [numbers[n] for n in range(first, first + 8) if n in numbers]
        if len(window) < 7:
            continue
        centre = median(window)
        spread = median(abs(y - centre) for y in window)
        if max(window) - min(window) <= 5 and spread <= 1.5:
            plateaus.append((centre, first + 7, spread))
    if not plateaus:
        return None
    baseline, after, deviation = max(plateaus, key=lambda w: (w[0], -w[1]))
    threshold = baseline - max(2.0, 3 * 1.4826 * deviation)
    consecutive: list[int] = []
    starts = sorted({n - offset for n in numbers for offset in range(5)
                     if after < n - offset <= points[-1][0] - 4})
    for first in starts:
        if consecutive and first != consecutive[-1] + 1:
            consecutive.clear()
        values = [numbers[n] for n in range(first, first + 5) if n in numbers]
        if len(values) < 4 or median(values) >= threshold:
            consecutive.clear()
            continue
        consecutive.append(first)
        if len(consecutive) == 3:
            return next(
                (n for n in range(consecutive[0], consecutive[0] + 5) if n in numbers and numbers[n] < threshold),
                consecutive[0],
            )
    return None
