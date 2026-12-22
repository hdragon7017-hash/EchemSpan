"""Paired constant-current plateaus and screening of polarization changes."""
from dataclasses import dataclass
from itertools import groupby
from math import isclose

import numpy as np


@dataclass(frozen=True)
class HalfStep:
    start: int
    end: int
    direction: int
    program_step: int | None
    current_ma: float | None
    closed: bool


@dataclass(frozen=True)
class PolarizationCycle:
    number: int
    stage: int
    time_h: float
    current_ma: float | None
    first_mv: float
    reverse_mv: float

    @property
    def polarization_mv(self):
        return abs(self.first_mv - self.reverse_mv) / 2


def analyze_steps(steps, valid_indices, hours, voltage_mv):
    if not steps:
        return (), 0
    bounds = np.searchsorted(valid_indices, [(s.start, s.end) for s in steps])
    direction = steps[0].direction
    cycles = []
    previous_key = None
    stage_current = None
    stage = number = skipped = 0
    groups = []
    for step, (lo, hi) in zip(steps, bounds):
        if step.direction == direction or not groups:
            groups.append([])
        groups[-1].append((step, lo, hi))
    for group in groups:
        number += 1
        if len(group) != 2 or group[0][0].direction != direction or not all(s.closed for s, _, _ in group):
            skipped += 1
            continue
        current_a, current_b = (item[0].current_ma for item in group)
        if current_a and current_b and not isclose(current_a, current_b, rel_tol=.10):
            skipped += 1
            continue
        plateaus = []
        for _, lo, hi in group:
            time = hours[lo:hi]
            if len(time) < 3 or time[-1] <= time[0]:
                break
            span = time[-1] - time[0]
            center = (time >= time[0] + .25 * span) & (time <= time[0] + .75 * span)
            if center.sum() < 3:
                break
            plateaus.append(float(np.median(voltage_mv[lo:hi][center])))
        if len(plateaus) != 2:
            skipped += 1
            continue
        current = (current_a + current_b) / 2 if current_a and current_b else None
        key = tuple(item[0].program_step for item in group)
        same_program = previous_key is not None and all(
            a == b or a is None or b is None for a, b in zip(previous_key, key)
        )
        same_current = current is None or stage_current is None or isclose(current, stage_current, rel_tol=.10)
        if not same_program or not same_current:
            stage += 1
            previous_key = key
            stage_current = current
        else:
            previous_key = tuple(a if a is not None else b for a, b in zip(previous_key, key))
            if stage_current is None:
                stage_current = current
        cycles.append(PolarizationCycle(number, stage, float(hours[group[0][1]]), current, *plateaus))
    return tuple(cycles), skipped


def polarization_results(cycles):
    """Return stage summaries and the first persistent change in each direction."""
    stages, alerts = [], []
    for stage, entries in groupby(cycles, key=lambda cycle: cycle.stage):
        block = list(entries)
        values = [cycle.polarization_mv for cycle in block]
        currents = [cycle.current_ma for cycle in block if cycle.current_ma is not None]
        stages.append((stage, block[0].number, block[-1].number, len(block),
                       float(np.median(currents)) if currents else None,
                       float(np.mean(values)), float(np.median(values))))
        if len(block) < 8 or block[4].number - block[0].number != 4:
            continue
        reference = float(np.median(values[:5]))
        if reference < 1:
            continue
        for label, threshold, high in (("Low", reference * .25, False), ("High", reference * 2, True)):
            for index in range(5, len(block) - 2):
                window = block[index:index + 3]
                if window[-1].number - window[0].number == 2 and all(
                    value >= threshold if high else value <= threshold for value in values[index:index + 3]
                ):
                    alerts.append((stage, window[0].number, window[0].time_h, label, reference, values[index]))
                    break
    return tuple(stages), tuple(sorted(alerts, key=lambda row: row[1]))
