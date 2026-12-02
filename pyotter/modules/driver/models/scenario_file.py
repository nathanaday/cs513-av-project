"""Scenario file: a scenario read for viewing, whatever its driver holds.

`DrivingScenario.load` refuses a file whose driver has a field this version of
pyotter does not know, as a file written on another branch can. Viewing a file
needs only its world, its roll and its route, so a `ScenarioFile` loads those
and keeps the driver as stored.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ....core.models.world_road_graph import WorldRoadGraph
from ....core.utilities.json_file import file_fingerprint, read_json
from ...planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ...world.models.world_hazard_spawns import EventSpawn, WorldHazardSpawns
from .driver_model import DriverModel
from .driving_scenario import DrivingScenario


@dataclass(frozen=True, eq=False)
class ScenarioFile:
    """One scenario file, read for viewing.

    Attributes:
        path: Where the file is.
        name: The scenario's name, as stored in the file.
        fingerprint: The SHA-256 of the file's bytes.
        graph: The world, with its forecast.
        spawns: The roll.
        route: The planned route.
        driver: The driver as stored, which this version of pyotter may not fully know.
    """

    path: Path
    name: str
    fingerprint: str
    graph: WorldRoadGraph
    spawns: WorldHazardSpawns
    route: PlannerComputedWaypoints
    driver: dict

    @classmethod
    def read(cls, path: str | Path) -> ScenarioFile:
        """Read a scenario file's world, roll and route.

        Raises:
            RoadGraphError: If the world, the roll or the route is malformed.
        """
        path = Path(path)
        data = read_json(path)
        return cls(
            path=path,
            name=data.get("name", ""),
            fingerprint=file_fingerprint(path),
            graph=WorldRoadGraph.from_dict(data["graph"]),
            spawns=WorldHazardSpawns.from_dict(data["spawns"]),
            route=PlannerComputedWaypoints.from_dict(data["route"]),
            driver=data["driver"],
        )

    @property
    def unknown_driver_fields(self) -> tuple[str, ...]:
        """The driver's fields this version of pyotter does not know. Any of them stops `load`."""
        return DriverModel.unknown_fields(self.driver)

    @property
    def stem(self) -> str:
        """The name without its seed and route mode, as in `town10-heavy-rain` from `town10-heavy-rain-seed1-naive`."""
        suffix = f"seed{self.spawns.seed}-{self.route.mode.value}"
        stem = self.name.removesuffix(suffix).rstrip("-")
        return stem or self.name

    def events_on_route(self) -> list[EventSpawn]:
        """The rolled events that start on a segment of the route, at any time."""
        on_route = set(self.route.segment_ids)
        return [event for event in self.spawns.events if event.position.segment_id in on_route]

    def load(self) -> DrivingScenario:
        """The whole scenario, ready to drive.

        Raises:
            RoadGraphError: If the driver has a field this version of pyotter does not know.
        """
        return DrivingScenario.load(self.path)
