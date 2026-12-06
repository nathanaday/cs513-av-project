"""Scenario catalog: stored scenarios grouped by the forecast file they share, then by the roll file they share.

The naive, cautious and risk-aware files of one roll differ only in their
route. The rolls of one forecast differ in their seed or their duration.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from ....core.models.world_road_graph import WorldRoadGraph
from ...planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ...planner.models.route_mode import RouteMode
from ...world.models.forecast_summary import ForecastSummary
from ...world.models.world_hazard_spawns import WorldHazardSpawns
from .scenario_file import ScenarioFile


@dataclass(frozen=True, eq=False)
class ScenarioRoll:
    """The files of one roll: one forecast, seed and duration, and one file per route.

    Attributes:
        files: The files, in route mode order.
    """

    files: tuple[ScenarioFile, ...]

    @property
    def graph(self) -> WorldRoadGraph:
        return self.files[0].graph

    @property
    def spawns(self) -> WorldHazardSpawns:
        return self.files[0].spawns

    @property
    def seed(self) -> int:
        return self.spawns.seed

    @property
    def duration_s(self) -> float:
        return self.spawns.duration_s

    @property
    def routes(self) -> list[PlannerComputedWaypoints]:
        return [scenario.route for scenario in self.files]


@dataclass(frozen=True, eq=False)
class ScenarioForecast:
    """The files of one forecast.

    Attributes:
        summary: The forecast, summarized. Its name is set when the forecast is a named one.
        rolls: The rolls, by seed and then by duration.
    """

    summary: ForecastSummary
    rolls: tuple[ScenarioRoll, ...]

    @property
    def name(self) -> str:
        """The named forecast's name, or else the stems of the files' names."""
        if self.summary.name:
            return self.summary.name
        stems = sorted({scenario.stem for scenario in self.files})
        return " / ".join(stems)

    @property
    def graph(self) -> WorldRoadGraph:
        return self.rolls[0].graph

    @property
    def files(self) -> list[ScenarioFile]:
        return [scenario for roll in self.rolls for scenario in roll.files]

    @property
    def seeds(self) -> list[int]:
        return sorted({roll.seed for roll in self.rolls})

    def roll(self, seed: int, duration_s: float | None = None) -> ScenarioRoll:
        """The roll of a seed: of the given duration, or else the longest.

        Raises:
            ValueError: If no roll has that seed and duration.
        """
        matches = [roll for roll in self.rolls if roll.seed == seed]
        if duration_s is not None:
            matches = [roll for roll in matches if roll.duration_s == duration_s]
        if not matches:
            raise ValueError(f"{self.name} has no roll of seed {seed}; its seeds are {self.seeds}")
        return max(matches, key=lambda roll: roll.duration_s)


class ScenarioCatalog:
    """Stored scenarios grouped by forecast file, then by spawns file.

    Attributes:
        forecasts: The forecasts, by name.
    """

    def __init__(self, files: Iterable[ScenarioFile]):
        by_forecast = defaultdict(list)
        for scenario in files:
            by_forecast[scenario.manifest.forecast.fingerprint].append(scenario)
        forecasts = [_forecast(group) for group in by_forecast.values()]
        self.forecasts = tuple(sorted(forecasts, key=lambda forecast: forecast.name))

    @classmethod
    def read(cls, paths: Iterable[str | Path]) -> ScenarioCatalog:
        return cls(ScenarioFile.read(path) for path in paths)

    @property
    def files(self) -> list[ScenarioFile]:
        return [scenario for forecast in self.forecasts for scenario in forecast.files]

    def forecast(self, name: str) -> ScenarioForecast:
        """The forecast of a name, as `ScenarioForecast.name` gives it.

        Raises:
            ValueError: If no forecast has that name.
        """
        for forecast in self.forecasts:
            if forecast.name == name:
                return forecast
        names = ", ".join(forecast.name for forecast in self.forecasts)
        raise ValueError(f"no forecast is called {name}; the catalog holds {names}")

    def named_files(self) -> dict[str, int]:
        """How many files each named forecast in `config.yaml` has, for those with any."""
        return {forecast.summary.name: len(forecast.files) for forecast in self.forecasts if forecast.summary.name}


def _forecast(files: list[ScenarioFile]) -> ScenarioForecast:
    by_roll = defaultdict(list)
    for scenario in files:
        by_roll[scenario.manifest.spawns.fingerprint].append(scenario)
    rolls = sorted((_roll(group) for group in by_roll.values()), key=lambda roll: (roll.seed, roll.duration_s))
    return ScenarioForecast(ForecastSummary.of(files[0].graph), tuple(rolls))


def _roll(files: list[ScenarioFile]) -> ScenarioRoll:
    order = list(RouteMode)
    in_order = sorted(files, key=lambda scenario: order.index(scenario.route.mode))
    return ScenarioRoll(tuple(in_order))
