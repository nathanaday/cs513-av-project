"""Tables of the scenario library: the named forecasts, the forecasts in the library, their files and rolls."""

from __future__ import annotations

from rich.table import Table

from pyotter import World
from pyotter.core.models.world_road_graph import ConditionForecast, severity_level
from pyotter.modules.driver import ScenarioCatalog, ScenarioFile, ScenarioRoll
from pyotter.modules.world import ForecastSummary, WorldHazardProbability

from .console import table
from .library import SHORT

SECONDS_PER_MINUTE = 60.0


def recipe_table(catalog: ScenarioCatalog) -> Table:
    """The named forecasts in pyotter's `config.yaml`, and how many files of each the library holds."""
    files = catalog.named_files()
    listing = table("forecast", "time", "pedestrians /km/s", "junction ×", "hotspots", "conditions", "library files")
    for name in World.forecast_names():
        recipe = WorldHazardProbability.from_config(name)
        hotspots = ", ".join(f"{junction} ×{factor:g}" for junction, factor in recipe.hotspots)
        listing.add_row(f"[bold]{name}[/bold]", hour_text(recipe.time_of_day_h), f"{recipe.pedestrians_per_km_s:g}",
                        f"{recipe.junction_factor:g}", hotspots or "-", conditions_text(recipe.conditions),
                        str(files.get(name, 0)))
    return listing


def forecast_table(catalog: ScenarioCatalog) -> Table:
    """One row per forecast in the library. Expected starts are per minute across the whole map."""
    listing = table("forecast", "source", "time", "conditions", "events", "junctions", "rolls", "files")
    for forecast in catalog.forecasts:
        summary = forecast.summary
        source = "config.yaml" if summary.name else "custom"
        listing.add_row(f"[bold]{forecast.name}[/bold]", source, hour_text(summary.time_of_day_h),
                        conditions_text(summary.conditions), events_text(summary), junctions_text(summary),
                        str(len(forecast.rolls)), str(len(forecast.files)))
    return listing


def file_table(catalog: ScenarioCatalog) -> Table:
    """One row per file, by forecast and roll. `roll` is how many seconds of hazards the file holds."""
    listing = table("file", "forecast", "seed", "roll", "driver", "planned", "distance", "route",
                    "driver fields unknown here")
    for forecast in catalog.forecasts:
        for roll in forecast.rolls:
            for scenario in roll.files:
                route = scenario.route
                listing.add_row(label(scenario), forecast.name, str(roll.seed), f"{roll.duration_s:g} s",
                                route.mode.value, f"{route.estimated_time_s:.0f} s", f"{route.distance_m:.0f} m",
                                f"{route.origin.segment_id} → {route.destination.segment_id}",
                                ", ".join(scenario.unknown_driver_fields) or "-")
    return listing


def roll_table(roll: ScenarioRoll) -> Table:
    """The drivers of one roll: their routes, and how many rolled events start on each."""
    listing = table("driver", "planned", "distance", "predicted penalty", "events on route", "file")
    for scenario in roll.files:
        route = scenario.route
        listing.add_row(route.mode.value, f"{route.estimated_time_s:.0f} s", f"{route.distance_m:.0f} m",
                        f"{route.predicted_penalty:.2f}", str(len(scenario.events_on_route())), label(scenario))
    return listing


def roll_text(roll: ScenarioRoll) -> str:
    """What a roll produced, in one line."""
    spawns = roll.spawns
    conditions = ", ".join(f"{condition.hazard_id} {condition.severity:.2f} ({condition.level})"
                           for condition in spawns.conditions)
    sun = "no sun"
    if spawns.sun:
        sun = f"sun glare {spawns.sun.strength:.2f}, night loss {spawns.sun.night_loss:.2f}"
    return f"seed {roll.seed}, {roll.duration_s:g} s: {conditions or 'no conditions'}; {sun}; {len(spawns.events)} events"


def label(scenario: ScenarioFile) -> str:
    """The name with the short fingerprint, as the library stores and resolves it."""
    return f"{scenario.name}.{scenario.fingerprint[:SHORT]}"


def hour_text(time_of_day_h: float | None) -> str:
    if time_of_day_h is None:
        return "no sun"
    hours = int(time_of_day_h)
    minutes = round((time_of_day_h - hours) * 60)
    return f"{hours:02d}:{minutes:02d}"


def conditions_text(conditions: tuple[ConditionForecast, ...]) -> str:
    """One line per condition, as `wet_road 70% low ±0.10`."""
    lines = []
    for condition in conditions:
        level = severity_level(condition.severity)
        lines.append(f"{condition.hazard_id} {condition.probability:.0%} {level} ±{condition.variability:.2f}")
    return "\n".join(lines) or "none"


def events_text(summary: ForecastSummary) -> str:
    """One line per event: how many lanes it may start on, and its expected starts per minute."""
    lines = []
    for event in summary.events:
        per_minute = event.starts_per_s * SECONDS_PER_MINUTE
        lines.append(f"{event.hazard_id} on {event.segments} of {summary.segments} lanes, {per_minute:.1f} /min")
    return "\n".join(lines) or "none"


def junctions_text(summary: ForecastSummary) -> str:
    """The junctions where events may start, or how many of the map's junctions those are."""
    junctions = sorted({junction for event in summary.events for junction in event.junction_ids})
    if len(junctions) == summary.junctions:
        return f"all {summary.junctions}"
    return ", ".join(str(junction) for junction in junctions) or "-"
