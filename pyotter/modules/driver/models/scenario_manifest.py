"""Scenario manifest: one run to drive, as references to the files it is made of.

The forecast, the roll and the route are each stored in a file of their own and
named here by fingerprint, so that scenarios which share a roll or a route
share its file.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

from ....core.models.world_road_graph import RoadGraphError
from ....core.utilities.config import CONFIG
from ....core.utilities.text_enum import TextEnum

SHORT = 12


class StoredKind(TextEnum):
    """The kinds of file a scenario store holds. Each value is the folder its files are kept in."""

    FORECAST = "forecasts"
    SPAWNS = "spawns"
    ROUTE = "routes"
    SCENARIO = "scenarios"


@dataclass(frozen=True)
class FileReference:
    """A stored file, named by its name and the SHA-256 of its bytes."""

    name: str
    fingerprint: str

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not re.fullmatch(r"[a-z0-9_-][a-z0-9._-]*", self.name):
            raise RoadGraphError(f"invalid stored file name: {self.name!r}")
        if not isinstance(self.fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", self.fingerprint):
            raise RoadGraphError(f"invalid SHA-256 fingerprint for {self.name}")

    @property
    def short(self) -> str:
        return self.fingerprint[:SHORT]

    @property
    def label(self) -> str:
        """The name with the short fingerprint, which no other file of its kind shares."""
        return f"{self.name}.{self.short}"


@dataclass(frozen=True)
class ScenarioManifest:
    """One run to drive: its forecast, roll and route by reference, and the driver as stored.

    Attributes:
        forecast: The road graph with its forecast.
        spawns: The roll of that forecast.
        route: The route planned on that forecast.
        driver: The driver as stored, which this version of pyotter may not fully know.
        delta_s: The length of one simulation tick.
    """

    name: str
    forecast: FileReference
    spawns: FileReference
    route: FileReference
    driver: dict
    delta_s: float
    schema_version: int = CONFIG.schema_version

    @property
    def references(self) -> dict[StoredKind, FileReference]:
        return {StoredKind.FORECAST: self.forecast, StoredKind.SPAWNS: self.spawns, StoredKind.ROUTE: self.route}

    @property
    def inputs(self) -> dict[str, str]:
        """The provenance recorded in telemetry when this scenario is driven."""
        return {"forecast": self.forecast.fingerprint, "spawns": self.spawns.fingerprint, "route": self.route.fingerprint}

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ScenarioManifest:
        """Build a manifest from the output of `to_dict`.

        Raises:
            RoadGraphError: If a field is missing.
        """
        try:
            if not isinstance(data["driver"], dict) or not isinstance(data["name"], str):
                raise RoadGraphError("a scenario needs a name and a driver settings object")
            if not isinstance(data["delta_s"], (int, float)) or not 0 < data["delta_s"] <= CONFIG.driver.longest_tick_s:
                raise RoadGraphError("invalid scenario tick length")
            return cls(
                name=data["name"],
                forecast=FileReference(**data["forecast"]),
                spawns=FileReference(**data["spawns"]),
                route=FileReference(**data["route"]),
                driver=data["driver"],
                delta_s=data["delta_s"],
                schema_version=data["schema_version"],
            )
        except (KeyError, TypeError) as error:
            raise RoadGraphError(f"malformed scenario manifest: {error}") from None

    @classmethod
    def load(cls, path: str | Path) -> ScenarioManifest:
        from ..scenario_store import ScenarioStore

        return ScenarioStore.of(path).read_manifest(path)
