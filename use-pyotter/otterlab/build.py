"""Make the library's files from named forecasts.

A forecast is one of the study's scenarios in `study.yaml`, which has its own
map, trip, drivers and seeds, or else a named forecast in pyotter's
`config.yaml`, which gets the map and trip of `build` in `otter.yaml`. The
planner's weights and how long to roll hazards for come from `build` for both.
A study scenario is built only if its planned routes show its story (see
`admission`). Every file goes into a scenario store, `runs/` unless another
root is given, named after its map and forecast:

    forecast   MAP-FORECAST
    spawns     MAP-FORECAST-seedN
    route      MAP-FORECAST-MODE
    scenario   MAP-FORECAST-seedN-MODE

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

from . import admission, cards, settings, study
from .console import LabError
from .settings import SETTINGS
from .study import Trip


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


def known_forecasts() -> list[str]:
    """Every forecast that can be built: pyotter's named forecasts, then the study's scenarios."""
    return World.forecast_names() + study.names()


def trip_of(forecast: str) -> Trip:
    """The trip a forecast is driven on: the study's for its map, or the one in `otter.yaml`."""
    scenario = study.scenario(forecast)
    if scenario is not None:
        return scenario.trip
    settings = SETTINGS.build
    return Trip(settings.template, settings.start_spawn, settings.end_spawn, (), ())


def forecast_name(forecast: str) -> str:
    return f"{trip_of(forecast).template}-{forecast}"


def default_seeds(forecast: str) -> list[int]:
    return study.seeds() if study.scenario(forecast) is not None else list(SETTINGS.build.seeds)


def default_modes(forecast: str) -> list[RouteMode]:
    return study.modes() if study.scenario(forecast) is not None else list(RouteMode)


def require_forecasts(forecasts: list[str]) -> None:
    """Refuse names that are neither named forecasts in pyotter's `config.yaml` nor scenarios in `study.yaml`.

    Raises:
        LabError: If a name is unknown.
    """
    known = known_forecasts()
    unknown = [name for name in forecasts if name not in known]
    if unknown:
        raise LabError(f"Unknown forecast: {', '.join(unknown)}.", f"Use any of {', '.join(known)}.")


def forecast_graph(forecast: str) -> WorldRoadGraph:
    """A forecast's map with the forecast applied."""
    require_forecasts([forecast])
    scenario = study.scenario(forecast)
    if scenario is not None:
        return scenario.graph()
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


def duration_of(forecast: str) -> float | None:
    """How long a forecast is rolled for: the study's duration for its scenarios, or None for `roll` to choose."""
    return study.duration_s() if study.scenario(forecast) is not None else None


def planner_settings(forecast: str):
    """The planner's risk scale and hazard weights for a forecast: the study's for its scenarios, else `otter.yaml`'s."""
    return study.planner_settings() if study.scenario(forecast) is not None else SETTINGS.build


def plan(graph: WorldRoadGraph, mode: RouteMode | str, trip: Trip | None = None,
         settings=None) -> PlannerComputedWaypoints:
    """A trip planned one way on a forecast: the trip and planner settings of `otter.yaml` unless others are given.

    A hazard's weight is given to the planner only on a forecast that has the
    hazard, so a weight added to `otter.yaml` for a new hazard leaves the
    route files of the forecasts without it as they are.

    Args:
        settings: Anything with `risk_scale` and `hazard_weights`, such as `planner_settings(forecast)`.
    """
    settings = settings or SETTINGS.build
    trip = trip or trip_of("")
    start, end = graph.spawn_points[trip.start_spawn], graph.spawn_points[trip.end_spawn]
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
    spawns = roll(graph, seed, duration_s or duration_of(forecast))
    path = store.path(StoredKind.SPAWNS, store.save_spawns(spawns, f"{forecast_name(forecast)}-seed{seed}"))
    cards.ensure(path, lambda: cards.draw_spawns(path, graph, spawns))
    return path


def make_route(forecast: str, mode: RouteMode | str, root: Path | None = None) -> Path:
    """Store the trip planned one way on a named forecast, with its card. Returns the file's path."""
    store = ScenarioStore(root or settings.RUNS)
    graph = forecast_graph(forecast)
    route = plan(graph, mode, trip_of(forecast), planner_settings(forecast))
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


def planner_of(forecast: str) -> admission.Plan:
    """Plans a forecast's trip on a graph, one way."""
    trip, settings = trip_of(forecast), planner_settings(forecast)
    return lambda graph, mode: plan(graph, mode, trip, settings)


def admit(forecast: str) -> None:
    """Refuse a study scenario whose planned routes do not show its story. Other forecasts pass.

    Raises:
        LabError: Naming each way the routes differ from the story.
    """
    scenario = study.scenario(forecast)
    if scenario is not None:
        admission.require(scenario, planner_of(forecast))


def build(forecasts: list[str], seeds: list[int] | None = None, output: Path | None = None,
          modes: list[RouteMode] | None = None) -> list[Built]:
    """Store one scenario per forecast, seed and route mode, and a card for each file.

    Args:
        forecasts: Scenarios of `study.yaml` or names from `world.forecasts` in pyotter's `config.yaml`.
        seeds: The seeds to roll each forecast with. Defaults to the study's
            seeds for a study scenario and to those of `otter.yaml` otherwise.
        output: The root of the scenario store to write into. Defaults to `runs/`.
        modes: The route modes. Defaults to the study's drivers for a study
            scenario and to all three otherwise.

    Returns:
        What was stored, in order.

    Raises:
        LabError: If a forecast is unknown, a seed was given twice, or a study
            scenario's routes do not show its story. Nothing is stored then.
    """
    require_forecasts(forecasts)
    if seeds is not None and len(set(seeds)) != len(seeds):
        raise LabError("A seed was given twice.")
    for forecast in forecasts:
        admit(forecast)
    store = ScenarioStore(output or settings.RUNS)
    built = []
    for forecast in forecasts:
        graph = forecast_graph(forecast)
        stem = forecast_name(forecast)
        routes = [plan(graph, mode, trip_of(forecast), planner_settings(forecast))
                  for mode in (modes or default_modes(forecast))]
        for seed in (seeds or default_seeds(forecast)):
            spawns = roll(graph, seed, duration_of(forecast))
            roll_name = f"{stem}-seed{seed}"
            for route in routes:
                mode = route.mode
                scenario = Driver.scenario(graph, spawns, route, name=f"{roll_name}-{mode.value}")
                path = store.save(scenario, forecast_name=stem, spawns_name=roll_name, route_name=f"{stem}-{mode.value}")
                draw_cards(store, path, graph, spawns, route)
                built.append(Built(path, forecast, seed, mode, route.estimated_time_s, len(spawns.events),
                                   scenario.fingerprint))
    return built
