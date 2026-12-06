"""The admission check: a study scenario is built only if its planned routes show its story.

    clear-run, decoy                  both drivers drive the quick road at the same speeds
    worth-the-detour                  naive on the quick road, risk-aware on the detour
    dangerous-junction                the same, on roads with no traffic, with every hotspot on the quick road
    rain-tips-the-balance             the same, and risk-aware stays on the quick road without the weather
    sun-on-one-road                   the same, and risk-aware stays on the quick road at noon
    not-worth-it, no-escape           both on the quick road, risk-aware slower on some lane
    time-against-risk                 naive on the detour, risk-aware on the quick road
    jam-check                         both on the detour
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable

from pyotter.core import WorldRoadGraph
from pyotter.modules.planner import PlannerComputedWaypoints, RouteMode

from . import study
from .console import LabError
from .study import DETOUR, QUICK, STUDY, Story, StudyScenario

Plan = Callable[[WorldRoadGraph, RouteMode], PlannerComputedWaypoints]

# The road the naive driver and the risk-aware driver must each take.
ROADS = {
    Story.CLEAR_RUN: (QUICK, QUICK),
    Story.DECOY: (QUICK, QUICK),
    Story.WORTH_THE_DETOUR: (QUICK, DETOUR),
    Story.DANGEROUS_JUNCTION: (QUICK, DETOUR),
    Story.RAIN_TIPS_THE_BALANCE: (QUICK, DETOUR),
    Story.SUN_ON_ONE_ROAD: (QUICK, DETOUR),
    Story.NOT_WORTH_IT: (QUICK, QUICK),
    Story.NO_ESCAPE: (QUICK, QUICK),
    Story.TIME_AGAINST_RISK: (DETOUR, QUICK),
    Story.JAM_CHECK: (DETOUR, DETOUR),
}
SAME_SPEEDS = (Story.CLEAR_RUN, Story.DECOY)
SLOWER = (Story.NOT_WORTH_IT, Story.NO_ESCAPE)


@dataclass(frozen=True)
class Admission:
    """What the planner makes of one study scenario.

    Attributes:
        scenario: The scenario.
        naive: The naive driver's route.
        aware: The risk-aware driver's route.
        roads: The road each of the two takes.
        slowed: How many lanes the risk-aware driver drives below the naive driver's speed.
        problems: Where the routes do not show the story. Empty if they do.
    """

    scenario: StudyScenario
    naive: PlannerComputedWaypoints
    aware: PlannerComputedWaypoints
    roads: tuple[str, str]
    slowed: int
    problems: tuple[str, ...]


def check(scenario: StudyScenario, plan: Plan) -> Admission:
    """Plan a scenario's trip for both drivers and compare the routes with its story.

    Args:
        scenario: The scenario to check.
        plan: Plans the scenario's trip on a graph, one way.
    """
    graph = scenario.graph()
    naive, aware = plan(graph, RouteMode.NAIVE), plan(graph, RouteMode.RISK_AWARE)
    trip, story = scenario.trip, scenario.story
    roads = (trip.road_of(graph, naive), trip.road_of(graph, aware))
    slowed = _slowed(naive, aware)
    problems = []
    for driver, road, wanted in zip(("naive", "risk-aware"), roads, ROADS[story]):
        if road != wanted:
            problems.append(f"the {driver} driver takes the {_road(road)}, and the story needs the {_road(wanted)}")
    same_lanes = [step.segment_id for step in naive.steps] == [step.segment_id for step in aware.steps]
    if story in SAME_SPEEDS and (slowed or not same_lanes):
        problems.append("the two drivers do not drive the same lanes at the same speeds")
    if story in SLOWER and not slowed:
        problems.append("the risk-aware driver is no slower than the naive driver on any lane")
    if story is Story.DANGEROUS_JUNCTION:
        problems += _not_a_dangerous_junction(scenario)
    calm = _without_the_tipping_condition(scenario)
    if calm is not None:
        calm_graph = scenario.graph(calm)
        road = trip.road_of(calm_graph, plan(calm_graph, RouteMode.RISK_AWARE))
        if road != QUICK:
            what = "without the weather" if story is Story.RAIN_TIPS_THE_BALANCE else "at noon"
            problems.append(f"{what} the risk-aware driver takes the {_road(road)}, so the condition does not tip the choice")
    if scenario.same_crowd_as:
        other = study.scenario(scenario.same_crowd_as)
        if other is None or _crowd(other) != _crowd(scenario):
            problems.append(f"its pedestrians and red-light runners are not those of {scenario.same_crowd_as}")
    return Admission(scenario, naive, aware, roads, slowed, tuple(problems))


def require(scenario: StudyScenario, plan: Plan) -> None:
    """Refuse a scenario whose planned routes do not show its story.

    Raises:
        LabError: Naming each way the routes differ from the story.
    """
    problems = check(scenario, plan).problems
    if problems:
        raise LabError(f"{scenario.name} does not show its story, {scenario.story.value}: {'; '.join(problems)}.",
                       "Change its forecast in study.yaml. `uv run otter study check` shows every scenario's routes.")


def _slowed(naive: PlannerComputedWaypoints, aware: PlannerComputedWaypoints) -> int:
    """How many lanes the risk-aware driver drives below the naive driver's speed.

    On a lane the naive driver does not drive, the comparison is with the naive driver's top speed.
    """
    speeds = {step.segment_id: step.target_speed_kmh for step in naive.steps}
    top = max(speeds.values())
    return sum(1 for step in aware.steps
               if step.target_speed_kmh < speeds.get(step.segment_id, top) - STUDY.same_speed_kmh)


def _not_a_dangerous_junction(scenario: StudyScenario) -> list[str]:
    """Where a forecast is not empty roads with its hotspots on junctions that only the quick road passes."""
    recipe = scenario.recipe
    problems = []
    if recipe.traffic_per_km > 0.0:
        problems.append("its roads have traffic, and the story needs empty roads")
    marked = {junction for junction, _ in recipe.hotspots + recipe.runner_hotspots}
    if not marked:
        problems.append("it names no dangerous junction")
    elif not marked.issubset(scenario.trip.quick) or recipe.road_hotspots or recipe.traffic_hotspots:
        problems.append("it has a hotspot that is not on a junction only the quick road passes")
    return problems


def _without_the_tipping_condition(scenario: StudyScenario):
    """The scenario's forecast without the condition its story says tips the choice, or None for other stories."""
    if scenario.story is Story.RAIN_TIPS_THE_BALANCE:
        return replace(scenario.recipe, conditions=())
    if scenario.story is Story.SUN_ON_ONE_ROAD:
        return replace(scenario.recipe, time_of_day_h=float(STUDY.noon_h))
    return None


def _crowd(scenario: StudyScenario) -> tuple:
    recipe = scenario.recipe
    return (scenario.trip, recipe.pedestrians_per_km_s, recipe.junction_factor, recipe.hotspots, recipe.road_hotspots,
            recipe.ahead_on_road, recipe.ahead_in_junction, recipe.red_light_runs_per_junction_s,
            recipe.runner_hotspots, recipe.runners_ahead)


def _road(road: str) -> str:
    return {QUICK: "quick road", DETOUR: "detour"}.get(road, "road that is neither the quick road nor the detour")
