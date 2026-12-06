"""What the lab prints about files: one summary per file type, and the tables of the scenario catalog."""

from __future__ import annotations

from rich.table import Table

from pyotter import World
from pyotter.core.models.world_road_graph import ConditionForecast, severity_level
from pyotter.core import WorldRoadGraph
from pyotter.modules.driver import DrivingSafetyEvaluation, DrivingScenarioTelemetry, ScenarioCatalog, ScenarioFile, ScenarioRoll
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.world import ForecastSummary, WorldHazardProbability, WorldHazardSpawns

from .console import table

SECONDS_PER_MINUTE = 60.0


def facts() -> Table:
    """A two-column table of labels and values, without a header."""
    grid = table("", "")
    grid.show_header = False
    return grid


def forecast_facts(graph: WorldRoadGraph) -> Table:
    """What a forecast says could happen."""
    summary = ForecastSummary.of(graph)
    grid = facts()
    grid.add_row("[dim]forecast[/dim]", f"[bold]{summary.name or 'custom'}[/bold]")
    grid.add_row("[dim]map[/dim]", f"{summary.map_name}, {summary.segments} lanes, {summary.junctions} junctions")
    grid.add_row("[dim]time of day[/dim]", hour_text(summary.time_of_day_h))
    grid.add_row("[dim]conditions[/dim]", conditions_text(summary.conditions))
    grid.add_row("[dim]events[/dim]", events_text(summary))
    grid.add_row("[dim]traffic[/dim]", traffic_text(summary))
    return grid


def spawns_facts(spawns: WorldHazardSpawns, forecast: str) -> Table:
    """What one roll made happen. `forecast` names the forecast it was rolled from."""
    walkers = spawns.events_of("pedestrian")
    runners = spawns.events_of("red_light_runner")
    waiting = [event for event in walkers if event.motion is not None and event.motion.trigger_m is not None]
    events = f"{len(walkers)} pedestrians, {len(waiting)} of them wait for the car"
    if runners:
        events += f"\n{len(runners)} red-light runners"
    traffic = "none"
    if spawns.traffic:
        traffic = f"{len(spawns.traffic)} cars, {spawns.traffic_level:.2f} of the forecast density"
    conditions = ", ".join(f"{condition.hazard_id} {condition.severity:.2f} ({condition.level})"
                           for condition in spawns.conditions)
    sun = "no sun"
    if spawns.sun:
        sun = f"glare {spawns.sun.strength:.2f}, night loss {spawns.sun.night_loss:.2f}"
    grid = facts()
    grid.add_row("[dim]seed[/dim]", f"[bold]{spawns.seed}[/bold]")
    grid.add_row("[dim]duration[/dim]", f"{spawns.duration_s:g} s")
    grid.add_row("[dim]conditions[/dim]", conditions or "none")
    grid.add_row("[dim]sun[/dim]", sun)
    grid.add_row("[dim]events[/dim]", events)
    grid.add_row("[dim]traffic[/dim]", traffic)
    grid.add_row("[dim]parked cars[/dim]", str(len(spawns.parked)))
    grid.add_row("[dim]rolled from[/dim]", forecast)
    return grid


def route_facts(route: PlannerComputedWaypoints, forecast: str) -> Table:
    """Where a route goes and how fast. `forecast` names the forecast it was planned from."""
    speeds = [step.target_speed_kmh for step in route.steps]
    grid = facts()
    grid.add_row("[dim]driver[/dim]", f"[bold]{route.mode.value}[/bold], risk scale {route.risk_scale:g}")
    grid.add_row("[dim]trip[/dim]", f"{route.origin.segment_id} → {route.destination.segment_id}")
    grid.add_row("[dim]length[/dim]", f"{route.distance_m:.0f} m in {len(route.steps)} lanes")
    grid.add_row("[dim]planned time[/dim]", f"{route.estimated_time_s:.0f} s")
    grid.add_row("[dim]speeds[/dim]", f"{min(speeds):g} to {max(speeds):g} km/h" if speeds else "no steps")
    grid.add_row("[dim]predicted penalty[/dim]", f"{route.predicted_penalty:.2f}")
    grid.add_row("[dim]planned from[/dim]", forecast)
    return grid


def scenario_facts(scenario: ScenarioFile) -> Table:
    """The files a scenario names, and what they hold in short."""
    manifest = scenario.manifest
    spawns, route = scenario.spawns, scenario.route
    grid = facts()
    grid.add_row("[dim]scenario[/dim]", f"[bold]{scenario.name}[/bold]")
    grid.add_row("[dim]forecast[/dim]", f"{manifest.forecast.label}  ({ForecastSummary.of(scenario.graph).name or 'custom'})")
    grid.add_row("[dim]spawns[/dim]", f"{manifest.spawns.label}  (seed {spawns.seed}, {len(spawns.events)} events)")
    grid.add_row("[dim]route[/dim]", f"{manifest.route.label}  ({route.mode.value}, about {route.estimated_time_s:.0f} s)")
    grid.add_row("[dim]tick[/dim]", f"{manifest.delta_s:g} s")
    if scenario.unknown_driver_fields:
        grid.add_row("[dim]driver[/dim]", f"[yellow]fields this pyotter does not know: "
                                          f"{', '.join(scenario.unknown_driver_fields)}[/yellow]")
    return grid


def run_facts(telemetry: DrivingScenarioTelemetry, evaluation: DrivingSafetyEvaluation) -> Table:
    """How a run went, and whether it kept the safety requirements."""
    verdict = "[green]kept all[/green]"
    if not evaluation.satisfied:
        verdict = "[red]breached " + ", ".join(result.name for result in evaluation.breached) + "[/red]"
    closest = evaluation.closest
    grid = facts()
    grid.add_row("[dim]scenario[/dim]", f"[bold]{telemetry.scenario_name}[/bold]")
    grid.add_row("[dim]driver[/dim]", telemetry.route_mode)
    grid.add_row("[dim]outcome[/dim]", str(evaluation.outcome))
    grid.add_row("[dim]time[/dim]", f"{evaluation.duration_s:.1f} s over {evaluation.distance_m:.0f} m")
    grid.add_row("[dim]collisions[/dim]", str(evaluation.collisions))
    grid.add_row("[dim]verdict[/dim]", verdict)
    grid.add_row("[dim]closest call[/dim]", f"{closest.name} {closest.margin_ratio:+.0%}")
    return grid


def recipe_table(catalog: ScenarioCatalog | None = None) -> Table:
    """The named forecasts in pyotter's `config.yaml`, and how many scenarios of each a catalog holds."""
    files = catalog.named_files() if catalog is not None else {}
    listing = table("forecast", "time", "pedestrians /km/s", "junction ×", "hotspots", "conditions",
                    "traffic /km", "red-light runs /junction/s", "scenarios")
    for name in World.forecast_names():
        recipe = WorldHazardProbability.from_config(name)
        listing.add_row(f"[bold]{name}[/bold]", hour_text(recipe.time_of_day_h), f"{recipe.pedestrians_per_km_s:g}",
                        f"{recipe.junction_factor:g}", factors_text(recipe.hotspots) or "-",
                        conditions_text(recipe.conditions),
                        rate_text(recipe.traffic_per_km, recipe.traffic_hotspots),
                        rate_text(recipe.red_light_runs_per_junction_s, recipe.runner_hotspots),
                        str(files.get(name, 0)))
    return listing


def planned_text(route, road: str, slowed: int = 0) -> str:
    """A planned route in a line: its road, time and predicted penalty, and how many lanes it slows on."""
    text = f"{road}, {route.estimated_time_s:.0f} s, penalty {route.predicted_penalty:.1f}"
    return f"{text}, slower on {slowed}" if slowed else text


def factors_text(factors: tuple[tuple[int, float], ...]) -> str:
    """Junction factors, as `189 ×3, 841 ×2`."""
    return ", ".join(f"{junction} ×{factor:g}" for junction, factor in factors)


def rate_text(rate: float, hotspots: tuple[tuple[int, float], ...]) -> str:
    """A rate and the junctions that multiply it, or a dash for none."""
    if not rate:
        return "-"
    busy = factors_text(hotspots)
    return f"{rate:g}\n{busy}" if busy else f"{rate:g}"


def forecast_table(catalog: ScenarioCatalog) -> Table:
    """One row per forecast in the library. Expected starts are per minute across the whole map."""
    listing = table("forecast", "source", "time", "conditions", "events", "junctions", "traffic", "rolls", "files")
    for forecast in catalog.forecasts:
        summary = forecast.summary
        source = "config.yaml" if summary.name else "custom"
        listing.add_row(f"[bold]{forecast.name}[/bold]", source, hour_text(summary.time_of_day_h),
                        conditions_text(summary.conditions), events_text(summary), junctions_text(summary),
                        traffic_text(summary), str(len(forecast.rolls)), str(len(forecast.files)))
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


def label(scenario: ScenarioFile) -> str:
    """The name with the short fingerprint, as the library stores and resolves it."""
    return scenario.path.stem


def hour_text(time_of_day_h: float | None) -> str:
    if time_of_day_h is None:
        return "no sun"
    hours, minutes = divmod(round(time_of_day_h * 60) % (24 * 60), 60)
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


def traffic_text(summary: ForecastSummary) -> str:
    """The traffic in short: how many cars and how dense, and whether the traffic lights are in force."""
    lights = "traffic lights in force" if summary.signals else "no traffic lights"
    traffic = summary.traffic
    if traffic is None:
        return lights if summary.signals else "none"
    density = f"{traffic.per_km:.0f} /km"
    if traffic.peak_per_km > traffic.per_km:
        busy = ", ".join(str(junction) for junction in traffic.busy_junction_ids)
        density += f", up to {traffic.peak_per_km:.0f} at {busy}"
    return f"about {traffic.cars:.0f} cars, {density}, ±{traffic.variability:.0%}\n{lights}"


def junctions_text(summary: ForecastSummary) -> str:
    """The junctions where events may start, or how many of the map's junctions those are."""
    junctions = sorted({junction for event in summary.events for junction in event.junction_ids})
    if len(junctions) == summary.junctions:
        return f"all {summary.junctions}"
    return ", ".join(str(junction) for junction in junctions) or "-"
