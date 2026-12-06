"""Read a road graph, and the lanes its traffic lights control, from a map on a CARLA server.

Nothing here imports `carla`: the functions take the server's world.
"""

from __future__ import annotations

import hashlib
import math
import xml.etree.ElementTree as ET
from typing import Callable

from ...core.models.world_road_graph import (
    CenterlinePoint, Junction, RoadGraphError, RoadSegment, SegmentPosition, WorldRoadGraph,
)
from ...core.utilities.config import CONFIG

SETTINGS = CONFIG.driver.map_export


def map_hash(opendrive: str) -> str:
    """The hash that identifies a map: of its OpenDRIVE text, with insignificant whitespace removed."""
    return hashlib.sha256(ET.canonicalize(opendrive, strip_text=True).encode()).hexdigest()


def lane_id(waypoint) -> str:
    return f"r{waypoint.road_id}.s{waypoint.section_id}.l{waypoint.lane_id}"


def export_graph(world, provenance: str, log: Callable[[str], None] = lambda line: None) -> WorldRoadGraph:
    """The road graph of the server's map, with no forecast on it.

    A segment is one lane of one lane section, from its start to its end, with
    every lane that may be driven next as a successor. A successor that starts
    more than `driver.map_export.join_gap_m` from the lane's end, as where two
    lanes merge, is left out and logged: the car follows centerlines, and
    would have to step sideways there.

    Every segment gets the limit `driver.map_export.speed_limit_kmh`: a map's
    speed signs change a car's limit by the route it has driven, which one
    limit per segment cannot hold.

    Args:
        world: The CARLA world, on the map to export.
        provenance: How and when the graph was made, kept in the graph.
        log: Receives one line for each successor left out.

    Raises:
        RoadGraphError: If the map uses one lane id for two different stretches,
            a lane cannot be sampled, or a successor is not in the map's topology.
    """
    carla_map = world.get_map()
    digest = map_hash(carla_map.to_opendrive())
    starts = {}
    for entry, leaving in carla_map.get_topology():
        sid = lane_id(entry)
        first, exits = starts.setdefault(sid, (entry, []))
        if first.transform.location.distance(entry.transform.location) > SETTINGS.same_start_m:
            raise RoadGraphError(f"the map has two stretches named {sid}")
        exits.append(leaving)

    segments, junctions = {}, {}
    for sid in sorted(starts):
        entry, exits = starts[sid]
        centerline = _centerline(entry, sid)
        successors = set()
        for leaving in exits:
            if lane_id(leaving) != sid:
                successors.add(lane_id(leaving))
            else:
                successors.update(lane_id(after) for after in leaving.next(SETTINGS.successor_step_m)
                                  if lane_id(after) != sid)
        junction_id = None
        if entry.is_junction:
            junction = entry.get_junction()
            junction_id = junction.id
            box = junction.bounding_box
            junctions[junction.id] = Junction(junction.id, box.location.x, box.location.y, box.extent.x, box.extent.y)
        segments[sid] = RoadSegment(
            road_id=entry.road_id, section_id=entry.section_id, lane_id=entry.lane_id, junction_id=junction_id,
            length_m=centerline[-1].distance_m, speed_limit_kmh=float(SETTINGS.speed_limit_kmh),
            speed_limit_verified=True, successors=tuple(sorted(successors)), centerline=centerline)
    _drop_wide_joins(segments, log)

    spawn_points = []
    for transform in carla_map.get_spawn_points():
        waypoint = carla_map.get_waypoint(transform.location)
        if lane_id(waypoint) in segments:
            spawn_points.append(SegmentPosition(lane_id(waypoint), _offset_at(segments[lane_id(waypoint)], waypoint.s)))
    name = carla_map.name.split("/")[-1]
    graph = WorldRoadGraph(
        graph_id=f"{name}:{digest[:16]}", map_name=name, map_hash=digest, carla_version=CONFIG.carla.version,
        provenance=provenance, segments=segments, junctions=dict(sorted(junctions.items())),
        spawn_points=tuple(spawn_points))
    graph.validate()
    return graph


def export_signals(world, graph: WorldRoadGraph) -> dict[str, tuple[float, float]]:
    """The junction lanes of a graph that the map's traffic lights control, each with its light's timing.

    A group of lights takes turns: each is green, then yellow, then red for a
    short time before the next one's turn. A light's cycle is the sum of those
    times over its group.

    Returns:
        Lane id to (green seconds, cycle seconds), in road, section and lane order.

    Raises:
        RoadGraphError: If a light controls a lane the graph does not have.
    """
    lanes = {}
    for light in world.get_actors().filter("traffic.traffic_light*"):
        group = light.get_group_traffic_lights()
        cycle_s = sum(member.get_green_time() + member.get_yellow_time() + member.get_red_time() for member in group)
        for waypoint in light.get_affected_lane_waypoints():
            lanes[(waypoint.road_id, waypoint.section_id, waypoint.lane_id)] = (light.get_green_time(), cycle_s)
    found = {f"r{road}.s{section}.l{lane}": lanes[(road, section, lane)] for road, section, lane in sorted(lanes)}
    unknown = [sid for sid in found if sid not in graph.segments]
    if unknown:
        raise RoadGraphError(f"a traffic light controls {unknown[0]}, which the road graph does not have")
    return found


def _centerline(entry, sid: str) -> tuple[CenterlinePoint, ...]:
    """Points along a lane from its start to its end, with the distance driven to each.

    CARLA samples a lane to the end of its road. On a road with several lane
    sections the samples run on into the next section, so the last stretch of
    this one, shorter than the spacing, is found by search.
    """
    sampled = entry.next_until_lane_end(SETTINGS.resolution_m)
    waypoints = [entry] + [found for found in sampled if lane_id(found) == sid]
    if len(waypoints) <= len(sampled):
        last = _last_on_lane(waypoints[-1], sid)
        if last is not None:
            waypoints.append(last)
    points: list[CenterlinePoint] = []
    for waypoint in waypoints:
        location = waypoint.transform.location
        distance_m = 0.0
        if points:
            last = points[-1]
            step_m = math.dist((last.x, last.y, last.z), (location.x, location.y, location.z))
            if step_m < SETTINGS.same_point_m:
                continue
            distance_m = last.distance_m + step_m
        points.append(CenterlinePoint(x=location.x, y=location.y, z=location.z, s=waypoint.s, distance_m=distance_m))
    if len(points) < 2:
        raise RoadGraphError(f"cannot sample {sid}")
    return tuple(points)


def _last_on_lane(waypoint, sid: str):
    """The furthest waypoint ahead, within one spacing, that is still on the lane. None if there is none."""
    near_m, far_m, found = 0.0, SETTINGS.resolution_m, None
    while far_m - near_m > SETTINGS.end_tolerance_m:
        middle_m = (near_m + far_m) / 2.0
        on_lane = [ahead for ahead in waypoint.next(middle_m) if lane_id(ahead) == sid]
        if on_lane:
            near_m, found = middle_m, on_lane[0]
        else:
            far_m = middle_m
    return found


def _drop_wide_joins(segments: dict[str, RoadSegment], log: Callable[[str], None]) -> None:
    for sid, segment in segments.items():
        end = segment.centerline[-1]
        kept = []
        for successor in segment.successors:
            if successor not in segments:
                raise RoadGraphError(f"{sid} leads to {successor}, which the map's topology does not list")
            start = segments[successor].centerline[0]
            gap_m = math.dist((end.x, end.y, end.z), (start.x, start.y, start.z))
            if gap_m > SETTINGS.join_gap_m:
                log(f"left out: {sid} ends {gap_m:.2f} m from the start of {successor}")
            else:
                kept.append(successor)
        segment.successors = tuple(kept)


def _offset_at(segment: RoadSegment, s: float) -> float:
    """The offset along a segment of the point with OpenDRIVE coordinate `s`."""
    for before, after in zip(segment.centerline, segment.centerline[1:]):
        if min(before.s, after.s) <= s <= max(before.s, after.s):
            ratio = (s - before.s) / (after.s - before.s)
            return before.distance_m + ratio * (after.distance_m - before.distance_m)
    return min(segment.centerline, key=lambda point: abs(point.s - s)).distance_m
