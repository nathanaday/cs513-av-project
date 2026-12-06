"""The study's scenarios, from `study.yaml`: each a forecast on a map, with a trip and a story."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from pyotter import World
from pyotter.core import WorldRoadGraph
from pyotter.core.utilities.config import load_config
from pyotter.modules.planner import PlannerComputedWaypoints, RouteMode
from pyotter.modules.world import WorldHazardProbability

from .console import LabError
from .settings import LAB

STUDY = load_config(LAB / "study.yaml")

QUICK = "quick"
DETOUR = "detour"
OTHER = "other"


class Story(str, Enum):
    """What a scenario's planned routes must show. `admission` checks each."""

    CLEAR_RUN = "clear-run"
    DECOY = "decoy"
    WORTH_THE_DETOUR = "worth-the-detour"
    DANGEROUS_JUNCTION = "dangerous-junction"
    NOT_WORTH_IT = "not-worth-it"
    TIME_AGAINST_RISK = "time-against-risk"
    JAM_CHECK = "jam-check"
    RAIN_TIPS_THE_BALANCE = "rain-tips-the-balance"
    NO_ESCAPE = "no-escape"
    SUN_ON_ONE_ROAD = "sun-on-one-road"


@dataclass(frozen=True)
class Trip:
    """A map's trip: two roads between one pair of spawn points.

    Attributes:
        template: The map's template name, such as "town05".
        start_spawn: The spawn point index the trip starts at.
        end_spawn: The spawn point index it ends at.
        quick: The junctions only the quick road passes.
        detour: The junctions only the detour passes.
    """

    template: str
    start_spawn: int
    end_spawn: int
    quick: tuple[int, ...]
    detour: tuple[int, ...]

    def road_of(self, graph: WorldRoadGraph, route: PlannerComputedWaypoints) -> str:
        """Which road a route takes: the quick road, the detour, or some other."""
        passed = {graph.get_segment(step.segment_id).junction_id for step in route.steps}
        if passed.issuperset(self.quick) and passed.isdisjoint(self.detour):
            return QUICK
        if passed.issuperset(self.detour) and passed.isdisjoint(self.quick):
            return DETOUR
        return OTHER


@dataclass(frozen=True)
class StudyScenario:
    """One scenario of the study.

    Attributes:
        name: The forecast's name, such as "event-crowd".
        condition: The condition it stands for, such as "crowds".
        story: What its planned routes must show.
        trip: Its map's trip.
        recipe: Its forecast, with the study's signal lead.
        same_crowd_as: Another scenario that must forecast the same pedestrians and red-light runners, or "".
    """

    name: str
    condition: str
    story: Story
    trip: Trip
    recipe: WorldHazardProbability
    same_crowd_as: str = ""

    def graph(self, recipe: WorldHazardProbability | None = None) -> WorldRoadGraph:
        """The scenario's map with its forecast, or with another forecast, applied."""
        graph = WorldRoadGraph.from_template(self.trip.template)
        World.forecast(graph, recipe or self.recipe)
        return graph


def modes() -> list[RouteMode]:
    """The drivers the study compares."""
    return [RouteMode(mode) for mode in STUDY.modes]


def seeds() -> list[int]:
    return list(STUDY.seeds)


def planner_settings():
    """The planner's `risk_scale` and `hazard_weights` on the study's scenarios."""
    return STUDY.planner


def duration_s() -> float:
    """How many seconds of hazards a study scenario is rolled for."""
    return float(STUDY.duration_s)


def names() -> list[str]:
    """The study's scenarios, in the order of `study.yaml`."""
    return [name for name, _ in STUDY.scenarios.items()]


def trip(template: str) -> Trip:
    """The trip of a map.

    Raises:
        LabError: If `study.yaml` gives the map no trip.
    """
    values = dict(STUDY.trips.items()).get(template)
    if values is None:
        raise LabError(f"study.yaml has no trip on {template}.")
    return Trip(template, int(values.start_spawn), int(values.end_spawn), tuple(values.quick), tuple(values.detour))


def scenario(name: str) -> StudyScenario | None:
    """The study's scenario of this name, or None if the study has none.

    Raises:
        LabError: If its story is not one of `Story`.
    """
    values = dict(STUDY.scenarios.items()).get(name)
    if values is None:
        return None
    settings = dict(values.items())
    try:
        story = Story(values.story)
    except ValueError:
        raise LabError(f"{name}: unknown story {values.story}.",
                       f"Use any of {', '.join(story.value for story in Story)}.") from None
    recipe = replace(WorldHazardProbability.from_settings(name, values.forecast),
                     signal_lead_s=float(STUDY.signal_lead_s))
    return StudyScenario(name, str(values.condition), story, trip(values.map), recipe, settings.get("same_crowd_as", ""))
