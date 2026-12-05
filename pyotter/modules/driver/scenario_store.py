"""Scenario store: a folder that keeps forecasts, rolls, routes and the scenarios made of them.

Every file is kept as `ROOT/vN/KIND/NAME.SHORT.SUFFIX`, where N is the schema
version, KIND is the folder of its `StoredKind`, and SHORT is the first 12
characters of the SHA-256 of its bytes. pyotter writes the same data to the
same bytes, so a file's path follows from its content, and two scenarios that
share a roll or a route share its file.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import zlib
from contextlib import contextmanager
from pathlib import Path

from ...core.models.world_road_graph import RoadGraphError, WorldRoadGraph
from ...core.utilities.config import CONFIG
from ...core.utilities.json_file import bytes_fingerprint, file_fingerprint, json_bytes, write_bytes
from ..planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ..world.models.world_hazard_spawns import WorldHazardSpawns
from .models.driver_model import DriverModel
from .models.driving_scenario import DrivingScenario, validate_parts
from .models.scenario_file import ScenarioFile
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


@contextmanager
def _write_lock(folder: Path):
    """Serialize the lookup and first write so concurrent builders agree on one name."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import msvcrt

        with (folder / ".write.lock").open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            yield
    else:
        import fcntl

        fd = os.open(folder, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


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
        if path.parent.name not in kinds or path.parent.parent.name != PARTITION:
            raise RoadGraphError(f"{path} is not in a scenario store: expected ROOT/{PARTITION}/KIND/FILE")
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
        graph.validate()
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
        name it was first kept under. Each part's name defaults to the scenario's.

        Returns:
            The manifest's path.
        """
        scenario.validate()
        name = scenario.name or "scenario"
        forecast = self.save_forecast(scenario.graph, forecast_name or name)
        spawns = self.save_spawns(scenario.spawns, spawns_name or name)
        route = self.save_route(scenario.route, route_name or name)
        manifest = ScenarioManifest(name, forecast, spawns, route, scenario.driver.to_dict(), scenario.delta_s,
                                    scenario.schema_version)
        reference = self._save(StoredKind.SCENARIO, name, manifest.to_dict())
        scenario.fingerprint = reference.fingerprint
        scenario.inputs = manifest.inputs
        return self.path(StoredKind.SCENARIO, reference)

    def load(self, path: str | Path) -> DrivingScenario:
        """The scenario a manifest describes, ready to drive.

        Raises:
            RoadGraphError: If a part is missing or does not have the fingerprint
                the manifest names, or the driver has a field this version of
                pyotter does not know.
        """
        view = self.view(path)
        manifest = view.manifest
        scenario = DrivingScenario(
            graph=view.graph, spawns=view.spawns, route=view.route, driver=DriverModel.from_dict(view.driver),
            name=view.name, delta_s=manifest.delta_s, schema_version=manifest.schema_version,
        )
        scenario.fingerprint = view.fingerprint
        scenario.inputs = manifest.inputs
        return scenario

    def parts(self, manifest: ScenarioManifest) -> tuple[WorldRoadGraph, WorldHazardSpawns, PlannerComputedWaypoints]:
        """The forecast, roll and route a manifest names.

        Raises:
            RoadGraphError: If a part is missing or does not have the fingerprint the manifest names.
        """
        graph, spawns, route = (self._read(self.referenced_path(kind, ref), kind, ref.fingerprint)[0]
                                for kind, ref in manifest.references.items())
        try:
            validate_parts(graph, spawns, route, manifest.delta_s)
        except TypeError as error:
            raise RoadGraphError(f"malformed scenario parts: {error}") from error
        return graph, spawns, route

    def referenced_path(self, kind: StoredKind, reference: FileReference) -> Path:
        """Locate a part even if another store first saved its bytes under a different name."""
        path = self.path(kind, reference)
        if not path.exists() or file_fingerprint(path) != reference.fingerprint:
            kept = self._find(kind, reference.fingerprint)
            if kept:
                return self.path(kind, kept)
        return path

    def read_manifest(self, path: str | Path) -> ScenarioManifest:
        """Verify the manifest itself before resolving its references."""
        return self._read(Path(path), StoredKind.SCENARIO)[0]

    def view(self, path: str | Path) -> ScenarioFile:
        """Read the manifest and its three verified parts once, keeping the driver as stored."""
        path = Path(path)
        manifest, fingerprint = self._read(path, StoredKind.SCENARIO)
        graph, spawns, route = self.parts(manifest)
        return ScenarioFile(path, manifest.name, fingerprint, manifest, graph, spawns, route, manifest.driver)

    def files_of(self, path: str | Path) -> list[Path]:
        """A manifest and the files it names."""
        manifest = self.read_manifest(path)
        parts = [self.referenced_path(kind, reference) for kind, reference in manifest.references.items()]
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
        if kind == StoredKind.SCENARIO:
            return self.view(path).manifest
        return self._read(path, kind)[0]

    def _read(self, path: Path, kind: StoredKind, expected: str = ""):
        if path.parent.resolve() != (self.root / PARTITION / kind.value).resolve():
            raise RoadGraphError(f"{path} is outside this store's {kind.value} folder")
        suffix = suffix_of(kind)
        name, _, short = path.name.removesuffix(suffix).rpartition(".")
        if not path.name.endswith(suffix) or not name or name != clean_name(name) or len(short) != SHORT:
            raise RoadGraphError(f"{path} must be named NAME.SHORT{suffix}")
        try:
            content = path.read_bytes()
            fingerprint = bytes_fingerprint(content)
            if not fingerprint.startswith(short) or (expected and fingerprint != expected):
                raise RoadGraphError(f"{path} does not match its fingerprint")
            data = json.loads(gzip.decompress(content) if suffix.endswith(".gz") else content)
            if not isinstance(data, dict):
                raise RoadGraphError(f"{path} must contain a JSON object")
            if data.get("schema_version") != CONFIG.schema_version:
                raise RoadGraphError(f"{path} has schema version {data.get('schema_version')}, "
                                     f"expected {CONFIG.schema_version}")
            models = {StoredKind.FORECAST: WorldRoadGraph, StoredKind.ROUTE: PlannerComputedWaypoints,
                      StoredKind.SPAWNS: WorldHazardSpawns, StoredKind.SCENARIO: ScenarioManifest}
            return models[kind].from_dict(data), fingerprint
        except FileNotFoundError:
            raise RoadGraphError(f"{path} is missing") from None
        except RoadGraphError:
            raise
        except (OSError, EOFError, zlib.error, AttributeError, KeyError, TypeError, ValueError, IndexError) as error:
            raise RoadGraphError(f"{path} is malformed ({error})") from error

    def _save(self, kind: StoredKind, name: str, data: dict) -> FileReference:
        if data.get("schema_version") != CONFIG.schema_version:
            raise RoadGraphError(f"cannot store schema version {data.get('schema_version')} in {PARTITION}")
        content = json_bytes(data, suffix_of(kind).endswith(".gz"))
        fingerprint = bytes_fingerprint(content)
        reference = FileReference(clean_name(name), fingerprint)
        path = self.path(kind, reference)
        with _write_lock(path.parent):
            kept = self._find(kind, fingerprint)
            if kept is not None:
                return kept
            if path.exists() and file_fingerprint(path).startswith(reference.short):
                raise RoadGraphError(f"{path} already names different bytes with the same short fingerprint")
            write_bytes(path, content)
        return reference

    def _find(self, kind: StoredKind, fingerprint: str) -> FileReference | None:
        """The file of this kind already kept with these bytes, under whatever name."""
        folder = self.root / PARTITION / kind.value
        for path in sorted(folder.glob(f"*.{fingerprint[:SHORT]}{suffix_of(kind)}")):
            if file_fingerprint(path) == fingerprint:
                name = path.name.removesuffix(suffix_of(kind)).rpartition(".")[0]
                return FileReference(name, fingerprint)
        return None
