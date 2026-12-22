"""Freeze a read-only view of the current chart; never use display data for export."""
from base64 import b64encode
from io import BytesIO
import json
import struct
from pathlib import Path

import numpy as np

from i18n import tr


def packet(meta, vectors=()):
    info = json.dumps(meta, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    return b"".join((struct.pack("<Q", len(info)), info, bytes(-len(info) % 8), *vectors))


def home_packet(workbench):
    from electrochem_workbench import _display_status
    records = [[Path(r["path"]).name, r["path"], workbench._titles.get(r["method"], "—"),
                _display_status(r["status"])] for r in workbench.records]
    systems = {key: [name, [m[3] for m in methods if m[3]]]
               for key, (name, methods) in workbench._systems.items()}
    return packet(dict(records=records, systems=systems, en=tr("工作台", "Workbench") == "Workbench", title=workbench._titles["home"],
                       methods=workbench._tile_info(), count=len(workbench.records)))


def _plain(text):
    # Canvas has no MathText parser. Map the scientific labels used by the workspaces.
    return (text.replace(r"$\log_{10}\!\left[j/(\mathrm{mA}\,\mathrm{cm}^{-2})\right]$",
                         "log₁₀[j/(mA cm⁻²)]")
            .replace(r"$E_{\mathrm{eq}}$ / $j_0$", "Eeq / j₀")
            .replace("$^{-2}$", "⁻²").replace("$^{-1}$", "⁻¹"))


def _ticks(axis):
    return [[float(t), label.get_text()] for t, label in zip(axis.get_majorticklocs(), axis.get_ticklabels())
            if np.isfinite(t) and label.get_text()]


def chart_packet(canvas, title):
    from matplotlib.collections import LineCollection, PathCollection
    from matplotlib.text import Annotation
    from matplotlib.colors import to_hex
    from matplotlib.lines import Line2D
    from PIL import Image

    canvas.draw()
    axes = [ax for ax in canvas.figure.axes if ax.get_visible()]
    if not axes or len(axes) > 2 or any(
        ax.get_xscale() != "linear" or ax.get_yscale() != "linear"
        or ax.get_xlim() != axes[0].get_xlim() or ax.xaxis_inverted() or ax.yaxis_inverted()
        for ax in axes
    ):
        raise ValueError(tr("该坐标布局请使用原图查看。", "Use the original view for this axis layout."))
    primary = axes[0]
    right = axes[1] if len(axes) == 2 else None
    series, vectors, bands, notes = [], [], [], []
    for index, ax in enumerate(axes):
        legend = ax.get_legend()
        labels = [text.get_text() for text in legend.get_texts()] if legend else []
        line_group = 0
        for text in ax.texts:
            if not text.get_visible():
                continue
            if isinstance(text, Annotation) and text.xycoords == "data":
                x, y = text.xy
                relative = False
            elif text.get_transform() == ax.transAxes:
                x, y = text.get_position()
                relative = True
            else:
                continue
            if np.isfinite([x, y]).all():
                notes.append(dict(x=float(x), y=float(y), axis=index, relative=relative,
                                  align=text.get_ha(), text=text.get_text()))
        for region in ax.patches:
            if region.get_visible() and hasattr(region, "get_width"):
                start = float(region.get_x())
                bands.append([start, start + float(region.get_width()), to_hex(region.get_facecolor(), keep_alpha=True)])
        for artist in sorted([*ax.lines, *ax.collections], key=lambda a: a.get_zorder()):
            if not artist.get_visible():
                continue
            label = _plain(artist.get_label() or "")
            if label.startswith("_"):
                label = ""
            dash = []
            if isinstance(artist, Line2D):
                xy = artist.get_xydata()
                style = artist.get_linestyle()
                width = 0 if style in ("None", "", " ") else float(artist.get_linewidth())
                dash = {"--": [6, 4], ":": [2, 3], "-.": [6, 3, 2, 3]}.get(style, [])
                color = to_hex(artist.get_color())
                marker = artist.get_marker()
                shape = "none" if marker in (None, "None", "", " ") else (
                    "x" if marker in ("x", "+") else "hollow" if artist.get_markerfacecolor() == "none" else "circle")
                radius = float(artist.get_markersize()) / 2
                if not artist.get_transform().contains_branch(ax.transData):
                    # Axes-spanning reference lines may use mixed coordinate systems.
                    xy = ax.transData.inverted().transform(artist.get_transform().transform(xy))
            elif isinstance(artist, LineCollection):
                colors = artist.get_colors()
                widths = artist.get_linewidths()
                patterns = artist.get_linestyles()
                if not label and line_group < len(labels):
                    label = labels[line_group]
                line_group += 1
                for path in artist.get_paths():
                    xy = path.vertices
                    if not len(xy):
                        continue
                    pattern = patterns[0][1] if patterns else None
                    series.append(dict(n=len(xy), label=label,
                                       color=to_hex(colors[0], keep_alpha=True) if len(colors) else "#157978",
                                       width=float(widths[0]) if len(widths) else 1,
                                       dash=list(pattern) if pattern is not None else [],
                                       marker="none", radius=0, axis=index))
                    vectors.extend(np.ascontiguousarray(col, dtype="<f8").tobytes() for col in xy.T)
                    label = ""
                continue
            elif isinstance(artist, PathCollection):
                xy = np.ma.asarray(artist.get_offsets(), dtype=float).filled(np.nan)
                faces = artist.get_facecolors()
                colors = faces if len(faces) else artist.get_edgecolors()
                color = to_hex(colors[0]) if len(colors) else "#157978"
                width = 0
                shape = "circle" if len(faces) else "hollow"
                if artist.get_paths() and len(artist.get_paths()[0].vertices) == 4:
                    shape = "x"
                sizes = artist.get_sizes()
                radius = float(np.sqrt(sizes[0])) / 2 if len(sizes) else 3
            else:
                continue
            if not len(xy):
                continue
            series.append(dict(n=len(xy), label=label, color=color, width=width, dash=dash,
                               marker=shape, radius=radius, axis=index))
            vectors.extend(np.ascontiguousarray(col, dtype="<f8").tobytes() for col in xy.T)
    if not series:
        raise ValueError(tr("请先导入数据并显示曲线。", "Display a curve before opening the interactive view."))
    png = BytesIO()
    Image.fromarray(np.asarray(canvas.buffer_rgba())).save(png, "PNG", compress_level=1)
    w, h = 1120, 650
    outside = sum(bool(s["label"]) for s in series) >= 3
    return packet(dict(
        en=tr("工作台", "Workbench") == "Workbench", title=title, width=w, height=h, box=[88, 36, w-(230 if outside else 88 if right else 38), h-66],
        outside=outside, xlabel=_plain(primary.get_xlabel()), ylabel=_plain(primary.get_ylabel()),
        rightLabel=_plain(right.get_ylabel()) if right else "",
        limits=[*primary.get_xlim(), *primary.get_ylim()], rightLimits=list(right.get_ylim()) if right else None,
        xticks=_ticks(primary.xaxis), yticks=_ticks(primary.yaxis), rightTicks=_ticks(right.yaxis) if right else [],
        series=series, bands=bands, notes=notes, grid=any(l.get_visible() for l in primary.get_ygridlines()),
        reference="data:image/png;base64," + b64encode(png.getvalue()).decode("ascii")), vectors)
