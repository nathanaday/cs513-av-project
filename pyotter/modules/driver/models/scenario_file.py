"""Scenario file: a stored scenario read for viewing, whatever its driver holds.

`ScenarioStore.load` refuses a manifest whose driver has a field this version
of pyotter does not know, as one written on another branch can. Viewing a
scenario needs only its world, its roll and its route, so a `ScenarioFile`
loads those and keeps the driver as stored.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ....core.models.world_road_graph import WorldRoadGraph
from ....core.utilities.json_file import file_fingerprint
from ...planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ...world.models.world_hazard_spawns import EventSpawn, WorldHazardSpawns
from .driver_model import DriverModel
from .driving_scenario import DrivingScenario
from .scenario_manifest import ScenarioManifest


@dataclass(frozen=True, eq=False)
class ScenarioFile:
    """One stored scenario, read for viewing.

    Attributes:
        path: Where its manifest is.
        name: The scenario's name, as stored in the manifest.
        fingerprint: The SHA-256 of the manifest's bytes.
        manifest: The manifest, naming the files of the forecast, roll and route.
        graph: The world, with its forecast.
        spawns: The roll.
        route: The planned route.
        driver: The driver as stored, which this version of pyotter may not fully know.
    """

    path: Path
    name: str
    fingerprint: str
    manifest: ScenarioManifest
    graph: WorldRoadGraph
    spawns: WorldHazardSpawns
    route: PlannerComputedWaypoints
    driver: dict

    @classmethod
    def read(cls, path: str | Path) -> ScenarioFile:
        """Read a stored scenario's world, roll and route from the store its manifest is kept in.

        Raises:
            RoadGraphError: If the manifest is not in a store, or a part is
                missing, malformed, or not the file the manifest names.
        """
        from ..scenario_store import ScenarioStore

        path = Path(path)
        manifest = ScenarioManifest.load(path)
        graph, spawns, route = ScenarioStore.of(path).parts(manifest)
        return cls(
            path=path,
            name=manifest.name,
            fingerprint=file_fingerprint(path),
            manifest=manifest,
            graph=graph,
            spawns=spawns,
            route=route,
            driver=manifest.driver,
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
        from ..scenario_store import ScenarioStore

        return ScenarioStore.of(self.path).load(self.path)
