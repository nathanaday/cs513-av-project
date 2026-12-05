"""Scenario manifest: one run to drive, as references to the files it is made of.

The forecast, the roll and the route are each stored in a file of their own and
named here by fingerprint, so that scenarios which share a roll or a route
share its file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ....core.models.world_road_graph import RoadGraphError
from ....core.utilities.config import CONFIG
from ....core.utilities.json_file import read_json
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
    references: dict[StoredKind, FileReference] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        references = {StoredKind.FORECAST: self.forecast, StoredKind.SPAWNS: self.spawns,
                      StoredKind.ROUTE: self.route}
        object.__setattr__(self, "references", references)

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "delta_s": self.delta_s,
            "driver": self.driver,
            "forecast": _reference_dict(self.forecast),
            "spawns": _reference_dict(self.spawns),
            "route": _reference_dict(self.route),
        }

    @classmethod
    def from_dict(cls, data: dict) -> ScenarioManifest:
        """Build a manifest from the output of `to_dict`.

        Raises:
            RoadGraphError: If a field is missing.
        """
        try:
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
        return cls.from_dict(read_json(path))


def _reference_dict(reference: FileReference) -> dict:
    return {"name": reference.name, "fingerprint": reference.fingerprint}
