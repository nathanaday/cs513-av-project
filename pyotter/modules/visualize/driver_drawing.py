"""The pieces of the driver's figures: one chart of a signal over time, with every run on it."""

from __future__ import annotations

import math
from typing import Iterable

from ...core.utilities.config import CONFIG
from ..driver.close_calls import braking_limit, braking_needed
from ..driver.models.close_call import CloseCall
from ..driver.models.driving_safety_evaluation import DrivingSafetyEvaluation, SafetyRequirement
from ..driver.models.driving_scenario_telemetry import NO_GAP_M, DrivingScenarioTelemetry, Signal, TelemetryEventKind
from .utilities import THEME, series_color, style_chart

KMH_PER_MPS = 3.6


def checked_runs(telemetry: DrivingScenarioTelemetry | Iterable[DrivingScenarioTelemetry]
                 ) -> list[DrivingScenarioTelemetry]:
    """One run or several, as a list.

    Raises:
        ValueError: If there is no run, or a run has no samples.
    """
    runs = [telemetry] if isinstance(telemetry, DrivingScenarioTelemetry) else list(telemetry)
    if not runs or not all(len(run) for run in runs):
        raise ValueError("every run needs at least one sample")
    return runs


def run_name(run: DrivingScenarioTelemetry, index: int) -> str:
    return run.scenario_name or f"run {index + 1}"


def run_facts(run: DrivingScenarioTelemetry, evaluation: DrivingSafetyEvaluation) -> str:
    """One line on how a run went: its driver, outcome, time, distance, and collisions."""
    collisions = "1 collision" if evaluation.collisions == 1 else f"{evaluation.collisions} collisions"
    return (f"{run.route_mode} driver · {evaluation.outcome} · {evaluation.duration_s:.1f} s over "
            f"{evaluation.distance_m:.0f} m · {collisions}")


def verdict_text(evaluation: DrivingSafetyEvaluation) -> str:
    """One line on which safety requirements a run kept, naming the ones it breached."""
    total = len(evaluation.requirements)
    if evaluation.satisfied:
        return f"kept all {total} safety requirements"
    breached = evaluation.breached
    names = ", ".join(result.name for result in breached)
    return f"breached {len(breached)} of {total} safety requirements: {names}"


def panel_figure(pyplot, runs: list[DrivingScenarioTelemetry], panels: list, heading: str):
    """Draw a tall figure of panels stacked over one time axis.

    Args:
        pyplot: matplotlib's pyplot.
        runs: The runs the panels draw.
        panels: One `(title, value label, draw)` per panel, top to bottom.
            `draw` takes the panel's axes.
        heading: The figure's title, which may run over several lines.

    Returns:
        The figure.
    """
    settings = THEME.card
    height = settings.header_in + settings.panel_height_in * len(panels)
    figure, axes_column = pyplot.subplots(len(panels), 1, sharex=True, squeeze=False,
                                          figsize=(settings.width_in, height), dpi=settings.dpi,
                                          facecolor=THEME.surface, layout="constrained")
    column = [row[0] for row in axes_column]
    for axes, (title, label, draw) in zip(column, panels):
        style_time_axes(axes, runs, label)
        draw(axes)
        draw_panel_title(axes, title)
    for axes in column[:-1]:
        axes.set_xlabel("")
    figure.suptitle(heading, x=0.01, ha="left", fontsize=14, color=THEME.ink, linespacing=1.6)
    return figure


def speeds_kmh(run: DrivingScenarioTelemetry) -> list[float]:
    return [speed * KMH_PER_MPS for speed in run.signals[Signal.SPEED_MPS]]


def speed_limits_kmh(run: DrivingScenarioTelemetry) -> list[float]:
    return [limit * KMH_PER_MPS for limit in run.signals[Signal.SPEED_LIMIT_MPS]]


def gaps_m(run: DrivingScenarioTelemetry) -> list[float]:
    """The gap at each sample. A sample with no other road user is NaN, which leaves a break in the line."""
    return [gap if gap < NO_GAP_M else float("nan") for gap in run.signals[Signal.GAP_M]]


def gaps_ahead_m(run: DrivingScenarioTelemetry) -> list[float]:
    """The gap ahead at each sample, NaN when no road user was noticed in the car's path."""
    return [gap if gap < NO_GAP_M else float("nan") for gap in run.signals[Signal.GAP_AHEAD_M]]


def collision_times(run: DrivingScenarioTelemetry) -> list[float]:
    return [event.time_s for event in run.events_of(TelemetryEventKind.COLLISION)]


def time_chart(pyplot, runs: list[DrivingScenarioTelemetry], title: str, label: str):
    """Start a chart over simulation time, wide enough for the longest run.

    Returns:
        The figure and its axes.
    """
    settings = THEME.telemetry
    figure, axes = pyplot.subplots(figsize=(settings.width_in, settings.height_in), dpi=settings.dpi,
                                   facecolor=THEME.surface, layout="constrained")
    style_time_axes(axes, runs, label)
    figure.suptitle(title, x=0.02, ha="left", fontsize=14, color=THEME.ink)
    return figure, axes


def style_time_axes(axes, runs: list[DrivingScenarioTelemetry], label: str) -> None:
    """Give axes the look of a chart over simulation time, wide enough for the longest run."""
    style_chart(axes)
    axes.set_xlim(0.0, max(run.signals[Signal.TIME_S][-1] for run in runs))
    axes.set_xlabel("simulation time (s)", color=THEME.ink_secondary)
    axes.set_ylabel(label, color=THEME.ink_secondary, fontsize=9.5)


def draw_speed(axes, runs: list[DrivingScenarioTelemetry], *, show_plan: bool = False) -> None:
    """Draw each run's speed, and the speed limit along the first run as a dashed line.

    Args:
        show_plan: Whether to add the route's planned speed along the first run, dotted.
    """
    times = runs[0].signals[Signal.TIME_S]
    draw_series(axes, runs, speeds_kmh)
    limits = speed_limits_kmh(runs[0])
    axes.plot(times, limits, color=THEME.ink_muted, linewidth=1.0, linestyle="--", label="speed limit")
    shown = list(limits)
    entries = len(runs) + 1
    if show_plan:
        plan = [speed * KMH_PER_MPS for speed in runs[0].signals[Signal.TARGET_SPEED_MPS]]
        axes.plot(times, plan, color=THEME.ink_secondary, linewidth=1.0, linestyle=":", label="planned speed")
        shown += plan
        entries += 1
    for run in runs:
        shown += speeds_kmh(run)
    fit_values(axes, shown, from_zero=True)
    draw_legend(axes, entries)


def draw_gap(axes, runs: list[DrivingScenarioTelemetry]) -> None:
    """Draw each run's gap to the nearest road user, the first run's minimum gap, and a cross per collision."""
    draw_series(axes, runs, gaps_m)
    min_gap_m = runs[0].driver.safety.min_gap_m
    shown = [min_gap_m]
    for index, run in enumerate(runs):
        shown += gaps_m(run)
        hits = collision_times(run)
        axes.scatter(hits, [0.0] * len(hits), marker="x", s=70, color=series_color(index), linewidths=2.0,
                     zorder=5, clip_on=False)
    fit_values(axes, shown, from_zero=True)
    draw_limit(axes, min_gap_m, f"minimum gap {min_gap_m:g} m")
    draw_legend(axes, len(runs))


def draw_gap_ahead(axes, runs: list[DrivingScenarioTelemetry]) -> None:
    """Draw each run's gap to the nearest noticed road user in its path, the driver's sight, and the minimum gap ahead."""
    draw_series(axes, runs, gaps_ahead_m)
    times = runs[0].signals[Signal.TIME_S]
    sight = runs[0].signals[Signal.DETECTION_RANGE_M]
    axes.plot(times, sight, color=THEME.ink_secondary, linewidth=1.0, linestyle=":", label="driver's sight")
    min_gap_m = runs[0].driver.safety.min_gap_ahead_m
    shown = [min_gap_m] + list(sight)
    for run in runs:
        shown += gaps_ahead_m(run)
    fit_values(axes, shown, from_zero=True)
    draw_limit(axes, min_gap_m, f"minimum gap ahead {min_gap_m:g} m")
    draw_legend(axes, len(runs) + 1)


def draw_controls(axes, run: DrivingScenarioTelemetry) -> None:
    """Draw one run's throttle and brake, each from 0 (released) to 1 (pressed fully)."""
    settings = THEME.card
    times = run.signals[Signal.TIME_S]
    axes.plot(times, run.signals[Signal.THROTTLE], color=settings.throttle_color, linewidth=1.4, label="throttle")
    axes.plot(times, run.signals[Signal.BRAKE], color=settings.brake_color, linewidth=1.4, label="brake")
    axes.set_ylim(-0.04, 1.04)
    draw_legend(axes, 2)


def draw_acceleration(axes, runs: list[DrivingScenarioTelemetry]) -> None:
    """Draw each run's acceleration, the first run's acceleration and comfort limits, and the car's braking limit."""
    draw_series(axes, runs, lambda run: run.signals[Signal.ACCELERATION_MPS2], linewidth=1.2)
    driver = runs[0].driver
    safety = driver.safety
    shown = [safety.max_acceleration_mps2, -driver.max_braking_mps2]
    for run in runs:
        shown += run.signals[Signal.ACCELERATION_MPS2]
    fit_values(axes, shown)
    draw_limit(axes, safety.max_acceleration_mps2, f"acceleration limit {safety.max_acceleration_mps2:g} m/s2")
    draw_limit(axes, -safety.comfort_deceleration_mps2,
               f"comfortable braking {safety.comfort_deceleration_mps2:g} m/s2")
    draw_limit(axes, -driver.max_braking_mps2, f"car's braking limit, dry road {driver.max_braking_mps2:g} m/s2")
    draw_legend(axes, len(runs))


def draw_close_calls(axes, run: DrivingScenarioTelemetry, evaluation: DrivingSafetyEvaluation) -> None:
    """Draw the braking one run needed to avoid touching the road user its driver saw, and mark its close calls.

    The value is cut off at the cap of the braking demand. Each close call is
    shaded over its time, in the color of its level, and named at its start.
    """
    limit_mps2 = braking_limit(run)
    cap_mps2 = CONFIG.driver.evaluation.close_calls.demand_cap * limit_mps2
    comfort_mps2 = run.driver.safety.comfort_deceleration_mps2
    needed = [min(value, cap_mps2) for value in braking_needed(run)]
    axes.plot(run.signals[Signal.TIME_S], needed, color=series_color(0), linewidth=1.4, label="braking needed")
    for call in evaluation.close_calls or ():
        draw_close_call(axes, call, min(call.needed_deceleration_mps2, cap_mps2))
    fit_values(axes, needed + [limit_mps2], from_zero=True)
    draw_limit(axes, comfort_mps2, f"comfortable braking {comfort_mps2:g} m/s2")
    draw_limit(axes, limit_mps2, f"car's braking limit on this road {limit_mps2:.3g} m/s2")
    draw_legend(axes, 1)


def draw_close_call(axes, call: CloseCall, value: float) -> None:
    """Shade one close call over its time and name it at its start, at the braking it needed."""
    colors = THEME.card.close_call_colors
    color = colors.false_alarm if call.false_alarm else getattr(colors, call.level.value)
    name = "false alarm" if call.false_alarm else call.level.value.replace("_", " ")
    axes.axvspan(call.start_s, call.end_s, color=color, alpha=0.25, linewidth=0)
    axes.scatter([call.start_s], [value], s=26, color=color, edgecolors=THEME.surface, linewidths=0.8, zorder=7)
    axes.annotate(f"{name}, {call.kind.replace('_', ' ')}", xy=(call.start_s, value), xytext=(7, 0),
                  textcoords="offset points", color=color, fontsize=9, fontweight="bold", va="center", zorder=7,
                  bbox={"facecolor": THEME.surface, "edgecolor": "none", "pad": 1.0, "alpha": 0.85})


def draw_series(axes, runs: list[DrivingScenarioTelemetry], values_of, *, linewidth: float = 1.8) -> None:
    """Draw one line per run, in the run's color, from the values `values_of` reads off it."""
    for index, run in enumerate(runs):
        axes.plot(run.signals[Signal.TIME_S], values_of(run), color=series_color(index), linewidth=linewidth,
                  label=run_name(run, index))


def draw_limit(axes, value: float, label: str) -> None:
    """Draw a safety limit as a dashed line across the chart, named at its left end."""
    axes.axhline(value, color=THEME.ink_muted, linewidth=1.0, linestyle="--")
    axes.annotate(label, xy=(0.0, value), xycoords=("axes fraction", "data"), xytext=(4, 3),
                  textcoords="offset points", color=THEME.ink_secondary, fontsize=8.5, va="bottom")


def fit_values(axes, values: list[float], *, from_zero: bool = False) -> None:
    """Set the value axis to hold every value given, with a margin, so that no line is cut off."""
    finite = [value for value in values if value == value]
    low = min(finite)
    high = max(finite)
    if from_zero:
        low = min(low, 0.0)
    margin = THEME.telemetry.value_margin * ((high - low) or 1.0)
    axes.set_ylim(low if from_zero and low == 0.0 else low - margin, high + margin)


def requirement_values(requirement: SafetyRequirement, run: DrivingScenarioTelemetry) -> list[float]:
    """The value a requirement compares against its threshold, as the evaluation sees it.

    A gap sample with no road user to measure, or taken while the car stood
    still, reads as the cap in the evaluation and is drawn as NaN.
    """
    from ..driver.driver import Driver

    values = requirement.values(Driver.trace(run))
    if requirement.watched not in (Signal.GAP_M, Signal.GAP_AHEAD_M):
        return values
    cap_m = CONFIG.driver.evaluation.gap_cap_m
    return [value if value < min(cap_m, NO_GAP_M) else float("nan") for value in values]


def draw_requirement(axes, runs: list[DrivingScenarioTelemetry], requirement: SafetyRequirement) -> None:
    """Draw a requirement's value for each run, its threshold, and each run's least margin.

    An arrow runs from the threshold to the value at the moment a run came
    closest to it, or went furthest past it, and carries the margin.
    """
    from ..driver.driver import Driver

    unit = f" {requirement.unit}" if requirement.unit else ""
    shown = [requirement.threshold]
    for index, run in enumerate(runs):
        times = run.signals[Signal.TIME_S]
        values = requirement_values(requirement, run)
        margins = requirement.margins(Driver.trace(run))
        worst = margins.index(min(margins))
        margin = margins[worst]
        measured = values[worst] == values[worst]
        verdict = "kept" if margin >= 0.0 else "breached"
        outcome = f"{verdict}, {margin:+.2f}{unit}" if measured else f"{verdict}, no road user to measure"
        color = series_color(index)
        axes.plot(times, values, color=color, linewidth=1.6, label=f"{run_name(run, index)}: {outcome}")
        shown += values
        if measured:
            draw_margin(axes, times[worst], requirement.threshold, values[worst], margin, color)
    fit_values(axes, shown)
    widen_scale(axes, shown, requirement.limit)
    draw_limit(axes, requirement.threshold, f"threshold {requirement.threshold:.3g}{unit}")
    draw_legend(axes, len(runs))


def draw_margin(axes, time_s: float, threshold: float, value: float, margin: float, color: str) -> None:
    """Draw an arrow from the threshold to a value, with the margin written beside it."""
    axes.annotate("", xy=(time_s, value), xytext=(time_s, threshold), zorder=6,
                  arrowprops={"arrowstyle": "-|>", "color": color, "linewidth": 1.6, "shrinkA": 0, "shrinkB": 0})
    axes.scatter([time_s], [value], s=22, color=color, edgecolors=THEME.surface, linewidths=0.8, zorder=7)
    axes.annotate(f"{margin:+.2f}", xy=(time_s, value), xytext=(7, 0), textcoords="offset points", color=color,
                  fontsize=10, fontweight="bold", va="center", zorder=7,
                  bbox={"facecolor": THEME.surface, "edgecolor": "none", "pad": 1.0, "alpha": 0.85})


def widen_scale(axes, values: list[float], limit: float) -> None:
    """Keep the margin readable when the values range far beyond the limit.

    Such an axis becomes linear near the limit and logarithmic beyond it, so
    that it still holds every value.
    """
    settings = THEME.requirements
    finite = [value for value in values if value == value]
    low = min(finite)
    high = max(finite)
    if limit <= 0.0 or high - low <= settings.wide_range_ratio * limit:
        return
    linear_to = settings.linear_limits * limit
    margin = THEME.telemetry.value_margin
    axes.set_yscale("symlog", linthresh=linear_to)
    # On the linear part a margin is a distance, and on the logarithmic part it is a factor.
    bottom = low - margin * linear_to if low > -linear_to else low * (1.0 + margin)
    top = high * (1.0 + margin) if high > linear_to else high + margin * linear_to
    ticks = [-linear_to, 0.0, limit, linear_to]
    decade = 10.0 ** (math.floor(math.log10(linear_to)) + 1)
    while decade <= top:
        ticks.append(decade)
        decade *= 10.0
    axes.set_yticks([tick for tick in sorted(set(ticks)) if bottom <= tick <= top])
    axes.set_ylim(bottom, top)
    axes.yaxis.set_major_formatter("{x:g}")
    axes.minorticks_off()


def draw_legend(axes, entries: int) -> None:
    axes.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncols=entries, frameon=False, fontsize=9,
                labelcolor=THEME.ink_secondary)


def draw_panel_title(axes, title: str) -> None:
    """Title a panel of a card at its top left, and move its legend to the top right, out of the title's way."""
    axes.set_title(title, loc="left", fontsize=11.5, fontweight="bold", color=THEME.ink, pad=8)
    legend = axes.get_legend()
    if legend is not None:
        legend.set_loc("lower right")
        legend.set_bbox_to_anchor((1.0, 1.0), transform=axes.transAxes)
