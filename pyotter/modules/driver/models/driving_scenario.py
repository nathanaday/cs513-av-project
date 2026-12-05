"""Driving scenario: everything one run needs.

It carries the world as rolled (the road graph and the hazards that occur),
the route to follow, and the driver. The driver reads the actual conditions and
spawns here, never the forecast's probabilities. A `ScenarioStore` keeps it as
a manifest and the files it names.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ....core.models.world_road_graph import RoadGraphError, WorldRoadGraph
from ....core.utilities.config import CONFIG
from ...planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ...world.models.world_hazard_spawns import WorldHazardSpawns
from .driver_model import DriverModel


@dataclass
class DrivingScenario:
    """One run to drive.

    Attributes:
        graph: The world the run takes place in.
        spawns: The hazards that occur in the run, rolled on that graph.
        route: The route to follow, planned on that graph.
        driver: What the driver can see and how it brakes.
        name: A label for the run, carried into its telemetry.
        delta_s: The length of one simulation tick.
        fingerprint: The SHA-256 of the manifest the scenario was loaded from or
            saved to, and empty before either. It identifies the scenario in
            the telemetry of its runs.
        inputs: The fingerprints of the forecast, spawns and route files, by
            those names, once the scenario is stored. Empty before.
    """

    graph: WorldRoadGraph
    spawns: WorldHazardSpawns
    route: PlannerComputedWaypoints
    driver: DriverModel = field(default_factory=DriverModel)
    name: str = ""
    delta_s: float = CONFIG.driver.tick_s
    schema_version: int = CONFIG.schema_version
    fingerprint: str = field(default="", compare=False)
    inputs: dict[str, str] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        self.validate()

    @property
    def duration_s(self) -> float:
        """When the run ends if the car has not arrived: the time the hazards were rolled for."""
        return self.spawns.duration_s

    def validate(self) -> None:
        """Check that the spawns, the route and the graph belong together.

        Raises:
            RoadGraphError: On the first problem found.
        """
        validate_parts(self.graph, self.spawns, self.route, self.delta_s)


def validate_parts(graph: WorldRoadGraph, spawns: WorldHazardSpawns, route: PlannerComputedWaypoints,
                   delta_s: float) -> None:
    """Check that a manifest describes one consistent trip, independently of its driver."""
    forecast_hash = graph.forecast_hash()
    if spawns.graph_id != graph.graph_id or spawns.probabilities_hash != forecast_hash:
        raise RoadGraphError("the spawns were rolled from a different map or a different forecast")
    if route.graph_id != graph.graph_id or route.forecast_hash != forecast_hash:
        raise RoadGraphError("the route was planned on a different map or a different forecast")
    if not route.steps:
        raise RoadGraphError("the route is empty")
    for step in route.steps:
        graph.get_segment(step.segment_id)
    longest_tick_s = CONFIG.driver.longest_tick_s
    if not 0.0 < delta_s <= longest_tick_s:
        raise RoadGraphError(f"the tick must be above 0 and at most {longest_tick_s:g} s")
    if route.estimated_time_s > spawns.duration_s:
        raise RoadGraphError(
            f"the route needs about {route.estimated_time_s:.0f} s but the hazards were "
            f"rolled for {spawns.duration_s:g} s; roll a longer run"
        )
