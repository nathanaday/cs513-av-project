"""Standalone seeded-pedestrian CARLA drive with RunLog event recording.

Run from carla-work with the CARLA Python wrapper:
    scripts/carla-python risk_api/pedestrian_scenario.py --catalog planner-data/town10-mac.json.gz
"""

import argparse
import datetime
import gzip
import json
import math
import os
from pathlib import Path
import random
import sys
import time

import carla

from carla_pedestrians import CarlaPedestrianCrossings, CrossingPath
from pedestrian_model import pedestrian_odds_column, pedestrian_rolls


WORK = Path(__file__).resolve().parents[1]
RUNS = WORK / "runs"
RUNLOG_DIR = WORK / "client-runners" / "wine-demo"
DELTA_S = 0.05


def read_catalog(path):
    """Read the Planner catalog without importing Planner implementation code."""
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as stream:
        catalog = json.load(stream)
    if not isinstance(catalog.get("segments"), dict) or not catalog["segments"]:
        raise ValueError(f"{path}: catalog must contain a non-empty segments object")
    for segment_id, segment in catalog["segments"].items():
        if not isinstance(segment.get("geometry"), list) or len(segment["geometry"]) < 2:
            raise ValueError(f"{path}: {segment_id} has no usable segment geometry")
        for field in ("road_id", "lane_id", "length_m"):
            if field not in segment:
                raise ValueError(f"{path}: {segment_id} is missing {field}")
    return catalog


def segment_id(waypoint):
    """Match the Planner catalog's canonical road/section/lane key."""
    return f"r{waypoint.road_id}.s{waypoint.section_id}.l{waypoint.lane_id}"


def resolve_crossing_path(world_map, catalog, record, carla_module=carla):
    """Resolve a roll to a short scripted path across its catalog lane."""
    segment = catalog["segments"].get(record["segment_id"])
    if segment is None:
        raise KeyError(f"catalog has no segment {record['segment_id']!r}")
    endpoint = segment["geometry"][-1]
    waypoint = world_map.get_waypoint_xodr(
        int(segment["road_id"]), int(segment["lane_id"]), float(endpoint["s"])
    )
    if waypoint is None:
        raise RuntimeError(f"cannot resolve crossing waypoint for {record['segment_id']}")

    transform = waypoint.transform
    center = transform.location
    right = transform.get_right_vector()
    lateral_length = math.hypot(right.x, right.y)
    if lateral_length <= 1e-9 or waypoint.lane_width <= 0.0:
        raise RuntimeError(f"{record['segment_id']}: invalid lane geometry for crossing")
    right_x, right_y = right.x / lateral_length, right.y / lateral_length
    sign = 1.0 if record["side"] == "right" else -1.0
    half_span = waypoint.lane_width / 2.0 + 1.0
    start = carla_module.Location(
        x=center.x + sign * right_x * half_span,
        y=center.y + sign * right_y * half_span,
        z=center.z + 0.1,
    )
    end = carla_module.Location(
        x=center.x - sign * right_x * half_span,
        y=center.y - sign * right_y * half_span,
        z=center.z + 0.1,
    )
    direction = carla_module.Vector3D(-sign * right_x, -sign * right_y, 0.0)
    return CrossingPath(
        start_location=start,
        conflict_location=center,
        end_location=end,
        direction=direction,
        length_m=2.0 * half_span,
    )


def current_segment(world_map, ego, catalog):
    waypoint = world_map.get_waypoint(
        ego.get_location(),
        project_to_road=True,
        lane_type=carla.LaneType.Driving,
    )
    if waypoint is None:
        raise RuntimeError("ego is not on a driving lane")
    segment = segment_id(waypoint)
    if segment not in catalog["segments"]:
        raise RuntimeError(f"live segment {segment!r} is absent from the supplied catalog")
    return segment


def _run_cleanup(steps):
    first_error = None
    for step in steps:
        try:
            step()
        except Exception as error:
            print(f"clean-up step failed: {error!r}", file=sys.stderr)
            first_error = first_error or error
    return first_error


def _arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=2000)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--catalog", required=True, help="Planner catalog JSON or JSON.GZ")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--spawn", type=int, default=0, help="ego spawn-point index")
    parser.add_argument("--destination", type=int, default=None,
                        help="destination spawn-point index; default is deterministic")
    parser.add_argument("--speed", type=float, default=30.0, help="ego target speed in km/h")
    parser.add_argument("--ticks", type=int, default=3600, help="maximum synchronous ticks")
    parser.add_argument("--log", default=None, help="output .jsonl.gz path")
    args = parser.parse_args()
    if args.seed < 0:
        parser.error("--seed must be non-negative")
    if args.speed <= 0 or args.ticks <= 0:
        parser.error("--speed and --ticks must be positive")
    return args


def _run(args):
    from agents.navigation.basic_agent import BasicAgent

    if str(RUNLOG_DIR) not in sys.path:
        sys.path.insert(0, str(RUNLOG_DIR))
    from runlog import RunLog

    catalog = read_catalog(args.catalog)
    client = carla.Client(args.host, args.port)
    client.set_timeout(args.timeout)
    world = client.get_world()
    world_map = world.get_map()
    if client.get_client_version() != "0.9.16" or client.get_server_version() != "0.9.16":
        raise RuntimeError("pedestrian scenario requires CARLA 0.9.16 on client and server")
    if world_map.name.split("/")[-1] != catalog.get("map"):
        raise RuntimeError(
            f"catalog map {catalog.get('map')!r} does not match CARLA map {world_map.name!r}"
        )

    original_settings = world.get_settings()
    ego = None
    controller = None
    log = None
    reason = "error"
    failure = None
    started = time.monotonic()
    try:
        settings = world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = DELTA_S
        world.apply_settings(settings)

        spawn_points = world_map.get_spawn_points()
        if len(spawn_points) < 2:
            raise RuntimeError("CARLA map needs at least two vehicle spawn points")
        start_index = args.spawn % len(spawn_points)
        if args.destination is None:
            candidates = [
                (index, point) for index, point in enumerate(spawn_points)
                if point.location.distance(spawn_points[start_index].location) > 100.0
            ]
            if not candidates:
                candidates = [
                    (index, point) for index, point in enumerate(spawn_points)
                    if index != start_index
                ]
            destination_index, destination = random.Random(args.seed).choice(candidates)
        else:
            destination_index = args.destination % len(spawn_points)
            destination = spawn_points[destination_index]
            if destination_index == start_index:
                raise ValueError("destination spawn point must differ from ego spawn point")

        blueprint = world.get_blueprint_library().find("vehicle.tesla.model3")
        blueprint.set_attribute("role_name", "hero")
        ego = world.try_spawn_actor(blueprint, spawn_points[start_index])
        if ego is None:
            raise RuntimeError(f"ego spawn point {start_index} is occupied")

        agent = BasicAgent(ego, target_speed=args.speed)
        agent.set_destination(destination.location)
        seed_map = pedestrian_rolls(args.seed, catalog["segments"])
        odds = pedestrian_odds_column(catalog["segments"])
        settings_record = {
            "seed": args.seed,
            "spawn": start_index,
            "destination": destination_index,
            "speed": args.speed,
            "ticks": args.ticks,
            "pedestrian_p_per_s": next(iter(odds.values())),
            "pedestrian_records": len(seed_map),
        }

        log_path = args.log
        if log_path is None:
            timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
            RUNS.mkdir(parents=True, exist_ok=True)
            log_path = str(RUNS / f"pedestrian-seeded-{timestamp}.jsonl.gz")
        log = RunLog(
            log_path,
            client,
            world,
            ego=ego,
            argv=sys.argv,
            scenario="seeded-pedestrians",
            settings=settings_record,
        )
        controller = CarlaPedestrianCrossings(
            world=world,
            rolls=seed_map,
            path_resolver=lambda record: resolve_crossing_path(world_map, catalog, record),
            event_sink=log.event,
            segment_ids=catalog["segments"],
        )

        last_segment = None
        for tick in range(args.ticks):
            if agent.done():
                reason = "arrived"
                break
            ego.apply_control(agent.run_step())
            world.tick()
            snapshot = world.get_snapshot()
            log.tick(snapshot)
            elapsed = snapshot.timestamp.elapsed_seconds

            active_segment = current_segment(world_map, ego, catalog)
            if active_segment != last_segment:
                controller.enter_segment(active_segment, elapsed)
                last_segment = active_segment
            controller.step(ego, elapsed)

            if tick + 1 == args.ticks:
                reason = "stopped"
        else:
            reason = "stopped"
        return log_path, reason
    except KeyboardInterrupt as error:
        failure = error
        reason = "interrupted"
        raise
    except BaseException as error:
        failure = error
        raise
    finally:
        cleanup_steps = []
        if controller is not None:
            cleanup_steps.append(controller.close)
        if log is not None:
            cleanup_steps.append(lambda: log.close(reason, time.monotonic() - started))
        cleanup_steps.append(lambda: ego.destroy() if ego is not None and ego.is_alive else None)
        cleanup_steps.append(lambda: world.apply_settings(original_settings))
        cleanup_error = _run_cleanup(cleanup_steps)
        if failure is None and cleanup_error is not None:
            raise cleanup_error


def main():
    args = _arguments()
    try:
        log_path, reason = _run(args)
    except KeyboardInterrupt:
        print("pedestrian scenario interrupted", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"pedestrian scenario failed: {error}", file=sys.stderr)
        return 1
    print(f"pedestrian scenario {reason}; run log: {log_path}")
    return 0 if reason in ("arrived", "stopped") else 1


if __name__ == "__main__":
    raise SystemExit(main())
