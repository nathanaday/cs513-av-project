"""Close calls of a run: where the car had to brake hard to stay clear of a road user, and how hard.

A run records, at every tick, the road user the driver must stay clear of and
the room the car has left to it. A close call is a stretch in which keeping
the safety's minimum gap from that road user would take more braking than the
safety's comfort threshold. Its severity is the braking needed, when it
begins, to avoid touching the road user.
"""

from __future__ import annotations

import math

from ...core.models.driving_safety_req import DrivingSafetyReq
from ...core.models.world_hazard_library import PEDESTRIAN
from ...core.utilities.config import CONFIG
from .controller import SpeedControl, road_grip
from .models.close_call import CloseCall, CloseCallLevel
from .models.driving_scenario_telemetry import ConflictKind, DrivingScenarioTelemetry, Signal, TelemetryEventKind
from .models.road_user_track import RoadUserTrack
from .traffic import Vehicle

SETTINGS = CONFIG.driver.evaluation.close_calls
WET_ROAD = "wet_road"


def braking_limit(telemetry: DrivingScenarioTelemetry) -> float:
    """The car's deceleration at full brake on the road of a run, which wetness lowers."""
    grip = road_grip(telemetry.conditions.get(WET_ROAD, 0.0))
    return SpeedControl(telemetry.driver, grip).braking_limit_mps2()


def braking_needed(telemetry: DrivingScenarioTelemetry, clearance_m: float = 0.0) -> list[float]:
    """The braking that stops the car short of the road user it must stay clear of, at each sample.

    Args:
        telemetry: The run.
        clearance_m: How far short of the road user to stop. 0 only avoids touching it.

    Returns:
        A deceleration in m/s2 per sample: 0 with no road user to stay clear of, or while the car stands still.
    """
    moving_above_mps = CONFIG.driver.evaluation.moving_above_mps
    speeds = telemetry.signals[Signal.SPEED_MPS]
    kinds = telemetry.signals[Signal.CONFLICT_KIND]
    rooms = telemetry.signals[Signal.CONFLICT_ROOM_M]
    needed = []
    for speed, kind, room_m in zip(speeds, kinds, rooms):
        if kind <= ConflictKind.NONE or speed < moving_above_mps:
            needed.append(0.0)
            continue
        needed.append(speed ** 2 / (2.0 * max(room_m - clearance_m, SETTINGS.least_room_m)))
    return needed


def find_close_calls(telemetry: DrivingScenarioTelemetry,
                     safety: DrivingSafetyReq | None = None) -> tuple[CloseCall, ...] | None:
    """Find the close calls of a run, in the order they happened.

    Args:
        telemetry: The run.
        safety: The limits that define a close call. Defaults to those the run was driven with.

    Returns:
        The close calls, or None for a run driven before conflicts were recorded.
    """
    if not telemetry.records_conflicts:
        return None
    safety = safety or telemetry.driver.safety
    to_keep_gap = braking_needed(telemetry, safety.min_gap_m)
    kinds = telemetry.signals[Signal.CONFLICT_KIND]
    pressed = []
    for kind, needed in zip(kinds, to_keep_gap):
        pressed.append(kind if needed > safety.comfort_deceleration_mps2 else ConflictKind.NONE)
    least_ticks = SETTINGS.least_s / telemetry.delta_s - 1e-9
    found = []
    for first, last in _stretches(pressed, telemetry.signals[Signal.TIME_S]):
        if last - first + 1 >= least_ticks:
            found.append(_close_call(telemetry, safety, first, last))
    return tuple(found)


def _stretches(pressed: list[float], times: list[float]) -> list[tuple[int, int]]:
    """The first and last sample of each stretch of one kind, joining stretches less than `merge_s` apart."""
    stretches: list[tuple[int, int]] = []
    for index, kind in enumerate(pressed):
        if kind == ConflictKind.NONE:
            continue
        if stretches:
            first, last = stretches[-1]
            if pressed[last] == kind and times[index] - times[last] < SETTINGS.merge_s:
                stretches[-1] = (first, index)
                continue
        stretches.append((index, index))
    return stretches


def _close_call(telemetry: DrivingScenarioTelemetry, safety: DrivingSafetyReq, first: int, last: int) -> CloseCall:
    """Describe the close call between two samples of a run."""
    signals = telemetry.signals
    kind = ConflictKind(int(signals[Signal.CONFLICT_KIND][first]))
    start_s = signals[Signal.TIME_S][first]
    end_s = signals[Signal.TIME_S][last]
    limit_mps2 = braking_limit(telemetry)
    needed_mps2 = braking_needed(telemetry)[first]
    speed_mps = signals[Signal.SPEED_MPS][first]
    room_m = max(signals[Signal.CONFLICT_ROOM_M][first], SETTINGS.least_room_m)
    conflict_s = _conflict_s(telemetry, first)
    nearest_m = _nearest_m(telemetry, kind, first, last)
    stayed_away = nearest_m is None or nearest_m > SETTINGS.false_alarm_beyond_m
    return CloseCall(
        kind=kind.name.lower(),
        start_s=start_s,
        end_s=end_s,
        speed_mps=speed_mps,
        room_m=room_m,
        needed_deceleration_mps2=needed_mps2,
        braking_demand=min(needed_mps2 / limit_mps2, SETTINGS.demand_cap),
        level=_level(needed_mps2, safety.comfort_deceleration_mps2, limit_mps2),
        speed_left_mps=math.sqrt(max(0.0, speed_mps ** 2 - 2.0 * limit_mps2 * room_m)),
        conflict_s=conflict_s,
        nearest_m=nearest_m,
        false_alarm=stayed_away or conflict_s < SETTINGS.false_alarm_under_s,
        collided=_collided(telemetry, start_s, end_s),
    )


def _conflict_s(telemetry: DrivingScenarioTelemetry, index: int) -> float:
    """How long the driver had one kind of road user to stay clear of around a sample.

    Breaks shorter than `merge_s` are passed over and not counted: a road user
    drops out of the driver's sight or prediction for a tick now and then.
    """
    kinds = telemetry.signals[Signal.CONFLICT_KIND]
    longest_break = int(SETTINGS.merge_s / telemetry.delta_s - 1e-9)
    ticks = 1
    for step in (-1, 1):
        at = index + step
        missing = 0
        while 0 <= at < len(kinds) and missing <= longest_break:
            if kinds[at] == kinds[index]:
                ticks += 1
                missing = 0
            else:
                missing += 1
            at += step
    return ticks * telemetry.delta_s


def _level(needed_mps2: float, comfort_mps2: float, limit_mps2: float) -> CloseCallLevel:
    if needed_mps2 > limit_mps2:
        return CloseCallLevel.BEYOND_BRAKING
    if needed_mps2 > comfort_mps2:
        return CloseCallLevel.HARD_STOP
    return CloseCallLevel.YIELD


def _collided(telemetry: DrivingScenarioTelemetry, start_s: float, end_s: float) -> bool:
    """Whether the car, while moving, touched something between a close call's start and shortly after its end."""
    least_mps = CONFIG.driver.evaluation.least_impact_speed_mps
    times = telemetry.signals[Signal.TIME_S]
    speeds = telemetry.signals[Signal.SPEED_MPS]
    for event in telemetry.events_of(TelemetryEventKind.COLLISION):
        if not start_s <= event.time_s <= end_s + SETTINGS.nearest_within_s:
            continue
        nearest = min(range(len(times)), key=lambda index: abs(times[index] - event.time_s))
        if abs(speeds[nearest]) > least_mps:
            return True
    return False


def _nearest_m(telemetry: DrivingScenarioTelemetry, kind: ConflictKind, first: int, last: int) -> float | None:
    """The least distance from the car's center to a road user of a kind, from a close call's start until shortly after its end."""
    signals = telemetry.signals
    times = signals[Signal.TIME_S]
    until_s = times[last] + SETTINGS.nearest_within_s
    wanted = []
    for track in telemetry.road_users:
        same_kind = (track.kind == PEDESTRIAN) == (kind is ConflictKind.PEDESTRIAN)
        if same_kind and len(track) and track.time_s[0] <= until_s and track.time_s[-1] >= times[first]:
            wanted.append(track)
    nearest_m = None
    for index in range(first, len(times)):
        if times[index] > until_s:
            break
        car = (signals[Signal.X][index], signals[Signal.Y][index])
        for track in wanted:
            distance_m = _distance_m(car, track, times[index])
            if distance_m is not None and (nearest_m is None or distance_m < nearest_m):
                nearest_m = distance_m
    return nearest_m


def _distance_m(car: tuple[float, float], track: RoadUserTrack, time_s: float) -> float | None:
    """Meters from the car's center to a road user's body at a time, or None while it is not in the run."""
    where = track.at(time_s)
    if where is None:
        return None
    x, y, yaw_deg = where
    if track.kind == PEDESTRIAN:
        body = [(x, y, CONFIG.driver.runner.walker.radius_m)]
    else:
        size = CONFIG.view.replay.vehicle_half_size_m
        vehicle = Vehicle(x, y, yaw_deg, 0.0, 0.0, track.detail.get("half_length_m", size[0]),
                          track.detail.get("half_width_m", size[1]))
        body = vehicle.circles()
    distances = [math.hypot(circle_x - car[0], circle_y - car[1]) - radius for circle_x, circle_y, radius in body]
    return max(0.0, min(distances))
