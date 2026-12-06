"""Traffic as the driver deals with it, as plain geometry with no simulator.

The driver follows a vehicle ahead in its lane, stops for a vehicle that is
about to cross its path, and stops at a red light. This module also keeps
each traffic car's place on its itinerary.

Angles and positions follow CARLA's frame, as in `controller`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ...core.models.world_road_graph import RoadSegment, WorldRoadGraph
from ...core.utilities.config import CONFIG
from ...core.utilities.text_enum import TextEnum
from ..planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from .controller import RouteFollower, RouteWindow

SETTINGS = CONFIG.driver.runner.traffic
START_TOLERANCE_M = 1e-6


@dataclass(frozen=True)
class Vehicle:
    """Another vehicle at one moment.

    Attributes:
        x: Its center.
        yaw_deg: The direction of its length.
        vx: Its velocity, in m/s.
    """

    x: float
    y: float
    yaw_deg: float
    vx: float
    vy: float
    half_length_m: float
    half_width_m: float

    @property
    def speed_mps(self) -> float:
        return math.hypot(self.vx, self.vy)

    def circles(self, after_s: float = 0.0) -> list[tuple[float, float, float]]:
        """Its body as circles of its half width along its length, as (x, y, radius).

        Args:
            after_s: Seconds from now, if it keeps its velocity.
        """
        x = self.x + self.vx * after_s
        y = self.y + self.vy * after_s
        reach_m = max(0.0, self.half_length_m - self.half_width_m)
        count = 1 + math.ceil(2.0 * reach_m / self.half_width_m) if reach_m > 0.0 else 1
        yaw = math.radians(self.yaw_deg)
        circles = []
        for index in range(count):
            along_m = -reach_m + 2.0 * reach_m * index / (count - 1) if count > 1 else 0.0
            circles.append((x + along_m * math.cos(yaw), y + along_m * math.sin(yaw), self.half_width_m))
        return circles


@dataclass(frozen=True)
class VehicleAhead:
    """A vehicle in the car's path.

    Attributes:
        gap_m: Meters along the route from the car's center to the nearest part of the vehicle.
        along_mps: The vehicle's speed along the route there, never below 0.
    """

    gap_m: float
    along_mps: float

    def stops_m(self, braking_mps2: float) -> float:
        """Meters along the route to where the vehicle would stand if it braked now."""
        return self.gap_m + self.along_mps ** 2 / (2.0 * braking_mps2)


def vehicle_ahead(window: RouteWindow, vehicle: Vehicle, half_width_m: float) -> VehicleAhead | None:
    """Where a vehicle is in the car's path, or None if no part of it is.

    The path for vehicles is narrower than a lane, so a vehicle in the next
    lane is outside it.
    """
    if window.place(vehicle.x, vehicle.y, vehicle.half_length_m, half_width_m) is None:
        return None
    nearest = None
    for x, y, radius in vehicle.circles():
        placed = window.place(x, y, radius, half_width_m)
        if placed is None:
            continue
        ahead_m, heading_deg = placed
        if nearest is None or ahead_m - radius < nearest.gap_m:
            heading = math.radians(heading_deg)
            along_mps = vehicle.vx * math.cos(heading) + vehicle.vy * math.sin(heading)
            nearest = VehicleAhead(ahead_m - radius, max(0.0, along_mps))
    return nearest


def following_room(window: RouteWindow, vehicles: list[Vehicle], half_width_m: float,
                   braking_mps2: float) -> float | None:
    """Meters along the route to the nearest point where a vehicle in the path would stop if it braked now.

    A vehicle ahead counts as an obstacle at that point, so the stopping rule
    that keeps the car short of a pedestrian also gives it a following speed.

    Args:
        window: The route ahead of the car.
        vehicles: The vehicles the driver sees.
        half_width_m: Half the width of the path for vehicles.
        braking_mps2: The braking a vehicle ahead is taken to be capable of.

    Returns:
        The distance from the car's center, or None with no vehicle in the path.
    """
    found = [vehicle_ahead(window, vehicle, half_width_m) for vehicle in vehicles]
    stops = [ahead.stops_m(braking_mps2) for ahead in found if ahead is not None]
    return min(stops) if stops else None


def crosses(heading_deg: float, route_heading_deg: float) -> bool:
    """Whether a heading crosses the route's: neither along it nor against it."""
    turn_deg = abs((heading_deg - route_heading_deg + 180.0) % 360.0 - 180.0)
    return SETTINGS.crossing_deg[0] <= turn_deg <= SETTINGS.crossing_deg[1]


def vehicle_crossing(window: RouteWindow, vehicle: Vehicle, half_width_m: float, horizon_s: float,
                     step_s: float) -> float | None:
    """Meters along the route to the nearest point where a vehicle is about to cross the car's path.

    A moving vehicle is predicted along its velocity, and counts only where
    its heading crosses the route's. A vehicle driving along the route or
    against it is left to `vehicle_ahead`, so an oncoming car on a curve,
    whose straight prediction cuts the car's lane, does not stop the car.

    Args:
        window: The route ahead of the car.
        vehicle: A vehicle the driver sees.
        half_width_m: Half the width of the path for vehicles.
        horizon_s: How far ahead to predict. 0 predicts nothing.
        step_s: The time between predicted positions.

    Returns:
        The distance from the car's center, or None if the vehicle is not about to cross.
    """
    if vehicle.speed_mps < SETTINGS.moving_above_mps or not window.pieces:
        return None
    heading_deg = math.degrees(math.atan2(vehicle.vy, vehicle.vx))
    sampled = window.headings_deg[::SETTINGS.heading_sample_every] + window.headings_deg[-1:]
    if not any(crosses(heading_deg, route_heading_deg) for route_heading_deg in sampled):
        return None
    steps = int(horizon_s / step_s + 1e-9) if horizon_s > 0 else 0
    nearest = None
    for step in range(1, steps + 1):
        for x, y, radius in vehicle.circles(step * step_s):
            placed = window.place(x, y, radius, half_width_m)
            if placed is None or not crosses(heading_deg, placed[1]):
                continue
            if nearest is None or placed[0] - radius < nearest:
                nearest = placed[0] - radius
    return nearest


def crossing_room(window: RouteWindow, vehicles: list[Vehicle], half_width_m: float, horizon_s: float,
                  step_s: float) -> float | None:
    """The nearest `vehicle_crossing` of several vehicles, or None if none is about to cross."""
    found = [vehicle_crossing(window, vehicle, half_width_m, horizon_s, step_s) for vehicle in vehicles]
    found = [distance for distance in found if distance is not None]
    return min(found) if found else None


class LightState(TextEnum):
    """What a traffic light shows. A light that is off or unknown reads as green."""

    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


@dataclass(frozen=True)
class StopLine:
    """Where the route enters a junction lane that a traffic light controls.

    Attributes:
        along_m: Meters along the route to the start of the junction lane.
        segment_id: The junction lane.
    """

    along_m: float
    segment_id: str


def stop_lines(graph: WorldRoadGraph, route: PlannerComputedWaypoints, follower: RouteFollower) -> list[StopLine]:
    """The stop lines on a route, in driving order. A route that starts inside a junction lane has none there.

    Args:
        graph: The world, which names the lanes whose lights are in force.
        route: The route.
        follower: The same route as a line, for the distance along it to each line.
    """
    lines = []
    along_m = 0.0
    for step, stretch in zip(route.steps, follower.stretches):
        if graph.has_signal(step.segment_id) and step.start_offset_m <= START_TOLERANCE_M and along_m > 0.0:
            lines.append(StopLine(along_m, step.segment_id))
        along_m = stretch.end_m
    return lines


class RedLightStop:
    """The driver's decision at one stop line, kept from tick to tick.

    While the light is red the line is an obstacle. On yellow it is an
    obstacle if the car can stop before it at its planned braking, or if it
    cannot reach the line within the yellow time at its speed. That choice
    holds until the light changes, so the car neither brakes late nor lets
    go of the brake halfway.
    """

    def __init__(self, line: StopLine):
        self.line = line
        self.stopping_on_yellow: bool | None = None
        self.front_before_m: float | None = None

    def observe(self, state: LightState, progress_m: float, speed_mps: float, half_length_m: float,
                deceleration_mps2: float) -> tuple[float | None, bool]:
        """Decide for one tick.

        Args:
            state: What the line's light shows.
            progress_m: The car's distance along the route.
            speed_mps: The car's speed.
            half_length_m: Half the car's length.
            deceleration_mps2: The braking the driver plans with.

        Returns:
            Meters the car's center may still travel before it must stand, with
            its front `stop_line_m` short of the line, or None if it may pass;
            and whether the car's front crossed the line on this tick while
            the light was red.
        """
        front_m = self.line.along_m - progress_m - half_length_m
        before_m = self.front_before_m
        self.front_before_m = front_m
        entered_on_red = state is LightState.RED and before_m is not None and before_m >= 0.0 > front_m
        if state is not LightState.YELLOW:
            self.stopping_on_yellow = None
        if front_m < 0.0 or state is LightState.GREEN:
            return None, entered_on_red
        room_m = front_m - SETTINGS.stop_line_m
        if state is LightState.YELLOW:
            if self.stopping_on_yellow is None:
                stops = speed_mps ** 2 / (2.0 * deceleration_mps2) <= room_m
                clears = front_m <= speed_mps * SETTINGS.yellow_s
                self.stopping_on_yellow = stops or not clears
            if not self.stopping_on_yellow:
                return None, entered_on_red
        return room_m, entered_on_red


def seconds_to_line(line: StopLine, state: LightState, progress_m: float, speed_mps: float,
                    half_length_m: float) -> float | None:
    """Seconds until the car's front reaches a stop line at its speed.

    None if the car will not enter now: its light is red, it is past the line, or it is not moving.
    """
    front_m = line.along_m - progress_m - half_length_m
    if front_m < 0.0 or state is LightState.RED or speed_mps < SETTINGS.moving_above_mps:
        return None
    return front_m / speed_mps


def runner_due(start_s: float, trigger_s: float | None, give_up_s: float | None, now_s: float,
               arrival_s: float | None) -> bool:
    """Whether a red-light runner runs the next red of its light.

    Args:
        start_s: The runner's start time.
        trigger_s: For a runner that waits for the car, how close in seconds the car must be to its junction.
        give_up_s: How long after its start a waiting runner stops waiting.
        now_s: The run's clock.
        arrival_s: Seconds until the car enters the runner's junction, or None if it is not about to.
    """
    if now_s < start_s:
        return False
    if trigger_s is None or (give_up_s is not None and now_s >= start_s + give_up_s):
        return True
    return arrival_s is not None and arrival_s <= trigger_s


class ItineraryProgress:
    """A traffic car's place on its itinerary, followed by the lane ends it passes."""

    def __init__(self, graph: WorldRoadGraph, itinerary: tuple[str, ...]):
        self.graph = graph
        self.itinerary = itinerary
        self.index = 0

    @property
    def segment(self) -> RoadSegment:
        return self.graph.get_segment(self.itinerary[self.index])

    def passed(self, segment_id: str) -> bool:
        """Whether the car has driven past a segment of its itinerary."""
        return segment_id in self.itinerary[:self.index]

    def advance(self, x: float, y: float) -> bool:
        """Move on to the next segment if the car is at the end of this one. Returns whether it moved on."""
        if self.index + 1 >= len(self.itinerary):
            return False
        end = self.segment.point_at(self.segment.length_m)
        if math.hypot(x - end[0], y - end[1]) > SETTINGS.lane_end_reach_m:
            return False
        self.index += 1
        return True

    def path_ahead(self) -> list[tuple[float, float, float]]:
        """The points that pin the car's next turns: one near the end of each junction lane ahead.

        Traffic Manager takes the branch that leads to its next path point,
        so one point per junction lane names every turn.
        """
        points = []
        for sid in self.itinerary[self.index + 1:]:
            segment = self.graph.get_segment(sid)
            if segment.in_junction:
                points.append(segment.point_at(max(0.0, segment.length_m - SETTINGS.path_point_before_end_m)))
                if len(points) == SETTINGS.path_points_ahead:
                    break
        return points
