"""The world: forecast a map, check the forecast, and roll the hazards of one run from it."""

from __future__ import annotations

from ...core.models.world_hazard_library import WorldHazardLibrary
from ...core.models.world_road_graph import RoadGraphError, WorldRoadGraph
from ...core.utilities.config import CONFIG
from .models.forecast_summary import ForecastSummary
from .models.world_hazard_probability import WorldHazardProbability
from .models.world_hazard_spawns import WorldHazardSpawns
from .traffic import roll_signal_lead, roll_traffic, roll_traffic_level, with_runner_vehicles
from .utilities import check_forecast, roll_conditions, roll_events, sun_glare


class World:
    @staticmethod
    def forecast_names() -> list[str]:
        """The named forecasts in `config.yaml`, from least risk to most."""
        return WorldHazardProbability.names()

    @staticmethod
    def forecast(graph: WorldRoadGraph, forecast: WorldHazardProbability | str) -> WorldHazardProbability:
        """Put a forecast on a graph, replacing whatever forecast it had.

        Args:
            graph: The map to forecast, usually a template.
            forecast: A forecast, or the name of one in `config.yaml`.

        Returns:
            The forecast that was applied.

        Raises:
            RoadGraphError: If the name is unknown, or the forecast does not fit the map.
        """
        if isinstance(forecast, str):
            forecast = WorldHazardProbability.from_config(forecast)
        forecast.apply(graph)
        return forecast

    @staticmethod
    def forecast_template(template: str, forecast: WorldHazardProbability | str) -> WorldRoadGraph:
        """A map template with a forecast on it.

        Args:
            template: The template's name, such as "town10".
            forecast: A forecast, or the name of one in `config.yaml`.

        Raises:
            RoadGraphError: If the template or the forecast is unknown, or the forecast does not fit the map.
        """
        graph = WorldRoadGraph.from_template(template)
        World.forecast(graph, forecast)
        return graph

    @staticmethod
    def identify_forecast(graph: WorldRoadGraph) -> str | None:
        """The named forecast in `config.yaml` that a graph carries, or None if it carries none of them."""
        return WorldHazardProbability.identify(graph)

    @staticmethod
    def summarize(graph: WorldRoadGraph) -> ForecastSummary:
        """The forecast on a graph in a few numbers: its name if it has one, its conditions, and each event's reach."""
        return ForecastSummary.of(graph)

    @staticmethod
    def check_forecast(graph: WorldRoadGraph, library: WorldHazardLibrary) -> None:
        """Check that the graph has a forecast, and that it agrees with the library.

        Raises:
            RoadGraphError: If nothing is forecast, a hazard is not in the library
                or is forecast as another kind, or traffic or a red-light runner
                is forecast where there is no traffic light in force.
        """
        check_forecast(graph, library)

    @staticmethod
    def roll_hazards(graph: WorldRoadGraph, library: WorldHazardLibrary, seed: int, *,
                     duration_s: float = CONFIG.world.roll_duration_s) -> WorldHazardSpawns:
        """Decide which hazards occur in one run.

        The same graph, seed and duration always give the same spawns. A
        condition is drawn once for the whole world: whether it is present, and
        at what severity. An event is drawn once per second of simulation time
        on each segment, and each success starts within that second at a drawn
        point along the segment. The sun's glare follows from the time of day
        and the rolled visibility.

        Traffic is drawn once for the run: a level for the whole world, then
        the cars that start on each segment outside a junction, and for each
        car its blueprint, its speed, and every turn it takes. A red-light
        runner is an event on a junction lane that carries the car that runs
        the light. With a signal lead in the forecast, the time the lights
        have already run when the car starts is drawn once for the run.

        Each condition, each segment and event pair, each segment's traffic,
        and each traffic car has its own random stream, so changing one
        forecast leaves every other outcome unchanged, and a longer duration
        only appends events, and turns to each car's itinerary.

        Args:
            graph: The world, with its forecast.
            library: The hazards the forecast may name.
            seed: Selects the run.
            duration_s: The length of simulation time to roll events for.

        Returns:
            The conditions, event starts, traffic cars and sun of the run.

        Raises:
            RoadGraphError: If the duration is not positive, or the forecast is
                empty or disagrees with the library.
        """
        if duration_s <= 0:
            raise RoadGraphError("duration must be positive")
        check_forecast(graph, library)
        conditions = roll_conditions(graph, seed)
        events = with_runner_vehicles(graph, seed, duration_s, roll_events(graph, seed, duration_s))
        traffic_level = roll_traffic_level(graph, seed) if graph.has_traffic() else 1.0
        traffic = roll_traffic(graph, seed, duration_s, traffic_level)
        return WorldHazardSpawns(
            graph_id=graph.graph_id,
            probabilities_hash=graph.forecast_hash(),
            seed=seed,
            duration_s=float(duration_s),
            conditions=tuple(conditions),
            events=tuple(events),
            sun=sun_glare(graph, conditions),
            traffic_level=traffic_level,
            traffic=tuple(traffic),
            signal_lead_s=roll_signal_lead(graph, seed),
        )
