"""Shared viewport limits for interactive plots and Origin graphs."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class PlotLimits:
    x: tuple[float, float] | None = None
    y: tuple[float, float] | None = None
    right_y: tuple[float, float] | None = None

    def __post_init__(self):
        for bounds in (self.x, self.y, self.right_y):
            if bounds is not None and (len(bounds) != 2 or not all(map(isfinite, bounds)) or bounds[0] >= bounds[1]):
                raise ValueError("Axis bounds must be finite and increasing.")

    def apply_mpl(self, axes):
        if self.x is not None and tuple(axes.get_xlim()) != self.x:
            axes.set_xlim(*self.x)
        if self.y is not None and tuple(axes.get_ylim()) != self.y:
            axes.set_ylim(*self.y)


def origin_axis_range(bounds):
    from matplotlib.ticker import MaxNLocator

    ticks = MaxNLocator(nbins=6).tick_values(*bounds)
    return (*bounds, float(ticks[1] - ticks[0]))


def apply_origin_limits(layer, limits: PlotLimits | None):
    if limits is None:
        return

    for axis, bounds in (("xlim", limits.x), ("ylim", limits.y)):
        if bounds is not None:
            setattr(layer, axis, origin_axis_range(bounds))
