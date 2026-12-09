"""Read the LAND CEX record layout used by the half-cell cycling files."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from struct import Struct

import numpy as np

from i18n import tr


class CexError(ValueError):
    pass


@dataclass(frozen=True)
class CexStep:
    number: int
    program_step: int
    cycle_marker: int
    plating: bool
    current_ma: float
    capacity_mah: np.ndarray
    voltage_v: np.ndarray
    duration_s: float
    issue: str


_HEADER = b"\x10\x11\x09\x88\x01\x00\x04\x00"
_RECORD = np.dtype([("clock", "<u4"), ("voltage", "<i2"), ("current", "<i2"),
                    ("capacity", "<f4"), ("energy", "<f4")])
_CONTROL = Struct("<IIII")
_BLOCK = 0xFFFFAAAA
_BLOCK_END = 0xFFFFBBBB
_CONTROL_TYPES = (0xFFFFCCCC, 0xFFFFCCCD)
_CURRENT_RANGE_MA = {0x05: 1.0, 0x04: 10.0}
_FULL_SCALE = 32256


def _check_scale(points, current_full_scale):
    # Check the capacity counter against elapsed centiseconds and sampled
    # current. Use a median to tolerate startup and end-of-step transitions.
    dt = np.diff(points["clock"].astype(np.int64)) * .01
    current = points["current"].astype(float) * (current_full_scale / _FULL_SCALE)
    delta = np.diff(points["capacity"].astype(float)) * 1000
    expected = np.abs(current[:-1] + current[1:]) * .5 * dt / 3600
    stable = (expected > 1e-7) & (delta > 0)
    if stable.sum() >= 3:
        return .97 <= np.median(delta[stable] / expected[stable]) <= 1.03
    return True


def _active_step(number, mode, program_step, marker, current_full_scale, data, closed, voltage_range=5):
    plating = mode == 2
    capacity = data["capacity"].astype(float) * 1000
    voltage = data["voltage"].astype(float) * (voltage_range / _FULL_SCALE)
    current_counts = data["current"].astype(float)
    current = np.abs(current_counts) * (current_full_scale / _FULL_SCALE)
    time = data["clock"].astype(np.int64)
    issue = ""
    if not closed:
        issue = tr("末工步未记录结束", "Final step has no recorded end")
    if not len(data):
        issue = tr("工步缺少采样记录", "Step has no sampling records")
    elif (not np.isfinite(capacity).all() or np.any(capacity < 0)
          or np.any(np.diff(capacity) < -1e-7) or np.any(np.diff(time) < 0)
          or np.any(np.abs(voltage) > voltage_range * 1.02)
          or np.any(current_counts[:-1] * (-1 if plating else 1) < 0)
          or not _check_scale(data, current_full_scale)):
        issue = tr("工步记录回退或与量程、方向不一致", "Step records reverse or disagree with the range or direction")
    return CexStep(number, program_step, marker, plating,
                   float(np.median(current)) if len(data) else 0.,
                   capacity, voltage, float(time[-1] - time[0]) * .01 if len(data) else 0., issue)


def _cex_units(contents: bytes, records):
    block_end = -1
    for index in np.flatnonzero(records["clock"] >= 0xFFFF0000):
        if index <= block_end:
            continue
        offset = 64 + index * 16
        signature, key, value, state = _CONTROL.unpack_from(contents, offset)
        if signature == _BLOCK:
            size = key >> 16
            end = offset + 16 + size
            if size % 16 or end + 16 > len(contents) or _CONTROL.unpack_from(contents, end) != (_BLOCK_END, key, value, state):
                raise CexError(tr("CEX 配置块不完整。", "CEX configuration block is incomplete."))
            block_end = (end - 64) // 16
            yield index, block_end + 1, None, key, value, state
            continue
        kind = key & 0xFFFF
        if signature not in _CONTROL_TYPES or kind not in (0x22, 0x33, 0x44, 0x88, 0xB1, 0xB2):
            raise CexError(tr("无法识别 CEX 控制记录，位置 {offset}。", "Unsupported CEX control record at byte {offset}.").format(offset=offset))
        yield index, index + 1, kind, key, value, state


def read_cex_steps(path: Path) -> tuple[CexStep, ...]:
    """Decode recorded CC steps and validate the cycle marker beside each step."""
    contents = path.read_bytes()
    if (len(contents) < 80 or len(contents) % 16 or not contents.startswith(_HEADER)
            or contents[24:28] not in (b"\x05\xe0\x0a\xc0", b"\x06\xe0\x0a\xc0")):
        raise CexError(tr("CEX 文件不完整，或为尚未适配的蓝电版本／量程。"
                          "可用蓝电官方软件导出 CSV／XLSX 循环汇总表。",
                          "The CEX file is incomplete or uses an unsupported LAND layout or range. "
                          "You can export a CSV/XLSX cycle summary in LAND software."))
    records = np.frombuffer(contents, dtype=_RECORD, offset=64)
    parts = []
    start = 0
    active = None
    marker = None
    steps = []
    for index, next_index, kind, key, value, state in _cex_units(contents, records):
        if active is not None and index > start:
            parts.append(records[start:index])
        start = next_index
        offset = 64 + index * 16
        if kind == 0x44:
            marker = (state >> 16, state & 0x7FFF, value)
        if kind != 0x22:
            continue
        if active is not None:
            data = np.concatenate(parts) if parts else records[:0]
            steps.append(_active_step(len(steps) + 1, *active, data, True, contents[24]))
            parts.clear()
        active = None
        mode = value & 0xFF
        if mode == 0x70:
            continue
        current_full_scale = _CURRENT_RANGE_MA.get((value >> 8) & 0xFF)
        if mode not in (2, 3) or current_full_scale is None or marker is None or marker[2] != int(mode == 2):
            raise CexError(tr("无法核实 CEX 工步类型、量程或循环标记，位置 {offset}。",
                              "Unsupported CEX step type, current range or cycle marker at byte {offset}.").format(offset=offset))
        active = (mode, marker[1], marker[0], current_full_scale)
        marker = None
    if active is not None:
        parts.append(records[start:])
        steps.append(_active_step(len(steps) + 1, *active, np.concatenate(parts), False, contents[24]))
    if not steps:
        raise CexError(tr("CEX 中没有可识别的恒流充放电工步。", "No supported constant-current steps were found in the CEX file."))
    return tuple(steps)
