"""Write scenarios with one hand-placed pedestrian that is certain to appear, one per behavior and driver.

The pedestrian waits at the roadside beside a straight lane of the Town10
route from spawn point 35 to 2. When the car comes within the trigger
distance it stands still, walks toward the car beside the lane, or crosses
the lane. Nothing is rolled, so every run of a file meets the same pedestrian.

The forecast is left empty, so the planner does not know about the
pedestrian, and the naive and risk-aware routes are the same. Only the naive
and cautious drivers are written.

    python make_pedestrian_scenarios.py              # writes runs/town10-r35to2-ped-*.json.gz
    python make_pedestrian_scenarios.py --trigger-m 20
    python make_pedestrian_scenarios.py --list       # only prints what it would write
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pyotter import Driver, Planner
from pyotter.core import DrivingSafetyReq, WorldRoadGraph
from pyotter.core.models.world_road_graph import SegmentPosition
from pyotter.modules.driver import DriverModel
from pyotter.modules.world import EventSpawn, PedestrianMotion, WalkerBehavior, WorldHazardSpawns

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


def placed_spawns(graph: WorldRoadGraph, motion: PedestrianMotion) -> WorldHazardSpawns:
    """Spawns with no conditions, no sun, and only the one pedestrian, present from the start."""
    pedestrian = EventSpawn("pedestrian", SegmentPosition(SEGMENT_ID, OFFSET_M), 0.0, motion)
    return WorldHazardSpawns(
        graph_id=graph.graph_id,
        probabilities_hash=graph.forecast_hash(),
        seed=0,
        duration_s=DURATION_S,
        conditions=(),
        events=(pedestrian,),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--trigger-m", type=float, default=30.0,
                        help="how near the car comes before the pedestrian moves (default 30)")
    parser.add_argument("--list", action="store_true", help="print the scenarios without writing files")
    args = parser.parse_args()

    graph = WorldRoadGraph.from_template("town10")
    graph.get_segment(SEGMENT_ID)
    origin, destination = graph.spawn_points[ORIGIN], graph.spawn_points[DESTINATION]
    driver = DriverModel(safety=DrivingSafetyReq())
    OUTPUT.mkdir(exist_ok=True)
    written = []
    for behavior, motion in BEHAVIORS.items():
        if motion.behavior != WalkerBehavior.STAND:
            motion = PedestrianMotion(motion.behavior, args.trigger_m, motion.speed_mps, motion.against_traffic)
        spawns = placed_spawns(graph, motion)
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
