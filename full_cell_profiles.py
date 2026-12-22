"""Representative full-cell charge and discharge branches and Origin export."""
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from cycle_profiles import VoltageBranch, _IndexedBranches, _branch, _select_cycles
from cycle_profiles_origin import DEFAULT_TEMPLATE, profile_color
from full_cell import FullCycle, capacity_window, formal_full_cycles, full_points
from full_cell_plot import FULL_CELL_TEXT_PT, SamplePlot, _label, _set_tick_typography
from i18n import tr
from origin_output import origin_session, publish_origin_pair
from origin_plot_style import set_frame_width, set_line_width
from land_cex import read_cex_steps
from long_cycle_ce import CEError
from long_cycle_ce_origin import _safe_label
from plot_limits import apply_origin_limits

_RATE_COLORS = ("#0072b2", "#d55e00", "#009e73", "#cc79a7", "#956700", "#332288", "#7b4428")


@dataclass(frozen=True)
class FullProfile:
    number: int
    cycle: FullCycle
    charge: VoltageBranch
    discharge: VoltageBranch


@dataclass(frozen=True)
class FullProfiles:
    sample: SamplePlot
    curves: tuple[FullProfile, ...]
    omitted: tuple[int, ...]
    rate: bool


def profile_label(number, cycle, rate):
    current = cycle.current_ma
    return f"Cycle {number} ({current:.3g} mA)" if rate and current else f"Cycle {number}"


def full_profile_color(index: int, rate: bool) -> str:
    return _RATE_COLORS[index % len(_RATE_COLORS)] if rate else profile_color(index)


def _complete(cycle):
    return (cycle.charge_step is not None and cycle.discharge_step is not None
            and cycle.charge_mah is not None and cycle.charge_mah > 0
            and cycle.discharge_mah is not None)


def choose_profiles(sample: SamplePlot, *, rate: bool, manual=None):
    formal = formal_full_cycles(sample.data, sample.formation)
    by_number = dict(formal)
    if manual is not None:
        if not manual or any(number not in by_number for number in manual):
            raise CEError(tr("指定圈号不在正式循环记录内。", "A selected cycle is outside the formal records."))
        return tuple((n, by_number[n]) for n in sorted(set(manual)))
    if rate:
        return tuple(next(block) for _, block in groupby(formal, key=lambda pair: pair[1].program_step))
    available = tuple(n for n, cycle in formal if _complete(cycle))
    if not available or available[0] != 1:
        raise CEError(tr("正式首圈没有完整充放电记录，请手动选择可用圈。",
                         "The first formal cycle is incomplete. Select a recorded complete cycle manually."))
    onset = capacity_window(full_points(sample.data, sample.formation, sample.mass_mg)).onset
    target = min(onset or available[-1], sample.cutoff or available[-1])
    endpoint = min((n for n in available if sample.cutoff is None or n <= sample.cutoff),
                   key=lambda n: (abs(n - target), n))
    return tuple((n, by_number[n]) for n in _select_cycles(available, endpoint))


def read_full_profiles(sample: SamplePlot, *, rate: bool, manual=None) -> FullProfiles:
    chosen = choose_profiles(sample, rate=rate, manual=manual)
    if sample.data.source.suffix.lower() == ".cex":
        by_step = {step.number: step for step in read_cex_steps(sample.data.source)}

        def read_branch(number, discharge):
            step = by_step[number]
            if step.issue or step.plating != discharge or len(step.capacity_mah) < 2:
                raise CEError(str(step.issue))
            return VoltageBranch(number, tuple(step.capacity_mah), tuple(step.voltage_v))
    else:
        from ndax_cache import records

        snapshot = records(sample.data.source, sample.data.source_revision)
        if snapshot.native_steps:
            read_branch = _IndexedBranches(snapshot).read
        else:
            frame = snapshot.frame()
            groups = snapshot.step_index()

            def read_branch(number, discharge):
                rows = frame.iloc[groups.get(number, [])]
                column = "Discharge_Capacity(mAh)" if discharge else "Charge_Capacity(mAh)"
                return _branch(rows, number, column)

    curves, omitted = [], []
    for number, cycle in chosen:
        if not _complete(cycle):
            omitted.append(number)
            continue
        try:
            curves.append(FullProfile(number, cycle, read_branch(cycle.charge_step, False),
                                      read_branch(cycle.discharge_step, True)))
        except (CEError, KeyError):
            omitted.append(number)
    if not curves:
        skipped = ", ".join(map(str, omitted))
        raise CEError(tr("所选循环缺少完整的逐点充放电记录。{cycles}",
                         "Selected cycles lack complete point-by-point branches. {cycles}").format(cycles=skipped))
    return FullProfiles(sample, tuple(curves), tuple(omitted), rate)


def specific_capacity(branch: VoltageBranch, mass_mg: float):
    values = np.asarray(branch.capacity_mah, dtype=float)
    return (values - values[0]) * (1000 / mass_mg)


def export_full_profiles(destination: Path, result: FullProfiles, limits=None, *, overwrite=False):
    import originpro as op
    from aurbach_ce import _render_thesis_preview
    from tafel_origin_export import _axis_limits

    project = destination.resolve()
    png = project.with_suffix(".png")
    if (project.suffix.lower() != ".opju" or not project.parent.is_dir()
            or (not overwrite and (project.exists() or png.exists()))):
        raise CEError(tr("请选择有效的 OPJU 路径。", "Choose a valid OPJU path."))
    with TemporaryDirectory(prefix=".full-profiles-", dir=project.parent) as temp:
        staged = Path(temp) / project.name
        svg = Path(temp) / "profiles.svg"
        preview = staged.with_suffix(".png")
        with origin_session(op, CEError):
            op.new()
            sheet = op.new_sheet("w", lname="Full Cell Voltage Profiles")
            sheet.name = "Profiles"
            audit = sheet.get_book().add_sheet("CycleAudit")
            for col, (label, values) in enumerate((
                ("Source", [str(result.sample.data.source)]),
                ("Active mass (mg)", [result.sample.mass_mg]),
                ("Formation cycles", [result.sample.formation]),
                ("Formal cycle", [c.number for c in result.curves]),
                ("Instrument cycle", [c.cycle.instrument_cycle for c in result.curves]),
                ("Current (mA)", [c.cycle.current_ma or "" for c in result.curves]),
                ("Charge step", [c.charge.step_number for c in result.curves]),
                ("Discharge step", [c.discharge.step_number for c in result.curves]),
                ("Skipped cycle", list(result.omitted)),
            )):
                audit.from_list(col, values, lname=label)
            graph = op.new_graph(template=str(DEFAULT_TEMPLATE))
            graph.name = "FullRateProfiles" if result.rate else "FullCycleProfiles"
            layer = graph[0]
            xmax, ymin, ymax = 0., float("inf"), float("-inf")
            legend = []
            for index, curve in enumerate(result.curves):
                label = profile_label(curve.number, curve.cycle, result.rate)
                legend.append(rf"\l({index * 2 + 1})\b( {label})")
                for side, (kind, branch) in enumerate((("Charge", curve.charge), ("Discharge", curve.discharge))):
                    x = specific_capacity(branch, result.sample.mass_mg)
                    y = branch.voltage_v
                    xmax, ymin, ymax = max(xmax, max(x)), min(ymin, min(y)), max(ymax, max(y))
                    col = 4 * index + 2 * side
                    sheet.from_list(col, x.tolist(), lname=f"{label} {kind} specific capacity", units="mAh/g", axis="X")
                    sheet.from_list(col + 1, list(y), lname=f"{label} {kind} voltage", units="V", axis="Y")
                    plot = layer.add_plot(sheet, colx=col, coly=col+1, type="l")
                    if not plot:
                        raise CEError(tr("Origin 未能添加曲线。", "Origin could not add a curve."))
                    plot.color = full_profile_color(index, result.rate)
                    set_line_width(layer, index * 2 + side + 1)
            graph.activate()
            set_frame_width(layer)
            layer.xlim = _axis_limits(0, xmax * 1.05)
            layer.ylim = _axis_limits(ymin, ymax, divisions=6)
            apply_origin_limits(layer, limits)
            _label(layer, "XB", r"\b(Specific capacity (mAh g\+(-1)))")
            _label(layer, "YL", r"\b(Voltage (V))")
            _label(layer, "Legend", "\r\n".join(legend))
            _label(layer, "Text1", rf"\b({_safe_label(result.sample.name)})")
            loading = result.sample.loading
            current = result.curves[0].cycle.current_ma
            notes = []
            if current and not result.rate:
                notes.append(rf"\b({current:.3g} mA)")
            if loading is not None:
                notes.append(rf"\b({loading:g} mg cm\+(-2))")
            _label(layer, "Text", "\r\n".join(notes))
            xlow, xhigh, _ = layer.xlim
            ylow, yhigh, _ = layer.ylim
            xmargin = xlow + .05 * (xhigh - xlow)
            legend_left = xhigh + .04 * (xhigh - xlow) if result.rate else xmargin
            yspan = yhigh - ylow
            note_bottom = ylow + .045 * yspan
            layer.lt_exec(
                f"Legend.fsize={FULL_CELL_TEXT_PT}; Legend.x={legend_left}+Legend.dx/2; "
                f"Legend.y={yhigh-.045*yspan}-Legend.dy/2; "
                f"Text1.fsize={FULL_CELL_TEXT_PT}; Text1.x={xmargin}+Text1.dx/2;"
            )
            sample_bottom = str(note_bottom)
            if notes:
                layer.lt_exec(f"Text.fsize={FULL_CELL_TEXT_PT}; Text.x={xmargin}+Text.dx/2; "
                              f"Text.y={note_bottom}+Text.dy/2;")
                sample_bottom = f"{note_bottom + .02*yspan}+Text.dy"
            layer.lt_exec(f"Text1.y={sample_bottom}+Text1.dy/2;")
            _set_tick_typography(layer)
            if result.rate:
                # Expand the page around the external legend while preserving the plot height and limits.
                layer.lt_exec("page -fit -u -m 0.04 -d 2;")
            name = graph.name
            if not op.save(str(staged)) or not op.open(str(staged), readonly=True):
                raise CEError(tr("Origin 工程保存或重开失败。", "Origin could not save or reopen its project."))
            graph = op.find_graph(name)
            graph.activate()
            if not graph.save_fig(str(svg), width=1600):
                raise CEError(tr("Origin 导出失败。", "Origin export failed."))
        _render_thesis_preview(svg, preview)
        publish_origin_pair(staged, preview, project, png, overwrite=overwrite)
    return project, png
