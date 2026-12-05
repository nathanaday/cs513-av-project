"""Write scenarios with one hand-placed pedestrian that is certain to appear, one per behavior and driver.

The pedestrian waits at the roadside beside a straight lane of the Town10
route from spawn point 35 to 2. When the car comes within the trigger
distance it stands still, walks toward the car beside the lane, or crosses
the lane. Nothing is rolled, so every run of a file meets the same pedestrian.

The parked-car scenario hides the pedestrian: a car is parked on the shoulder
just before it, and it waits between that car's front bumper and the
sidewalk, so the driver sees it only once it has stepped out past the parked
car. Its default trigger leaves a car at 20 km/h room to stop at comfortable
braking and a car at 30 km/h none.

The forecast is left empty, so the planner does not know about the
pedestrian, and the naive and risk-aware routes are the same. Only the naive
and cautious drivers are written.

    python make_pedestrian_scenarios.py              # writes runs/town10-r35to2-ped-*.json.gz
    python make_pedestrian_scenarios.py --trigger-m 20
    python make_pedestrian_scenarios.py --list       # only prints what it would write
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from pyotter import Driver, Planner
from pyotter.core import DrivingSafetyReq, WorldRoadGraph
from pyotter.core.models.world_road_graph import SegmentPosition
from pyotter.modules.driver import DriverModel
from pyotter.modules.driver.road_users import in_sight, parked_footprint, walker_path
from pyotter.modules.world import EventSpawn, ParkedVehicle, PedestrianMotion, WalkerBehavior, WorldHazardSpawns

OUTPUT = Path("runs")
ORIGIN, DESTINATION = 35, 2
SEGMENT_ID = "r20.s0.l5"       # straight, 55 m, about 410 m into the route
OFFSET_M = 30.0
DURATION_S = 150.0
MODES = ("naive", "cautious")

BEHAVIORS = {
    "stand": PedestrianMotion(WalkerBehavior.STAND),
    "walk-along": PedestrianMotion(WalkerBehavior.WALK_ALONG, against_traffic=True),
    "cross": PedestrianMotion(WalkerBehavior.CROSS),
}

# Right of lane 5's center at OFFSET_M: the 3.5 m lane ends at 1.75 m, a 2.5 m shoulder at
# 4.25 m and a 0.63 m shoulder at 4.88 m, where the sidewalk begins.
PARKED_RIGHT_M = 3.15          # on the wide shoulder: the car spans 2.07 to 4.23 m
HIDDEN_WALKER_RIGHT_M = 4.6    # on the narrow shoulder, between the parked car and the sidewalk
BUMPER_TO_WALKER_M = 1.0       # the walker's center is this far past the parked car's front bumper


def placed_spawns(graph: WorldRoadGraph, motion: PedestrianMotion,
                  parked: tuple[ParkedVehicle, ...] = ()) -> WorldHazardSpawns:
    """Spawns with no conditions, no sun, and only the one pedestrian, present from the start."""
    pedestrian = EventSpawn("pedestrian", SegmentPosition(SEGMENT_ID, OFFSET_M), 0.0, motion)
    return WorldHazardSpawns(
        graph_id=graph.graph_id,
        probabilities_hash=graph.forecast_hash(),
        seed=0,
        duration_s=DURATION_S,
        conditions=(),
        events=(pedestrian,),
        parked=parked,
    )


def parked_car_spawns(graph: WorldRoadGraph, trigger_m: float) -> WorldHazardSpawns:
    """A car parked on the shoulder, and a pedestrian past its front bumper who crosses once the car is near."""
    center_m = OFFSET_M - BUMPER_TO_WALKER_M - ParkedVehicle.half_length_m
    parked = ParkedVehicle(SegmentPosition(SEGMENT_ID, center_m), PARKED_RIGHT_M)
    motion = PedestrianMotion(WalkerBehavior.CROSS, trigger_m, start_off_m=HIDDEN_WALKER_RIGHT_M)
    return placed_spawns(graph, motion, (parked,))


def reveal_m(graph: WorldRoadGraph, spawns: WorldHazardSpawns) -> float:
    """How near a car on the lane center comes before it sees the waiting pedestrian, in meters."""
    segment = graph.get_segment(SEGMENT_ID)
    event = spawns.events[0]
    path = walker_path(segment, event.position.offset_m, event.motion)
    blockers = [parked_footprint(graph.get_segment(vehicle.position.segment_id), vehicle)
                for vehicle in spawns.parked]
    offset_m = 0.0
    while offset_m < OFFSET_M:
        x, y, _ = segment.point_at(offset_m)
        if in_sight((x, y), (path.x, path.y), math.inf, blockers):
            return math.hypot(path.x - x, path.y - y)
        offset_m += 0.1
    return 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--trigger-m", type=float, default=30.0,
                        help="how near the car comes before the pedestrian moves (default 30)")
    parser.add_argument("--parked-trigger-m", type=float, default=22.0,
                        help="the same, for the pedestrian hidden by the parked car (default 22)")
    parser.add_argument("--list", action="store_true", help="print the scenarios without writing files")
    args = parser.parse_args()

    graph = WorldRoadGraph.from_template("town10")
    graph.get_segment(SEGMENT_ID)
    origin, destination = graph.spawn_points[ORIGIN], graph.spawn_points[DESTINATION]
    driver = DriverModel(safety=DrivingSafetyReq())
    scenarios = {}
    for behavior, motion in BEHAVIORS.items():
        if motion.behavior != WalkerBehavior.STAND:
            motion = PedestrianMotion(motion.behavior, args.trigger_m, motion.speed_mps, motion.against_traffic)
        scenarios[behavior] = placed_spawns(graph, motion)
    scenarios["parked-car"] = parked_car_spawns(graph, args.parked_trigger_m)
    print(f"parked-car: the waiting pedestrian is hidden until the car is "
          f"{reveal_m(graph, scenarios['parked-car']):.1f} m from it")

    OUTPUT.mkdir(exist_ok=True)
    written = []
    for behavior, spawns in scenarios.items():
        for mode in MODES:
            route = Planner.route(origin, destination, graph, mode=mode)
            name = f"town10-r{ORIGIN}to{DESTINATION}-ped-{behavior}-{mode}"
            path = OUTPUT / f"{name}.json.gz"
            if not args.list:
                Driver.scenario(graph, spawns, route, driver=driver, name=name).save(path)
            print(f"{path}  {route.estimated_time_s:5.1f} s planned")
            written.append(path)
    print(f"{len(written)} scenario files{' (not written)' if args.list else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
