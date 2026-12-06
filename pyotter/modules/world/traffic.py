"""Private helpers of the world module: the random draws that make a run's traffic cars.

Every choice a traffic car makes in a run is drawn here, so the run itself
draws nothing: where each car starts, what it is, how fast it cruises, and
which way it turns at every branch.
"""

from __future__ import annotations

import math
import random
from dataclasses import replace

from ...core.models.world_hazard_library import RED_LIGHT_RUNNER, TRAFFIC
from ...core.models.world_road_graph import SegmentPosition, WorldRoadGraph
from ...core.utilities.config import CONFIG
from .models.world_hazard_spawns import EventSpawn, TrafficCar
from .utilities import WORLD_SCOPE, random_stream

SETTINGS = CONFIG.world.traffic
SIGNAL_LEAD = "signal_lead"
RUNNERS = CONFIG.world.red_light_runners


def roll_traffic_level(graph: WorldRoadGraph, seed: int) -> float:
    """The share of the forecast density that a run has, drawn evenly from 1 plus or minus the variability."""
    draw = random_stream(seed, WORLD_SCOPE, TRAFFIC).random()
    return 1.0 + (2.0 * draw - 1.0) * graph.traffic_variability


def roll_signal_leads(graph: WorldRoadGraph, seed: int) -> tuple[tuple[int, float], ...]:
    """How long the traffic lights of each junction have run when the car starts, as (junction id, seconds).

    Each junction with lights in force draws its own time, evenly from 0 to
    the forecast's lead, from its own stream. Empty for a forecast with no lead.
    """
    if not graph.signal_lead_s:
        return ()
    junctions = sorted({graph.get_segment(sid).junction_id for sid in graph.signal_lanes})
    return tuple((junction, random_stream(seed, f"junction {junction}", SIGNAL_LEAD).random() * graph.signal_lead_s)
                 for junction in junctions)


def roll_traffic(graph: WorldRoadGraph, seed: int, duration_s: float, level: float) -> list[TrafficCar]:
    """Place the traffic cars of a run and draw each one's speed, blueprint and turns.

    Cars start only outside junctions. A segment's stream places its cars, and
    each car's own stream draws the rest, so changing the forecast of one
    segment leaves the starts on every other segment unchanged.

    Returns:
        The cars, in order of segment id and then of offset.
    """
    cars = []
    for sid in sorted(graph.segments):
        if graph.segments[sid].in_junction:
            continue
        offsets = _start_offsets(graph, sid, random_stream(seed, sid, TRAFFIC), level)
        for index, offset_m in enumerate(offsets):
            stream = random_stream(seed, f"{sid}#{index}", TRAFFIC)
            cars.append(_car(graph, SegmentPosition(sid, offset_m), [sid], stream, SETTINGS.speed_factor, duration_s))
    return cars


def _start_offsets(graph: WorldRoadGraph, sid: str, stream: random.Random, level: float) -> list[float]:
    """Walk a segment from one end margin to the other, placing a car at each step.

    A step is the fixed headway plus an exponential draw. The mean step is the
    usable length over the cars the forecast expects on the whole segment, and
    the first car's place is drawn as the distance from a random point of such
    a row of cars to the next one, so the expected count matches the forecast.
    At densities too high for the headway, the cars stand one headway apart.
    """
    segment = graph.segments[sid]
    expected = segment.traffic_per_km * level * segment.length_m / 1000.0
    usable_m = segment.length_m - 2.0 * SETTINGS.end_margin_m
    if expected <= 0.0 or usable_m <= 0.0:
        return []
    mean_step_m = max(SETTINGS.headway_m, usable_m / expected)
    mean_extra_m = mean_step_m - SETTINGS.headway_m
    offsets = []
    in_headway = stream.random() < SETTINGS.headway_m / mean_step_m
    first_m = stream.random() * SETTINGS.headway_m
    if not in_headway:
        first_m = SETTINGS.headway_m - math.log(1.0 - stream.random()) * mean_extra_m
    offset_m = SETTINGS.end_margin_m + first_m
    while offset_m <= segment.length_m - SETTINGS.end_margin_m:
        offsets.append(offset_m)
        offset_m += SETTINGS.headway_m - math.log(1.0 - stream.random()) * mean_extra_m
    return offsets


def _car(graph: WorldRoadGraph, position: SegmentPosition, itinerary: list[str], stream: random.Random,
         speed_range, duration_s: float) -> TrafficCar:
    """Draw a car's speed and blueprint, then its turns from the end of the itinerary given."""
    low, high = speed_range
    speed_factor = low + stream.random() * (high - low)
    blueprint = SETTINGS.blueprints[int(stream.random() * len(SETTINGS.blueprints))]
    return TrafficCar(position, blueprint, speed_factor,
                      tuple(_extended(graph, itinerary, position.offset_m, stream, duration_s)))


def _extended(graph: WorldRoadGraph, itinerary: list[str], offset_m: float, stream: random.Random,
              duration_s: float) -> list[str]:
    """Extend an itinerary until it is as long as a car could drive at the limit in the time given.

    At a branch the car picks a successor with a chance proportional to the
    forecast density of the road beyond it, so busy roads stay busy. One draw
    is taken per segment whether or not it branches.
    """
    itinerary = list(itinerary)
    drive_s = -offset_m / _limit_mps(graph, itinerary[0])
    for sid in itinerary:
        drive_s += graph.segments[sid].length_m / _limit_mps(graph, sid)
    while drive_s < duration_s:
        choices = sorted(set(graph.segments[itinerary[-1]].successors))
        draw = stream.random()
        if not choices:
            break
        chosen = _weighted(choices, [_density_beyond(graph, sid) for sid in choices], draw)
        itinerary.append(chosen)
        drive_s += graph.segments[chosen].length_m / _limit_mps(graph, chosen)
    return itinerary


def _limit_mps(graph: WorldRoadGraph, sid: str) -> float:
    return graph.segments[sid].speed_limit_kmh / 3.6


def _density_beyond(graph: WorldRoadGraph, sid: str) -> float:
    """The forecast density of a segment, or for a junction lane, of the roads it leads to."""
    segment = graph.segments[sid]
    if not segment.in_junction or not segment.successors:
        return segment.traffic_per_km
    beyond = [graph.segments[successor].traffic_per_km for successor in segment.successors]
    return sum(beyond) / len(beyond)


def _weighted(choices: list[str], weights: list[float], draw: float) -> str:
    """The choice a draw between 0 and 1 falls on. With no weight anywhere, every choice is as likely."""
    total = sum(weights)
    if total <= 0.0:
        return choices[min(int(draw * len(choices)), len(choices) - 1)]
    reached = 0.0
    for choice, weight in zip(choices, weights):
        reached += weight / total
        if draw < reached:
            return choice
    return choices[-1]


def with_runner_vehicles(graph: WorldRoadGraph, seed: int, duration_s: float,
                         events: list[EventSpawn]) -> list[EventSpawn]:
    """Give each red-light-runner event the car that runs the light.

    The car is born `world.red_light_runners.upstream_m` before the junction
    lane, along lanes that lead into it, and its itinerary continues past the
    junction. A lane's runner cars have their own stream, so they change no
    event's time or place.
    """
    predecessors = graph.predecessors()
    counts: dict[str, int] = {}
    result = []
    for event in events:
        if event.hazard_id != RED_LIGHT_RUNNER:
            result.append(event)
            continue
        sid = event.position.segment_id
        index = counts.get(sid, 0)
        counts[sid] = index + 1
        stream = random_stream(seed, f"{sid}#{index}", f"{RED_LIGHT_RUNNER}|vehicle")
        position, itinerary = _upstream(graph, predecessors, sid, RUNNERS.upstream_m, stream)
        vehicle = _car(graph, position, itinerary, stream, RUNNERS.speed_factor, duration_s)
        result.append(replace(event, position=SegmentPosition(sid, 0.0), vehicle=vehicle))
    return result


def _upstream(graph: WorldRoadGraph, predecessors: dict[str, tuple[str, ...]], sid: str, back_m: float,
              stream: random.Random) -> tuple[SegmentPosition, list[str]]:
    """The point a distance before a segment's start, and the segments driven from there to it.

    Where two lanes lead in, one is drawn. A lane with nothing leading in ends the walk at its start.
    """
    itinerary = [sid]
    while True:
        leading = predecessors[itinerary[0]]
        if not leading:
            return SegmentPosition(itinerary[0], 0.0), itinerary
        chosen = leading[min(int(stream.random() * len(leading)), len(leading) - 1)]
        itinerary.insert(0, chosen)
        length_m = graph.segments[chosen].length_m
        if back_m <= length_m:
            return SegmentPosition(chosen, length_m - back_m), itinerary
        back_m -= length_m
