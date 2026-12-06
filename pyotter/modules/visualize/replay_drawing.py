"""The pieces of `Visualize.replay`: a driven run written as a Rerun recording.

CARLA's frame is left-handed (x forward, y right, z up) and Rerun's is
right-handed, so every y and yaw changes sign on the way in. rerun is imported
only when a replay is made.
"""

from __future__ import annotations

import math

from ...core.models.world_hazard_library import RED_LIGHT_RUNNER, TRAFFIC
from ...core.models.world_road_graph import WorldRoadGraph
from ..driver.driver import Driver
from ..driver.models.driving_safety_evaluation import DrivingSafetyEvaluation
from ..driver.models.driving_scenario_telemetry import (
    DrivingScenarioTelemetry,
    Signal,
    TelemetryEvent,
    TelemetryEventKind,
)
from ..driver.models.road_user_track import RoadUserTrack
from ..driver.road_users import parked_footprint
from ..planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ..world.models.world_hazard_spawns import WorldHazardSpawns
from .driver_drawing import KMH_PER_MPS, requirement_values
from .utilities import THEME

SETTINGS = THEME.replay
WORLD = "world"
CAR = "world/car"
SPEED = "signals/speed"
CONTROLS = "signals/controls"
SIGHT = "signals/sight"
REQUIREMENTS = "requirements"
EVENTS = "log/events"
EVALUATION = "evaluation"
EYE_HEIGHT_PER_SPAN = 1.1
EYE_BACK_PER_SPAN = 0.05
LEAST_SPAN_M = 40.0


def rerun_tools(caller: str):
    """Import rerun for a replay.

    Args:
        caller: The name of the function that needs it, for the error message.

    Returns:
        The `rerun` module and its `blueprint` module.

    Raises:
        ImportError: If rerun is not installed.
    """
    try:
        import rerun
        import rerun.blueprint
    except ImportError:
        raise ImportError(f"{caller} needs rerun: pip install 'pyotter[replay]'") from None
    return rerun, rerun.blueprint


def rgba(color: str) -> tuple[int, ...]:
    """A `#rrggbb` or `#rrggbbaa` color as integer channels."""
    digits = color.lstrip("#")
    return tuple(int(digits[index:index + 2], 16) for index in range(0, len(digits), 2))


def flipped(x: float, y: float, z: float) -> tuple[float, float, float]:
    """A CARLA position in Rerun's frame."""
    return x, -y, z


def yaw_quaternion(yaw_deg: float) -> tuple[float, float, float, float]:
    """A CARLA yaw as a rotation about z in Rerun's frame, as (x, y, z, w)."""
    half = -math.radians(yaw_deg) / 2.0
    return 0.0, 0.0, math.sin(half), math.cos(half)


def log_map(rr, rec, graph: WorldRoadGraph) -> None:
    """Draw every lane's centerline and every junction's bounds, once for the whole run."""
    rec.log(WORLD, rr.ViewCoordinates.RIGHT_HAND_Z_UP, static=True)
    road_lanes = []
    junction_lanes = []
    for segment in graph.get_segments():
        strip = [flipped(point.x, point.y, point.z) for point in segment.centerline]
        if segment.in_junction:
            junction_lanes.append(strip)
        else:
            road_lanes.append(strip)
    rec.log(f"{WORLD}/map/lanes", rr.LineStrips3D(road_lanes, radii=SETTINGS.lane_radius_m,
                                                  colors=rgba(SETTINGS.lane_color)), static=True)
    rec.log(f"{WORLD}/map/junction_lanes", rr.LineStrips3D(junction_lanes, radii=SETTINGS.lane_radius_m,
                                                           colors=rgba(SETTINGS.junction_lane_color)), static=True)
    junctions = graph.get_junctions()
    if junctions:
        rec.log(f"{WORLD}/map/junctions", rr.Boxes3D(
            centers=[flipped(junction.x, junction.y, 0.0) for junction in junctions],
            half_sizes=[(junction.extent_x, junction.extent_y, 0.1) for junction in junctions],
            colors=rgba(SETTINGS.junction_color),
            fill_mode=rr.components.FillMode.MajorWireframe,
            labels=[f"junction {junction.id}" for junction in junctions],
            show_labels=False,
        ), static=True)


def log_route(rr, rec, graph: WorldRoadGraph, route: PlannerComputedWaypoints) -> None:
    """Draw the planned route, each stretch labelled with its target speed."""
    strips = []
    labels = []
    for step in route.steps:
        segment = graph.get_segment(step.segment_id)
        points = segment.points_between(step.start_offset_m, step.end_offset_m)
        strips.append([flipped(x, y, z + SETTINGS.route_lift_m) for x, y, z in points])
        labels.append(f"{step.segment_id}: {step.target_speed_kmh:.0f} km/h planned")
    rec.log(f"{WORLD}/route", rr.LineStrips3D(strips, radii=SETTINGS.route_radius_m,
                                              colors=rgba(SETTINGS.route_color), labels=labels,
                                              show_labels=False), static=True)


def log_parked(rr, rec, graph: WorldRoadGraph, spawns: WorldHazardSpawns) -> None:
    """Draw each parked vehicle where it stands for the whole run, with the footprint that hides walkers."""
    if not spawns.parked:
        return
    height_m = SETTINGS.car_half_size_m[2]
    centers = []
    half_sizes = []
    rotations = []
    labels = []
    for vehicle in spawns.parked:
        footprint = parked_footprint(graph.get_segment(vehicle.position.segment_id), vehicle)
        centers.append(flipped(footprint.x, footprint.y, footprint.z + height_m))
        half_sizes.append((footprint.half_length_m, footprint.half_width_m, height_m))
        rotations.append(yaw_quaternion(footprint.yaw_deg))
        labels.append(f"parked {vehicle.blueprint}")
    rec.log(f"{WORLD}/parked", rr.Boxes3D(centers=centers, half_sizes=half_sizes, quaternions=rotations,
                                          colors=rgba(SETTINGS.parked_color), fill_mode=rr.components.FillMode.Solid,
                                          labels=labels, show_labels=False), static=True)


def log_car(rr, rec, run: DrivingScenarioTelemetry) -> None:
    """Move the car through the run, draw the path it drove, and the reach of the driver's sight."""
    timeline = SETTINGS.timeline
    signals = run.signals
    half_size = SETTINGS.car_half_size_m
    centers = []
    rotations = []
    for x, y, z, yaw in zip(signals[Signal.X], signals[Signal.Y], signals[Signal.Z], signals[Signal.YAW_DEG]):
        centers.append(flipped(x, y, z + half_size[2]))
        rotations.append(yaw_quaternion(yaw))
    times = rr.TimeColumn(timeline, duration=signals[Signal.TIME_S])

    label = f"car, {run.route_mode} driver"
    rec.log(CAR, rr.Boxes3D(half_sizes=[half_size], colors=rgba(SETTINGS.car_color),
                            fill_mode=rr.components.FillMode.Solid, labels=label, show_labels=True), static=True)
    rec.send_columns(CAR, indexes=[times], columns=rr.Boxes3D.columns(centers=centers, quaternions=rotations))

    driven = [flipped(x, y, z + SETTINGS.route_lift_m)
              for x, y, z in zip(signals[Signal.X], signals[Signal.Y], signals[Signal.Z])]
    rec.log(f"{WORLD}/driven", rr.LineStrips3D([driven], radii=SETTINGS.lane_radius_m,
                                               colors=rgba(SETTINGS.driven_color)), static=True)

    reach = [(range_m, range_m, 0.05) for range_m in signals[Signal.DETECTION_RANGE_M]]
    sight_path = f"{WORLD}/sight"
    rec.log(sight_path, rr.Ellipsoids3D(half_sizes=[reach[0]], colors=rgba(SETTINGS.sight_color),
                                        fill_mode=rr.components.FillMode.MajorWireframe), static=True)
    rec.send_columns(sight_path, indexes=[times], columns=rr.Ellipsoids3D.columns(centers=centers, half_sizes=reach))


def log_road_users(rr, rec, tracks: list[RoadUserTrack], delta_s: float) -> None:
    """Move each other road user through the part of the run it was in, then take it away.

    A walker is a box of the walker's size. A traffic car or a red-light
    runner is a box of the size its track recorded.
    """
    timeline = SETTINGS.timeline
    for index, track in enumerate(tracks):
        path = f"{WORLD}/road_users/{index}"
        half_size, color = _road_user_look(track)
        label = f"{track.kind} (rebuilt)" if track.rebuilt else track.kind
        rec.log(path, rr.Boxes3D(half_sizes=[half_size], colors=rgba(color), fill_mode=rr.components.FillMode.Solid,
                                 labels=label, show_labels=False), static=True)
        centers = []
        rotations = []
        for x, y, z, yaw in zip(track.x, track.y, track.z, track.yaw_deg):
            centers.append(flipped(x, y, z + half_size[2]))
            rotations.append(yaw_quaternion(yaw))
        times = rr.TimeColumn(timeline, duration=track.time_s)
        rec.send_columns(path, indexes=[times], columns=rr.Boxes3D.columns(centers=centers, quaternions=rotations))
        rec.set_time(timeline, duration=track.time_s[-1] + delta_s)
        rec.log(path, rr.Clear(recursive=False))


def log_signals(rr, rec, run: DrivingScenarioTelemetry) -> None:
    """Chart the car's speed against its plan, its pedals and steering, and the reach of its sight."""
    signals = run.signals
    times = rr.TimeColumn(SETTINGS.timeline, duration=signals[Signal.TIME_S])
    speed_series = [
        ("actual", Signal.SPEED_MPS, THEME.series_colors[1]),
        ("planned", Signal.TARGET_SPEED_MPS, SETTINGS.route_color),
        ("allowed", Signal.ALLOWED_SPEED_MPS, THEME.series_colors[2]),
        ("limit", Signal.SPEED_LIMIT_MPS, SETTINGS.limit_color),
    ]
    for name, column, color in speed_series:
        values = [value * KMH_PER_MPS for value in signals[column]]
        _log_series(rr, rec, f"{SPEED}/{name}", times, values, name, color)
    control_series = [
        ("throttle", Signal.THROTTLE, THEME.series_colors[2]),
        ("brake", Signal.BRAKE, THEME.series_colors[1]),
        ("steer", Signal.STEER, SETTINGS.route_color),
    ]
    for name, column, color in control_series:
        _log_series(rr, rec, f"{CONTROLS}/{name}", times, signals[column], name, color)
    _log_series(rr, rec, f"{SIGHT}/detection_range", times, signals[Signal.DETECTION_RANGE_M], "detection range",
                SETTINGS.sight_color)


def log_requirements(rr, rec, run: DrivingScenarioTelemetry) -> list[str]:
    """Chart each requirement's value against its threshold, as `Visualize.requirements` draws them.

    Returns:
        The requirement names, in the order they are checked.
    """
    signals = run.signals
    times = rr.TimeColumn(SETTINGS.timeline, duration=signals[Signal.TIME_S])
    names = []
    for requirement in Driver.requirements(run.driver.safety):
        unit = f" {requirement.unit}" if requirement.unit else ""
        path = f"{REQUIREMENTS}/{requirement.name}"
        values = requirement_values(requirement, run)
        thresholds = [requirement.threshold] * len(values)
        _log_series(rr, rec, f"{path}/value", times, values, f"f(t){unit}", SETTINGS.car_color)
        _log_series(rr, rec, f"{path}/threshold", times, thresholds, f"threshold {requirement.threshold:.3g}{unit}",
                    SETTINGS.limit_color)
        names.append(requirement.name)
    return names


def log_events(rr, rec, run: DrivingScenarioTelemetry) -> None:
    """Write each event of the run to the log at its moment, and mark each collision where it happened."""
    timeline = SETTINGS.timeline
    signals = run.signals
    times = signals[Signal.TIME_S]
    collisions = 0
    for event in run.events:
        rec.set_time(timeline, duration=event.time_s)
        level = rr.TextLogLevel.WARN if event.kind == TelemetryEventKind.COLLISION else rr.TextLogLevel.INFO
        rec.log(EVENTS, rr.TextLog(_event_text(event), level=level))
        if event.kind != TelemetryEventKind.COLLISION:
            continue
        index = min(range(len(times)), key=lambda sample: abs(times[sample] - event.time_s))
        where = flipped(signals[Signal.X][index], signals[Signal.Y][index], signals[Signal.Z][index])
        rec.log(f"{WORLD}/collisions/{collisions}", rr.Points3D([where], radii=SETTINGS.collision_radius_m,
                                                                colors=rgba(SETTINGS.collision_color),
                                                                labels=_event_text(event)))
        collisions += 1


def log_evaluation(rr, rec, evaluation: DrivingSafetyEvaluation) -> None:
    """Write the evaluation as a document, and each requirement's moment of least margin to the log."""
    timeline = SETTINGS.timeline
    rec.log(EVALUATION, rr.TextDocument(evaluation.summary()), static=True)
    for result in evaluation.requirements:
        rec.set_time(timeline, duration=result.worst_time_s)
        verdict = "kept" if result.satisfied else "BREACHED"
        unit = f" {result.unit}" if result.unit else ""
        text = f"{result.name} {verdict}: least margin {result.robustness:+.2f}{unit} ({result.margin_ratio:+.0%})"
        level = rr.TextLogLevel.INFO if result.satisfied else rr.TextLogLevel.ERROR
        rec.log(EVENTS, rr.TextLog(text, level=level))


def blueprint(rrb, run: DrivingScenarioTelemetry, requirement_names: list[str]):
    """The layout: the run in 3D with its log, beside the speed chart and one tab per requirement."""
    requirement_views = []
    for name in requirement_names:
        requirement_views.append(rrb.TimeSeriesView(name=name, origin=f"{REQUIREMENTS}/{name}"))
    world_view = rrb.Spatial3DView(name="Run", origin=WORLD, eye_controls=_eye(rrb, run), line_grid=False)
    return rrb.Blueprint(
        rrb.Horizontal(
            rrb.Vertical(world_view, rrb.TextLogView(name="Events", origin="log"), row_shares=[4, 1]),
            rrb.Vertical(
                rrb.TimeSeriesView(name="Speed (km/h)", origin=SPEED),
                rrb.Tabs(*requirement_views, name="Requirements"),
                rrb.Tabs(
                    rrb.TextDocumentView(name="Evaluation", origin=EVALUATION),
                    rrb.TimeSeriesView(name="Pedals and steering", origin=CONTROLS),
                    rrb.TimeSeriesView(name="Sight (m)", origin=SIGHT),
                ),
            ),
            column_shares=[3, 2],
        ),
        rrb.TimePanel(state="expanded", timeline=SETTINGS.timeline),
        rrb.BlueprintPanel(state="collapsed"),
        rrb.SelectionPanel(state="collapsed"),
    )


def _road_user_look(track: RoadUserTrack) -> tuple[tuple[float, float, float], str]:
    """The half size and the color of a road user's box."""
    if track.kind in (TRAFFIC, RED_LIGHT_RUNNER):
        length_m, width_m, height_m = SETTINGS.vehicle_half_size_m
        half_size = (track.detail.get("half_length_m", length_m), track.detail.get("half_width_m", width_m), height_m)
        return half_size, SETTINGS.runner_color if track.kind == RED_LIGHT_RUNNER else SETTINGS.traffic_color
    color = SETTINGS.rebuilt_walker_color if track.rebuilt else SETTINGS.walker_color
    return tuple(SETTINGS.walker_half_size_m), color


def _log_series(rr, rec, path: str, times, values: list[float], name: str, color: str) -> None:
    rec.log(path, rr.SeriesLines(colors=rgba(color), names=name), static=True)
    rec.send_columns(path, indexes=[times], columns=rr.Scalars.columns(scalars=values))


def _eye(rrb, run: DrivingScenarioTelemetry):
    """A camera above the middle of the driven path, high enough to see all of it."""
    xs = run.signals[Signal.X]
    ys = [-y for y in run.signals[Signal.Y]]
    center = ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0, 0.0)
    span = max(max(xs) - min(xs), max(ys) - min(ys), LEAST_SPAN_M)
    position = (center[0], center[1] - EYE_BACK_PER_SPAN * span, EYE_HEIGHT_PER_SPAN * span)
    return rrb.EyeControls3D(position=position, look_target=center, eye_up=(0.0, 0.0, 1.0))


def _event_text(event: TelemetryEvent) -> str:
    detail = ", ".join(f"{key} {value}" for key, value in sorted(event.detail.items()))
    if detail:
        return f"{event.kind}: {detail}"
    return str(event.kind)
