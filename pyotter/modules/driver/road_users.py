"""The other road users of a run: where a pedestrian event walks, and its path in a run's telemetry.

Angles and positions follow CARLA's frame, as in `controller`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ...core.models.world_road_graph import RoadSegment, WorldRoadGraph
from ...core.utilities.config import CONFIG
from .models.driving_scenario_telemetry import DrivingScenarioTelemetry, Signal, TelemetryEvent, TelemetryEventKind
from .models.road_user_track import RoadUserTrack

WALKER = CONFIG.driver.runner.walker


@dataclass(frozen=True)
class WalkerPath:
    """Where a pedestrian event's walker starts and which way it walks.

    The walker starts to the right of the lane, faces across it, and walks
    straight to the left at the configured speed.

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


def walker_path(segment: RoadSegment, offset_m: float) -> WalkerPath:
    """The walk of a pedestrian event at `offset_m` along `segment`."""
    x, y, z = segment.point_at(offset_m)
    heading = math.radians(segment.heading_at(offset_m))
    right_x = -math.sin(heading)
    right_y = math.cos(heading)
    return WalkerPath(
        x=x + right_x * WALKER.start_off_m,
        y=y + right_y * WALKER.start_off_m,
        z=z,
        direction_x=-right_x,
        direction_y=-right_y,
        yaw_deg=math.degrees(heading) - 90.0,
        speed_mps=WALKER.speed_mps,
        duration_s=WALKER.walk_m / WALKER.speed_mps,
    )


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
