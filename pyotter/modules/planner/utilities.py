"""Private helpers of the planner module: input checks, pricing, and the route search.

The search runs over nodes. Each segment has an entry node and an exit node
joined by a priced edge, and a connection from one segment to the next costs
nothing. Separate start and end nodes let a destination behind the origin on
the same segment be reached through a legal loop.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

from ...core.models.world_road_graph import RoadSegment, SegmentPosition, WorldRoadGraph
from ...core.utilities.bends import bend_radii, bend_speed_mps, speed_change_loss_s
from ...core.utilities.config import CONFIG
from .models.planner_computed_waypoints import RouteStep
from .models.planner_config import PlannerConfig

Node = tuple[str, str]
Edge = tuple[Node, float, "RouteStep | None"]

START: Node = ("query", "start")
END: Node = ("query", "end")
OFFSET_TOLERANCE_M = 1e-6


class PlanningError(ValueError):
    """Invalid input, or no legal route from the origin to the destination."""


def check_number(value: object, name: str, *, positive: bool = False) -> None:
    """Check that a value is a finite number of 0 or more, or above 0 with `positive`.

    Raises:
        PlanningError: If it is not.
    """
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not is_number or not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise PlanningError(f"invalid {name}: {value!r}")


def check_position(position: SegmentPosition, name: str, graph: WorldRoadGraph) -> None:
    if position.segment_id not in graph.segments:
        raise PlanningError(f"unknown {name} segment: {position.segment_id}")
    check_number(position.offset_m, f"{name} offset")
    if position.offset_m > graph.segments[position.segment_id].length_m + OFFSET_TOLERANCE_M:
        raise PlanningError(f"{name} offset is past the end of {position.segment_id}")


def check_config(config: PlannerConfig) -> None:
    if not config.candidate_speeds_kmh:
        raise PlanningError("the configuration needs at least one candidate speed")
    for speed in config.candidate_speeds_kmh:
        check_number(speed, "candidate speed", positive=True)
    check_number(config.reference_speed_kmh, "reference speed", positive=True)
    check_number(config.cautious_speed_kmh, "cautious speed", positive=True)
    check_number(config.exposure_baseline, "exposure baseline")
    check_number(CONFIG.planner.exposure_length_m, "exposure length", positive=True)
    check_number(CONFIG.planner.ahead_factor, "ahead factor")
    check_number(CONFIG.planner.traffic.k_ref, "traffic k_ref", positive=True)
    check_number(CONFIG.planner.traffic.signal_delay_s, "signal delay")
    check_number(CONFIG.planner.traffic.queue_delay_s, "queue delay")
    check_number(CONFIG.planner.traffic.stop_loss_s, "stop loss")
    for hazard_id, value in config.weights.items():
        check_number(value, f"weight of {hazard_id}")


def check_limits_verified(graph: WorldRoadGraph) -> None:
    unverified = sorted(sid for sid, segment in graph.segments.items() if not segment.speed_limit_verified)
    if unverified:
        raise PlanningError(f"speed limit is not verified: {unverified[0]}")


@dataclass(frozen=True)
class TrafficTime:
    """How a segment's bends, the forecast traffic and the traffic lights lengthen the drive over it.

    Attributes:
        follow: The chance that the car is held behind a traffic car, from 0 to 1.
        traffic_speed_kmh: The speed the car is held to when it is.
        entry_delay_s: The wait before entering the segment: at a traffic
            light, the mean wait at the light and for the queue before it.
        bends: The pieces of the segment that bend too tightly for its
            limit, each as (start_m, end_m, the speed the bend allows in m/s).
        bend_loss_s: The time lost by slowing from the segment's limit to
            its tightest bend and speeding up again.
    """

    follow: float
    traffic_speed_kmh: float
    entry_delay_s: float
    bends: tuple[tuple[float, float, float], ...] = ()
    bend_loss_s: float = 0.0

    def time_s(self, start_m: float, end_m: float, speed_kmh: float) -> float:
        """The time to drive a stretch at a chosen speed.

        A bend that allows less than the chosen speed is driven at the
        speed it allows. A stretch with a bend loses the bend loss whatever
        speed is chosen, since the car is taken to arrive at the limit, so
        a lower speed in the bend does not save it. Held behind traffic,
        the car drives at the traffic's speed where it chose a higher one.
        The entry delay counts on a stretch that starts at the start of
        the segment.
        """
        parts = self.driven(start_m, end_m, speed_kmh)
        free_s = sum(length_m / speed_mps for length_m, speed_mps in parts)
        if len(parts) > 1:
            free_s += self.bend_loss_s
        held = self.follow * max(0.0, speed_kmh / self.traffic_speed_kmh - 1.0)
        delay_s = self.entry_delay_s if start_m <= OFFSET_TOLERANCE_M else 0.0
        return free_s * (1.0 + held) + delay_s

    def driven(self, start_m: float, end_m: float, speed_kmh: float) -> list[tuple[float, float]]:
        """A stretch as the parts the car drives at one speed each, as (meters, m/s).

        The first part is what lies outside the bends, at the chosen speed.
        Each bend in the stretch follows, at the chosen speed or the speed
        the bend allows, whichever is lower.
        """
        speed_mps = speed_kmh / 3.6
        bends = []
        for bend_start_m, bend_end_m, bend_mps in self.bends:
            inside_m = min(end_m, bend_end_m) - max(start_m, bend_start_m)
            if inside_m > 0.0:
                bends.append((inside_m, min(speed_mps, bend_mps)))
        straight_m = end_m - start_m - sum(length_m for length_m, _ in bends)
        # A stretch that is all bend has no straight part: a rounding remainder would make
        # its time depend on the chosen speed.
        if straight_m < OFFSET_TOLERANCE_M:
            straight_m = 0.0
        return [(straight_m, speed_mps)] + bends


def traffic_times(graph: WorldRoadGraph, constants=None) -> dict[str, TrafficTime]:
    """Each segment's `TrafficTime` from the forecast, by segment id.

    On a road, the chance of being held is 1 - exp(-k / k_ref) for a forecast
    density k. A junction lane with a traffic light in force delays the car by
    the mean wait at a light, plus a wait per traffic car expected on the road
    into it. With no traffic and no signals a straight segment has no
    effect, and the time is the length over the speed. A segment's bends
    come from its centerline and `bends` in `config.yaml`, which the driver
    slows by too.

    The mean wait is `signal_delay_s` where the forecast does not give the
    light's cycle. Where it does, the car meets the light at an unknown point
    of the cycle: it arrives outside the green for a share (cycle - green) /
    cycle of the time, then waits half of that red time on average and loses
    `stop_loss_s` to stopping and starting.

    Args:
        graph: The world, with its forecast.
        constants: Anything with `k_ref`, `signal_delay_s`, `queue_delay_s` and
            `stop_loss_s`. Defaults to `planner.traffic` in `config.yaml`; the
            calibration passes the values it tries.
    """
    settings = constants or CONFIG.planner.traffic
    low, high = CONFIG.world.traffic.speed_factor
    changes = CONFIG.planner.speed_changes
    predecessors = graph.predecessors()
    times = {}
    for sid, segment in graph.segments.items():
        follow = 0.0 if segment.in_junction else 1.0 - math.exp(-segment.traffic_per_km / settings.k_ref)
        delay_s = 0.0
        if graph.has_signal(sid):
            delay_s = _signal_wait_s(graph, sid, settings) + settings.queue_delay_s * _cars_on_approach(graph, predecessors, sid)
        bends = _bends(segment)
        bend_loss_s = 0.0
        if bends:
            slowest_mps = min(bend_mps for _, _, bend_mps in bends)
            bend_loss_s = speed_change_loss_s(segment.speed_limit_kmh / 3.6, slowest_mps, changes.slowing_mps2,
                                              changes.speeding_up_mps2)
        times[sid] = TrafficTime(follow, 0.5 * (low + high) * segment.speed_limit_kmh, delay_s, bends, bend_loss_s)
    return times


def _bends(segment: RoadSegment) -> tuple[tuple[float, float, float], ...]:
    """The pieces of a segment's centerline whose bend allows less than its limit."""
    points = segment.centerline
    radii = bend_radii([(point.x, point.y, point.distance_m) for point in points])
    limit_mps = segment.speed_limit_kmh / 3.6
    pieces = []
    for index in range(len(points) - 1):
        bend_mps = bend_speed_mps(min(radii[index], radii[index + 1]))
        if bend_mps < limit_mps:
            pieces.append((points[index].distance_m, points[index + 1].distance_m, bend_mps))
    return tuple(pieces)


def _signal_wait_s(graph: WorldRoadGraph, sid: str, settings) -> float:
    """The mean wait at a signal lane's light."""
    cycle = graph.signal_cycle(sid)
    if cycle is None:
        return settings.signal_delay_s
    green_s, cycle_s = cycle
    stopped = (cycle_s - green_s) / cycle_s
    return stopped * (0.5 * (cycle_s - green_s) + settings.stop_loss_s)


def _cars_on_approach(graph: WorldRoadGraph, predecessors: dict[str, tuple[str, ...]], sid: str) -> float:
    """The traffic cars the forecast expects on the road into a junction lane, back to the junction before it."""
    cars = 0.0
    seen = set()
    pending = list(predecessors[sid])
    while pending:
        here = pending.pop()
        segment = graph.segments[here]
        if here in seen or segment.in_junction:
            continue
        seen.add(here)
        cars += segment.traffic_per_km * segment.length_m / 1000.0
        pending.extend(predecessors[here])
    return cars


def price_step(segment: RoadSegment, start_m: float, end_m: float, speed_kmh: float, hazard_score: float,
               config: PlannerConfig, traffic: TrafficTime | None = None) -> RouteStep:
    """Price one stretch of a segment at one speed.

    The penalty accrues per second of driving at the hazard score times
    (exposure baseline + (speed / reference speed) squared), where the
    speed in a bend is the bend's if that is lower than the chosen one.
    Traffic and traffic lights lengthen the time and leave the penalty as
    it is.
    """
    parts = [(end_m - start_m, speed_kmh / 3.6)] if traffic is None else traffic.driven(start_m, end_m, speed_kmh)
    penalty = 0.0
    for length_m, speed_mps in parts:
        speed_ratio = speed_mps * 3.6 / config.reference_speed_kmh
        penalty += hazard_score * (config.exposure_baseline + speed_ratio ** 2) * length_m / speed_mps
    time_s = (end_m - start_m) / (speed_kmh / 3.6) if traffic is None else traffic.time_s(start_m, end_m, speed_kmh)
    return RouteStep(segment.id, start_m, end_m, speed_kmh, time_s, penalty, hazard_score)


def cheapest_step(segment: RoadSegment, start_m: float, end_m: float, hazard_score: float, risk_scale: float,
                  config: PlannerConfig, traffic: TrafficTime | None = None) -> RouteStep:
    """Price a stretch at its cheapest speed. Equal costs prefer the shorter time, then the higher speed."""
    limit = segment.speed_limit_kmh
    speeds = {limit}
    for speed in config.candidate_speeds_kmh:
        if speed <= limit:
            speeds.add(speed)

    def preference(step: RouteStep) -> tuple[float, float, float]:
        cost = step.estimated_time_s + risk_scale * step.predicted_penalty
        return cost, step.estimated_time_s, -step.target_speed_kmh

    choices = [price_step(segment, start_m, end_m, speed, hazard_score, config, traffic) for speed in sorted(speeds)]
    return min(choices, key=preference)


def build_edges(graph: WorldRoadGraph, origin: SegmentPosition, destination: SegmentPosition,
                scores: dict[str, float], risk_scale: float, config: PlannerConfig,
                traffic: dict[str, TrafficTime]) -> dict[Node, list[Edge]]:
    """Build the search graph for one query.

    Args:
        traffic: Each segment's `TrafficTime`, from `traffic_times`.

    Returns:
        For each node, its outgoing edges as (next node, cost, the priced step
        or None for a free connection).
    """
    edges: dict[Node, list[Edge]] = {}

    def add_stretch(here: Node, there: Node, sid: str, start_m: float, end_m: float) -> None:
        step = cheapest_step(graph.segments[sid], start_m, end_m, scores[sid], risk_scale, config, traffic[sid])
        cost = step.estimated_time_s + risk_scale * step.predicted_penalty
        edges.setdefault(here, []).append((there, cost, step))

    # Sorted insertion makes equal-cost choices repeatable.
    for sid in sorted(graph.segments):
        segment = graph.segments[sid]
        add_stretch((sid, "in"), (sid, "out"), sid, 0.0, segment.length_m)
        for successor in sorted(set(segment.successors)):
            edges.setdefault((sid, "out"), []).append(((successor, "in"), 0.0, None))

    first = origin.segment_id
    last = destination.segment_id
    add_stretch(START, (first, "out"), first, origin.offset_m, graph.segments[first].length_m)
    add_stretch((last, "in"), END, last, 0.0, destination.offset_m)
    if first == last and destination.offset_m >= origin.offset_m:
        add_stretch(START, END, first, origin.offset_m, destination.offset_m)
    return edges


def cheapest_path(edges: dict[Node, list[Edge]]) -> list[RouteStep]:
    """Find the cheapest path from the start node to the end node, by Dijkstra's algorithm.

    Returns:
        The priced steps on the path, in driving order.

    Raises:
        PlanningError: If the end cannot be reached.
    """
    best_cost = {START: 0.0}
    arrived_by: dict[Node, tuple[Node, RouteStep | None]] = {}
    # The counter breaks ties between equal costs in the order nodes were found.
    queue = [(0.0, 0, START)]
    counter = 1
    done = set()
    while queue:
        cost, _, node = heapq.heappop(queue)
        if node in done:
            continue
        done.add(node)
        if node == END:
            break
        for neighbor, edge_cost, step in edges.get(node, ()):
            reached = cost + edge_cost
            if reached < best_cost.get(neighbor, math.inf):
                best_cost[neighbor] = reached
                arrived_by[neighbor] = (node, step)
                heapq.heappush(queue, (reached, counter, neighbor))
                counter += 1
    if END not in arrived_by:
        raise PlanningError("no legal route from the origin to the destination")

    steps = []
    node = END
    while node != START:
        node, step = arrived_by[node]
        if step is not None:
            steps.append(step)
    steps.reverse()
    return steps
