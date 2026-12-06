"""Fit the planner's stop loss at traffic lights from recorded drives.

On a forecast with a signal lead the car meets each light at an unknown point
of its cycle, and the planner plans the mean wait: the share of the cycle that
is not green, times half that red time plus `planner.traffic.stop_loss_s`, the
time a stop costs beyond the wait. The red times come from each map's signals
file, so the stop loss is the one constant to fit.

`drive` needs a running CARLA server and a Python with the CARLA client. On
each map of the study it drives the quickest road of the map's trip once with
no lights, and once per seed with lights in a phase of their own at every
junction. No drive has traffic or pedestrians. `fit` needs neither: it takes
the time each drive added to the drive with no lights, and finds the stop loss
that fits the added times of all maps by least squares.

    python calibrate_lights.py drive
    python calibrate_lights.py fit
    python calibrate_lights.py drive --maps town01 town10 --seeds 1 2 3 4    # a short check
"""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

from pyotter import Driver, Planner, World
from pyotter.core import WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG, load_config
from pyotter.modules.driver.models.driving_scenario_telemetry import DrivingScenarioTelemetry, Outcome
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.world import WorldHazardProbability

STUDY = load_config(Path(__file__).parent / "study.yaml")
SEEDS = tuple(range(1, 13))
TIME_OF_DAY_H = 12.0
DURATION_S = 400.0
FOLDER = Path("runs/calibration/lights")


def trips() -> dict[str, tuple[int, int]]:
    """Each study map's trip, as spawn point indexes."""
    return {template: (int(trip.start_spawn), int(trip.end_spawn)) for template, trip in STUDY.trips.items()}


def lit_graph(template: str, lights: bool) -> WorldRoadGraph:
    """A map with nothing forecast but its lights, each junction in a phase of its own."""
    graph = WorldRoadGraph.from_template(template)
    lead_s = float(STUDY.signal_lead_s) if lights else 0.0
    World.forecast(graph, WorldHazardProbability(f"calibration-{template}", time_of_day_h=TIME_OF_DAY_H,
                                                 signals=lights, signal_lead_s=lead_s))
    return graph


def free_route(template: str) -> PlannerComputedWaypoints:
    """The naive route of a map's trip with no forecast: the quickest lanes, each at its limit."""
    graph = WorldRoadGraph.from_template(template)
    start, end = trips()[template]
    return Planner.route(graph.spawn_points[start], graph.spawn_points[end], graph, mode="naive")


def drive_all(folder: Path, host: str, port: int, only_missing: bool, maps: list[str], seeds: list[int]) -> None:
    """Drive the calibration drives of the given maps and seeds and save their telemetry."""
    from pyotter.modules.driver.carla_runner import run_scenario

    folder.mkdir(parents=True, exist_ok=True)
    for template in maps:
        route = free_route(template)
        print(f"{template}: {route.distance_m:.0f} m, {route.estimated_time_s:.1f} s at the limit")
        for name, lights, seed in [("free", False, 1)] + [(f"seed{seed}", True, seed) for seed in seeds]:
            path = folder / f"{template}-{name}.json.gz"
            if only_missing and path.exists():
                continue
            graph = lit_graph(template, lights)
            spawns = World.roll_hazards(graph, WorldHazardLibrary(), seed, duration_s=DURATION_S)
            scenario = Driver.scenario(graph, spawns, replace(route, forecast_hash=graph.forecast_hash()),
                                       name=f"{template}-{name}")
            telemetry = run_scenario(scenario, host=host, port=port, log=lambda line: None)
            telemetry.save(path)
            print(f"  {name}: {telemetry.outcome.value} after {telemetry.duration_s:.1f} s", flush=True)


def arrived_s(path: Path) -> float | None:
    """How long a saved drive took, or None, with the reason printed, if it is missing or did not arrive."""
    if not path.exists():
        print(f"  left out {path.name}: not driven yet")
        return None
    telemetry = DrivingScenarioTelemetry.load(path)
    if telemetry.outcome is not Outcome.ARRIVED:
        print(f"  left out {path.name}: {telemetry.outcome.value} after {telemetry.duration_s:.1f} s")
        return None
    return telemetry.duration_s


def fit(folder: Path, maps: list[str], seeds: list[int]) -> None:
    """Fit the stop loss to the saved drives of the given maps and seeds and print it beside the configured one."""
    rows = []
    for template in maps:
        graph = lit_graph(template, True)
        cycles = [graph.signal_cycle(step.segment_id) for step in free_route(template).steps
                  if graph.has_signal(step.segment_id)]
        wait_s = sum(0.5 * (cycle_s - green_s) ** 2 / cycle_s for green_s, cycle_s in cycles)
        stops = sum((cycle_s - green_s) / cycle_s for green_s, cycle_s in cycles)
        free_s = arrived_s(folder / f"{template}-free.json.gz")
        driven = [arrived_s(folder / f"{template}-seed{seed}.json.gz") for seed in seeds]
        added = [time_s - free_s for time_s in driven if time_s is not None] if free_s is not None else []
        if added:
            rows.append((template, len(cycles), free_s, added, wait_s, stops))
    if not rows:
        print("no drives to fit")
        return
    # Least squares for one constant: added = wait + stop_loss * stops.
    above = sum(stops * (time_s - wait_s) for _, _, _, added, wait_s, stops in rows for time_s in added)
    below = sum(stops * stops for _, _, _, added, _, stops in rows for _ in added)
    stop_loss_s = max(0.0, above / below)
    print("map      lights  drives  free (s)  mean added (s)  spread (s)  planned added (s)")
    for template, lights, free_s, added, wait_s, stops in rows:
        mean = sum(added) / len(added)
        spread = (sum((time_s - mean) ** 2 for time_s in added) / len(added)) ** 0.5
        print(f"{template:<8} {lights:>6}  {len(added):>6}  {free_s:>8.1f}  {mean:>14.1f}  {spread:>10.1f}  "
              f"{wait_s + stop_loss_s * stops:>17.1f}")
    print(f"planner.traffic.stop_loss_s: {stop_loss_s:.1f}   (configured: {CONFIG.planner.traffic.stop_loss_s:g})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("drive", "fit"))
    parser.add_argument("--folder", type=Path, default=FOLDER, help="where the drives' telemetry is kept")
    parser.add_argument("--host", default=CONFIG.carla.host)
    parser.add_argument("--port", type=int, default=CONFIG.carla.port)
    parser.add_argument("--only-missing", action="store_true", help="drive only the drives with no saved telemetry")
    parser.add_argument("--maps", nargs="+", default=list(trips()), help="the maps to drive or fit (default: all)")
    parser.add_argument("--seeds", nargs="+", type=int, default=list(SEEDS), help="the seeds to drive or fit")
    args = parser.parse_args()
    if args.action == "drive":
        drive_all(args.folder, args.host, args.port, args.only_missing, args.maps, args.seeds)
    else:
        fit(args.folder, args.maps, args.seeds)


if __name__ == "__main__":
    main()
