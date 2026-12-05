"""Scenario store: a folder that keeps forecasts, rolls, routes and the scenarios made of them.

Every file is kept as `ROOT/vN/KIND/NAME.SHORT.SUFFIX`, where N is the schema
version, KIND is the folder of its `StoredKind`, and SHORT is the first 12
characters of the SHA-256 of its bytes. pyotter writes the same data to the
same bytes, so a file's path follows from its content, and two scenarios that
share a roll or a route share its file.
"""

from __future__ import annotations

import re
from pathlib import Path

from ...core.models.world_road_graph import RoadGraphError, WorldRoadGraph
from ...core.utilities.config import CONFIG
from ...core.utilities.json_file import bytes_fingerprint, file_fingerprint, json_bytes, read_json
from ..planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ..world.models.world_hazard_spawns import WorldHazardSpawns
from .models.driver_model import DriverModel
from .models.driving_scenario import DrivingScenario
from .models.scenario_manifest import SHORT, FileReference, ScenarioManifest, StoredKind

PARTITION = f"v{CONFIG.schema_version}"
PART_SUFFIX = ".json.gz"
SCENARIO_SUFFIX = ".json"


def clean_name(text: str) -> str:
    """A file name from any text: lowercase letters, digits, dots, hyphens and underscores."""
    name = re.sub(r"[^a-z0-9._-]+", "-", text.lower()).strip("-.")
    return name or "scenario"


def suffix_of(kind: StoredKind) -> str:
    """Scenarios are small and kept as plain JSON. The files they reference are compressed."""
    if kind == StoredKind.SCENARIO:
        return SCENARIO_SUFFIX
    return PART_SUFFIX


def stored_path(kind: StoredKind, reference: FileReference) -> str:
    """Where a file is kept, relative to the root of any store."""
    return f"{PARTITION}/{kind.value}/{reference.label}{suffix_of(kind)}"


class ScenarioStore:
    """The stored files under one root folder."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    @staticmethod
    def kind_of(path: str | Path) -> StoredKind:
        """The kind of a stored file, from the folder it is kept in.

        Raises:
            RoadGraphError: If the file is not kept as `ROOT/vN/KIND/FILE`.
        """
        path = Path(path)
        kinds = {kind.value: kind for kind in StoredKind}
        if path.parent.name not in kinds or not path.parent.parent.name.startswith("v"):
            raise RoadGraphError(f"{path} is not in a scenario store: it must be kept as ROOT/vN/KIND/FILE")
        return kinds[path.parent.name]

    @classmethod
    def of(cls, path: str | Path) -> ScenarioStore:
        """The store a stored file is kept in, found from the file's path.

        Raises:
            RoadGraphError: If the file is not kept as `ROOT/vN/KIND/FILE`.
        """
        path = Path(path)
        cls.kind_of(path)
        return cls(path.parent.parent.parent)

    def path(self, kind: StoredKind, reference: FileReference) -> Path:
        return self.root / stored_path(kind, reference)

    def save_forecast(self, graph: WorldRoadGraph, name: str) -> FileReference:
        """Keep a road graph with its forecast."""
        return self._save(StoredKind.FORECAST, name, graph.to_dict())

    def save_spawns(self, spawns: WorldHazardSpawns, name: str) -> FileReference:
        """Keep a roll."""
        return self._save(StoredKind.SPAWNS, name, spawns.to_dict())

    def save_route(self, route: PlannerComputedWaypoints, name: str) -> FileReference:
        """Keep a planned route."""
        return self._save(StoredKind.ROUTE, name, route.to_dict())

    def save(self, scenario: DrivingScenario, *, forecast_name: str = "", spawns_name: str = "",
             route_name: str = "") -> Path:
        """Keep a scenario: its forecast, roll and route each in a file, and a manifest that names them.

        A file whose bytes are already kept is not written again, and keeps the
        name it was first kept under. Each part's name defaults to the scenario's. The scenario's fingerprint and inputs are set to those
        of the files.

        Returns:
            The manifest's path.
        """
        name = scenario.name or "scenario"
        forecast = self.save_forecast(scenario.graph, forecast_name or name)
        spawns = self.save_spawns(scenario.spawns, spawns_name or name)
        route = self.save_route(scenario.route, route_name or name)
        manifest = ScenarioManifest(name, forecast, spawns, route, scenario.driver.to_dict(), scenario.delta_s,
                                    scenario.schema_version)
        reference = self._save(StoredKind.SCENARIO, name, manifest.to_dict())
        scenario.fingerprint = reference.fingerprint
        scenario.inputs = _inputs(manifest)
        return self.path(StoredKind.SCENARIO, reference)

    def load(self, path: str | Path) -> DrivingScenario:
        """The scenario a manifest describes, ready to drive.

        Raises:
            RoadGraphError: If a part is missing or does not have the fingerprint
                the manifest names, or the driver has a field this version of
                pyotter does not know.
        """
        manifest = ScenarioManifest.load(path)
        graph, spawns, route = self.parts(manifest)
        scenario = DrivingScenario(
            graph=graph,
            spawns=spawns,
            route=route,
            driver=DriverModel.from_dict(manifest.driver),
            name=manifest.name,
            delta_s=manifest.delta_s,
            schema_version=manifest.schema_version,
        )
        scenario.fingerprint = file_fingerprint(path)
        scenario.inputs = _inputs(manifest)
        return scenario

    def parts(self, manifest: ScenarioManifest) -> tuple[WorldRoadGraph, WorldHazardSpawns, PlannerComputedWaypoints]:
        """The forecast, roll and route a manifest names.

        Raises:
            RoadGraphError: If a part is missing or does not have the fingerprint the manifest names.
        """
        graph = WorldRoadGraph.from_dict(self._read(StoredKind.FORECAST, manifest.forecast))
        spawns = WorldHazardSpawns.from_dict(self._read(StoredKind.SPAWNS, manifest.spawns))
        route = PlannerComputedWaypoints.from_dict(self._read(StoredKind.ROUTE, manifest.route))
        return graph, spawns, route

    def files_of(self, path: str | Path) -> list[Path]:
        """A manifest and the files it names."""
        manifest = ScenarioManifest.load(path)
        parts = [self.path(kind, reference) for kind, reference in manifest.references.items()]
        return [Path(path)] + parts

    def scenarios(self) -> list[Path]:
        """Every manifest in the store, sorted by file name."""
        return self.files(StoredKind.SCENARIO)

    def files(self, kind: StoredKind) -> list[Path]:
        """Every file of a kind in the store, sorted by file name."""
        folder = self.root / PARTITION / kind.value
        return sorted(folder.glob(f"*{suffix_of(kind)}"))

    def read_file(self, path: str | Path) -> WorldRoadGraph | WorldHazardSpawns | PlannerComputedWaypoints | ScenarioManifest:
        """Read and check one stored file of any kind.

        A forecast, spawns or route file becomes its entity. A scenario becomes
        its manifest, after its forecast, spawns and route files are read and
        checked as well.

        Raises:
            RoadGraphError: If the file is not in this store, does not have the
                fingerprint in its name, is malformed, or was written for
                another schema version.
        """
        path = Path(path)
        kind = self.kind_of(path)
        short = path.name.removesuffix(suffix_of(kind)).rpartition(".")[2]
        if len(short) != SHORT or not file_fingerprint(path).startswith(short):
            raise RoadGraphError(f"{path} does not have the fingerprint in its name")
        try:
            data = read_json(path)
        except (OSError, ValueError) as error:
            raise RoadGraphError(f"{path} is not a JSON file pyotter wrote ({error})") from None
        if data.get("schema_version") != CONFIG.schema_version:
            raise RoadGraphError(
                f"{path} has schema version {data.get('schema_version')}, and this pyotter reads "
                f"version {CONFIG.schema_version}"
            )
        try:
            return self._entity(kind, data)
        except (KeyError, TypeError, ValueError) as error:
            raise RoadGraphError(f"{path} is malformed ({error})") from None

    def _entity(self, kind: StoredKind, data: dict):
        if kind == StoredKind.FORECAST:
            return WorldRoadGraph.from_dict(data)
        if kind == StoredKind.SPAWNS:
            return WorldHazardSpawns.from_dict(data)
        if kind == StoredKind.ROUTE:
            return PlannerComputedWaypoints.from_dict(data)
        manifest = ScenarioManifest.from_dict(data)
        self.parts(manifest)
        return manifest

    def _save(self, kind: StoredKind, name: str, data: dict) -> FileReference:
        content = json_bytes(data, suffix_of(kind).endswith(".gz"))
        fingerprint = bytes_fingerprint(content)
        kept = self._find(kind, fingerprint)
        if kept is not None:
            return kept
        reference = FileReference(clean_name(name), fingerprint)
        path = self.path(kind, reference)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return reference

    def _find(self, kind: StoredKind, fingerprint: str) -> FileReference | None:
        """The file of this kind already kept with these bytes, under whatever name."""
        reference = FileReference("", fingerprint)
        folder = self.root / PARTITION / kind.value
        for path in folder.glob(f"*.{reference.short}{suffix_of(kind)}"):
            if file_fingerprint(path) == fingerprint:
                name = path.name.removesuffix(suffix_of(kind)).rpartition(".")[0]
                return FileReference(name, fingerprint)
        return None

    def _read(self, kind: StoredKind, reference: FileReference) -> dict:
        path = self.path(kind, reference)
        if not path.is_file():
            raise RoadGraphError(f"{path} is missing; the scenario names it")
        if file_fingerprint(path) != reference.fingerprint:
            raise RoadGraphError(f"{path} does not have the fingerprint the scenario names")
        return read_json(path)


def _inputs(manifest: ScenarioManifest) -> dict[str, str]:
    return {
        "forecast": manifest.forecast.fingerprint,
        "spawns": manifest.spawns.fingerprint,
        "route": manifest.route.fingerprint,
    }
