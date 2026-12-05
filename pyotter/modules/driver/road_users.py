"""The other road users of a run: where a pedestrian event walks, where a parked vehicle stands, how the
driver's sight rays are read, and each pedestrian's path in a run's telemetry.

Angles and positions follow CARLA's frame, as in `controller`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ...core.models.world_road_graph import RoadSegment, WorldRoadGraph
from ...core.utilities.config import CONFIG
from ..world.models.world_hazard_spawns import ParkedVehicle, PedestrianMotion, WalkerBehavior
from .controller import box_gap
from .models.driving_scenario_telemetry import DrivingScenarioTelemetry, Signal, TelemetryEvent, TelemetryEventKind
from .models.road_user_track import RoadUserTrack

WALKER = CONFIG.driver.runner.walker
SIGHT = CONFIG.driver.runner.sight


@dataclass(frozen=True)
class WalkerPath:
    """Where a pedestrian event's walker starts and which way it walks, in a straight line at one speed.

    Attributes:
        x: Start position, on the road surface.
        direction_x: Unit vector of the walk.
        yaw_deg: The walker's heading.
        duration_s: How long the walk lasts before the walker is removed.
    """

    x: float
    y: float
    z: float
    direction_x: float
    direction_y: float
    yaw_deg: float
    speed_mps: float
    duration_s: float

    def point_at(self, elapsed_s: float) -> tuple[float, float, float]:
        """Where the walker is after walking for `elapsed_s` seconds."""
        walked_m = self.speed_mps * min(max(elapsed_s, 0.0), self.duration_s)
        return self.x + self.direction_x * walked_m, self.y + self.direction_y * walked_m, self.z


def walker_path(segment: RoadSegment, offset_m: float, motion: PedestrianMotion | None = None) -> WalkerPath:
    """The walk of a pedestrian event at `offset_m` along `segment`.

    Every walker starts to the right of the lane. A crossing walker faces
    across the lane, one that walks along faces along it, and a standing
    walker faces the lane with no speed and stays for the rest of the run.
    """
    motion = motion or PedestrianMotion()
    x, y, z = segment.point_at(offset_m)
    heading_deg = segment.heading_at(offset_m)
    heading = math.radians(heading_deg)
    right_x = -math.sin(heading)
    right_y = math.cos(heading)
    speed_mps = WALKER.speed_mps if motion.speed_mps is None else motion.speed_mps
    if motion.behavior == WalkerBehavior.WALK_ALONG:
        sign = -1.0 if motion.against_traffic else 1.0
        direction_x = sign * math.cos(heading)
        direction_y = sign * math.sin(heading)
        yaw_deg = heading_deg + (180.0 if motion.against_traffic else 0.0)
        duration_s = WALKER.walk_along_m / speed_mps
    else:
        direction_x = -right_x
        direction_y = -right_y
        yaw_deg = heading_deg - 90.0
        duration_s = WALKER.walk_m / speed_mps
    if motion.behavior == WalkerBehavior.STAND:
        speed_mps = 0.0
        duration_s = math.inf
    start_off_m = WALKER.start_off_m if motion.start_off_m is None else motion.start_off_m
    return WalkerPath(
        x=x + right_x * start_off_m,
        y=y + right_y * start_off_m,
        z=z,
        direction_x=direction_x,
        direction_y=direction_y,
        yaw_deg=yaw_deg,
        speed_mps=speed_mps,
        duration_s=duration_s,
    )


def car_triggers(trigger_m: float, walker_x: float, walker_y: float, car_x: float, car_y: float,
                 car_yaw_deg: float) -> bool:
    """Whether a waiting walker is ahead of the car's center and within `trigger_m` of it."""
    dx = walker_x - car_x
    dy = walker_y - car_y
    yaw = math.radians(car_yaw_deg)
    ahead_m = dx * math.cos(yaw) + dy * math.sin(yaw)
    return ahead_m > 0.0 and math.hypot(dx, dy) <= trigger_m


@dataclass(frozen=True)
class Footprint:
    """A rectangle on the ground, such as a vehicle seen from above.

    Attributes:
        x: Its center.
        yaw_deg: The direction of its length.
        half_length_m: Half its extent along `yaw_deg`.
        half_width_m: Half its extent across it.
    """

    x: float
    y: float
    z: float
    yaw_deg: float
    half_length_m: float
    half_width_m: float

    def local(self, x: float, y: float) -> tuple[float, float]:
        """A map point in the rectangle's own frame, as (along its length, to its right)."""
        yaw = math.radians(self.yaw_deg)
        dx = x - self.x
        dy = y - self.y
        along = dx * math.cos(yaw) + dy * math.sin(yaw)
        right = -dx * math.sin(yaw) + dy * math.cos(yaw)
        return along, right


def parked_footprint(segment: RoadSegment, parked: ParkedVehicle) -> Footprint:
    """Where a parked vehicle stands: `right_m` to the right of the lane center, facing the driving direction."""
    x, y, z = segment.point_at(parked.position.offset_m)
    heading_deg = segment.heading_at(parked.position.offset_m)
    heading = math.radians(heading_deg)
    return Footprint(
        x=x - math.sin(heading) * parked.right_m,
        y=y + math.cos(heading) * parked.right_m,
        z=z,
        yaw_deg=heading_deg,
        half_length_m=parked.half_length_m,
        half_width_m=parked.half_width_m,
    )


@dataclass(frozen=True)
class RayHit:
    """Where a sight ray from the driver met the scene, and the semantic label of what it met."""

    label: str
    x: float
    y: float
    z: float


@dataclass(frozen=True)
class SightRay:
    """A ray from the driver's eye to the center of a road user, with what it needs to read its hits.

    Attributes:
        car: The car as (x, y, yaw_deg).
        half_length_m: Half the car's length, to recognize hits on the car's own body.
        half_width_m: Half the car's width.
        target: The road user's center, as (x, y).
        target_radius_m: The road user's radius, to recognize hits on its own body.
    """

    car: tuple[float, float, float]
    half_length_m: float
    half_width_m: float
    target: tuple[float, float]
    target_radius_m: float


def worth_sighting(car: tuple[float, float, float], target: tuple[float, float], reach_m: float) -> bool:
    """Whether a road user is near enough, and not so far behind the car, that the driver looks for it."""
    x, y, yaw_deg = car
    dx = target[0] - x
    dy = target[1] - y
    if math.hypot(dx, dy) > reach_m:
        return False
    yaw = math.radians(yaw_deg)
    ahead_m = dx * math.cos(yaw) + dy * math.sin(yaw)
    return ahead_m >= -SIGHT.behind_m


def sight_blocked(ray: SightRay, hits: list[RayHit]) -> bool:
    """Whether anything that blocks sight lies on the ray, other than the car's own body and the road user's.

    Only the labels in the configured `blocking_labels` block sight: thin
    things such as poles and signs, the road surface, and other pedestrians do not.
    """
    blocking = set(SIGHT.blocking_labels)
    for hit in hits:
        if hit.label not in blocking:
            continue
        on_car = box_gap(*ray.car, ray.half_length_m, ray.half_width_m, hit.x, hit.y, 0.0) <= SIGHT.body_margin_m
        on_target = math.dist((hit.x, hit.y), ray.target) <= ray.target_radius_m + SIGHT.body_margin_m
        if not on_car and not on_target:
            return True
    return False


def road_users_of(telemetry: DrivingScenarioTelemetry, graph: WorldRoadGraph) -> list[RoadUserTrack]:
    """The recorded road users of a run, or, for a run recorded without them, their rebuilt paths."""
    if telemetry.road_users:
        return telemetry.road_users
    return rebuilt_road_users(telemetry, graph)


def rebuilt_road_users(telemetry: DrivingScenarioTelemetry, graph: WorldRoadGraph) -> list[RoadUserTrack]:
    """Rebuild each started pedestrian's walk from the run's events, sampled on the run's ticks.

    A walker is placed with this version's walker settings. A run driven with
    other settings gets paths that differ from where its walkers were.
    """
    times = telemetry.signals[Signal.TIME_S]
    if not times:
        return []
    tracks = []
    for started, ended_s in _walks(telemetry.events, times[-1]):
        segment = graph.get_segment(started.detail["segment_id"])
        path = walker_path(segment, started.detail["offset_m"])
        last_s = min(ended_s, started.time_s + path.duration_s)
        track = RoadUserTrack(kind=started.detail.get("hazard_id", "pedestrian"), detail=dict(started.detail),
                              rebuilt=True)
        for time_s in times:
            if started.time_s <= time_s <= last_s:
                x, y, z = path.point_at(time_s - started.time_s)
                track.add_sample(time_s, x, y, z, path.yaw_deg)
        if len(track):
            tracks.append(track)
    return tracks


def _walks(events: list[TelemetryEvent], run_end_s: float) -> list[tuple[TelemetryEvent, float]]:
    """Each started hazard with the time it ended, or the end of the run if it never did.

    A start is paired with the first later end that has the same detail.
    """
    walks = []
    ends = [event for event in events if event.kind == TelemetryEventKind.HAZARD_ENDED]
    for event in events:
        if event.kind != TelemetryEventKind.HAZARD_STARTED:
            continue
        ended_s = run_end_s
        for end in ends:
            if end.detail == event.detail and end.time_s >= event.time_s:
                ended_s = end.time_s
                ends.remove(end)
                break
        walks.append((event, ended_s))
    return walks
