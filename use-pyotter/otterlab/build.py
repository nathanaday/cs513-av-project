"""Make the library's files from the named forecasts in pyotter's `config.yaml`.

The trip, the planner's weights, the map and how long to roll hazards for come
from `build` in `otter.yaml`. Every file goes into a scenario store, `runs/`
unless another root is given, named after its forecast:

    forecast   town10-FORECAST
    spawns     town10-FORECAST-seedN
    route      town10-FORECAST-MODE
    scenario   town10-FORECAST-seedN-MODE

The same forecast, seed and mode always give the same bytes, so making a file
again changes nothing, and the scenarios of one forecast and seed share their
forecast and spawns files. Each file gets its card (see `cards`) when it has none.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pyotter import Driver, Planner, World
from pyotter.core import WorldHazardLibrary, WorldRoadGraph
from pyotter.modules.driver import ScenarioStore, StoredKind
from pyotter.modules.planner import PlannerComputedWaypoints, PlannerConfig, RouteMode
from pyotter.modules.world import WorldHazardSpawns

from . import cards, settings
from .console import LabError
from .settings import SETTINGS


@dataclass(frozen=True)
class Built:
    """One scenario that was stored.

    Attributes:
        path: Where its manifest is.
        forecast: The forecast's name.
        seed: The seed its hazards were rolled from.
        mode: How its route was chosen.
        planned_s: The planner's estimate of the drive's time.
        events: How many events were rolled.
        fingerprint: The SHA-256 of the manifest's bytes.
    """

    path: Path
    forecast: str
    seed: int
    mode: RouteMode
    planned_s: float
    events: int
    fingerprint: str


def forecast_name(forecast: str) -> str:
    return f"{SETTINGS.build.template}-{forecast}"


def require_forecasts(forecasts: list[str]) -> None:
    """Refuse names that are not named forecasts in pyotter's `config.yaml`.

    Raises:
        LabError: If a name is unknown.
    """
    known = World.forecast_names()
    unknown = [name for name in forecasts if name not in known]
    if unknown:
        raise LabError(f"Unknown forecast: {', '.join(unknown)}.", f"Use any of {', '.join(known)}.")


def forecast_graph(forecast: str) -> WorldRoadGraph:
    """The map of `otter.yaml` with a named forecast applied."""
    require_forecasts([forecast])
    graph = WorldRoadGraph.from_template(SETTINGS.build.template)
    World.forecast(graph, forecast)
    return graph


def roll(graph: WorldRoadGraph, seed: int, duration_s: float | None = None) -> WorldHazardSpawns:
    """The hazards of one run of a forecast, for the duration in `otter.yaml` unless another is given.

    A forecast with traffic lights is rolled for longer, because the trip takes longer.
    """
    if duration_s is None:
        duration_s = SETTINGS.build.signals_duration_s if graph.signals else SETTINGS.build.duration_s
    return World.roll_hazards(graph, WorldHazardLibrary(), seed=seed, duration_s=duration_s)


def plan(graph: WorldRoadGraph, mode: RouteMode | str) -> PlannerComputedWaypoints:
    """The trip of `otter.yaml`, planned one way on a forecast.

    A hazard's weight is given to the planner only on a forecast that has the
    hazard, so a weight added to `otter.yaml` for a new hazard leaves the
    route files of the forecasts without it as they are.
    """
    settings = SETTINGS.build
    start, end = graph.spawn_points[settings.start_spawn], graph.spawn_points[settings.end_spawn]
    forecast = graph.hazard_ids()
    config = PlannerConfig(weights={hazard_id: weight for hazard_id, weight in settings.hazard_weights.items()
                                    if hazard_id in forecast})
    return Planner.route(start, end, graph, mode=RouteMode(mode), risk_scale=settings.risk_scale, config=config)


def make_forecast(forecast: str, root: Path | None = None) -> Path:
    """Store a named forecast on the map, with its card. Returns the file's path."""
    store = ScenarioStore(root or settings.RUNS)
    graph = forecast_graph(forecast)
    path = store.path(StoredKind.FORECAST, store.save_forecast(graph, forecast_name(forecast)))
    cards.ensure(path, lambda: cards.draw_forecast(path, graph))
    return path


def make_spawns(forecast: str, seed: int, root: Path | None = None, duration_s: float | None = None) -> Path:
    """Store one roll of a named forecast, with its card. Returns the file's path."""
    store = ScenarioStore(root or settings.RUNS)
    graph = forecast_graph(forecast)
    spawns = roll(graph, seed, duration_s)
    path = store.path(StoredKind.SPAWNS, store.save_spawns(spawns, f"{forecast_name(forecast)}-seed{seed}"))
    cards.ensure(path, lambda: cards.draw_spawns(path, graph, spawns))
    return path


def make_route(forecast: str, mode: RouteMode | str, root: Path | None = None) -> Path:
    """Store the trip planned one way on a named forecast, with its card. Returns the file's path."""
    store = ScenarioStore(root or settings.RUNS)
    graph = forecast_graph(forecast)
    route = plan(graph, mode)
    path = store.path(StoredKind.ROUTE, store.save_route(route, f"{forecast_name(forecast)}-{RouteMode(mode).value}"))
    cards.ensure(path, lambda: cards.draw_route(path, graph, route))
    return path


def draw_cards(store: ScenarioStore, manifest: Path, graph: WorldRoadGraph, spawns: WorldHazardSpawns,
               route: PlannerComputedWaypoints) -> None:
    """Draw the cards a stored scenario and its three files do not have yet."""
    _, forecast_file, spawns_file, route_file = store.files_of(manifest)
    cards.ensure(forecast_file, lambda: cards.draw_forecast(forecast_file, graph))
    cards.ensure(spawns_file, lambda: cards.draw_spawns(spawns_file, graph, spawns))
    cards.ensure(route_file, lambda: cards.draw_route(route_file, graph, route))
    cards.ensure(manifest, lambda: cards.draw_scenario(manifest, graph, spawns, route))


def build(forecasts: list[str], seeds: list[int], output: Path | None = None,
          modes: list[RouteMode] | None = None) -> list[Built]:
    """Store one scenario per forecast, seed and route mode, and a card for each file.

    Args:
        forecasts: Names from `world.forecasts` in pyotter's `config.yaml`.
        seeds: The seeds to roll each forecast with.
        output: The root of the scenario store to write into. Defaults to `runs/`.
        modes: The route modes. Defaults to all three.

    Returns:
        What was stored, in order.

    Raises:
        LabError: If a forecast is unknown, or a seed was given twice.
    """
    require_forecasts(forecasts)
    if len(set(seeds)) != len(seeds):
        raise LabError("A seed was given twice.")
    store = ScenarioStore(output or settings.RUNS)
    built = []
    for forecast in forecasts:
        graph = forecast_graph(forecast)
        stem = forecast_name(forecast)
        routes = [plan(graph, mode) for mode in (modes or list(RouteMode))]
        for seed in seeds:
            spawns = roll(graph, seed)
            roll_name = f"{stem}-seed{seed}"
            for route in routes:
                mode = route.mode
                scenario = Driver.scenario(graph, spawns, route, name=f"{roll_name}-{mode.value}")
                path = store.save(scenario, forecast_name=stem, spawns_name=roll_name, route_name=f"{stem}-{mode.value}")
                draw_cards(store, path, graph, spawns, route)
                built.append(Built(path, forecast, seed, mode, route.estimated_time_s, len(spawns.events),
                                   scenario.fingerprint))
    return built
