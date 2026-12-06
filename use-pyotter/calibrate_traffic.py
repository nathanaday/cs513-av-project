"""Fit the planner's traffic time constants from recorded drives.

The planner lengthens its planned time for forecast traffic and for traffic
lights with three constants, `planner.traffic` in pyotter/config.yaml:
`k_ref`, `signal_delay_s` and `queue_delay_s`. This script drives one Town10
route at several traffic densities, a few seeds each, and fits the constants
to the time each drive took.

`drive` needs a running CARLA server and a Python with the CARLA client. It
drives the route once with no traffic and no traffic lights, once with lights
and no traffic, and once per density and seed, and saves each drive's
telemetry. The route is planned on the map with no forecast, so every drive
follows the same lanes at the same target speeds.

`fit` needs neither, and works in two steps, each by least squares over all
drives. The whole trip's time cannot tell `k_ref` from the two delays, because
the waits at lights are several times larger than the time lost behind traffic.
So `k_ref` is fit first, from the part of each drive that lights touch least:
the time the car spent moving on the roads that do not lead into a light,
beyond the same time in the drive with lights and no traffic. A search over
`k_ref` finds the value whose planned time on those roads is closest. With
`k_ref` fixed, `signal_delay_s` and `queue_delay_s` are the pair, neither below
zero, whose planned time for the whole trip is closest to the time each drive
added to the drive with no traffic and no lights. It prints the constants to
put in config.yaml.

    python calibrate_traffic.py drive
    python calibrate_traffic.py fit
    python calibrate_traffic.py fit --folder runs/calibration/traffic
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace

from pyotter import Driver, Planner, World
from pyotter.core import WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver.models.driving_scenario_telemetry import DrivingScenarioTelemetry, Outcome, Signal
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.planner.utilities import traffic_times
from pyotter.modules.world import WorldHazardProbability

ORIGIN, DESTINATION = 18, 127
DENSITIES_PER_KM = (5.0, 10.0, 15.0, 20.0, 30.0)
SEEDS = (1, 2, 3, 4)
TIME_OF_DAY_H = 8.0
DURATION_S = 400.0
FOLDER = Path("runs/calibration/traffic")
K_REF_GRID = tuple(round(1.0 + 0.5 * step, 1) for step in range(119))   # 1 to 60 cars per km
STANDING_MPS = 0.3             # below this the car is waiting, not driving


@dataclass(frozen=True)
class Drive:
    """One calibration drive.

    Attributes:
        signals: Whether the traffic lights are in force.
        per_km: The forecast traffic density on every road.
        seed: The seed of the roll.
    """

    signals: bool
    per_km: float
    seed: int

    @property
    def name(self) -> str:
        if not self.signals:
            return "free"
        return f"k{self.per_km:02.0f}-seed{self.seed}"

    def graph(self) -> WorldRoadGraph:
        """Town10 with this drive's forecast."""
        graph = WorldRoadGraph.from_template("town10")
        recipe = WorldHazardProbability(f"calibration-{self.name}", time_of_day_h=TIME_OF_DAY_H,
                                        signals=self.signals, traffic_per_km=self.per_km)
        World.forecast(graph, recipe)
        return graph


FREE = Drive(False, 0.0, 1)
LIGHTS_ONLY = Drive(True, 0.0, 1)
DRIVES = (FREE, LIGHTS_ONLY) + tuple(Drive(True, per_km, seed) for per_km in DENSITIES_PER_KM for seed in SEEDS)


def free_route() -> PlannerComputedWaypoints:
    """The naive route on the map with no forecast: the quickest lanes, each at its limit."""
    graph = WorldRoadGraph.from_template("town10")
    return Planner.route(graph.spawn_points[ORIGIN], graph.spawn_points[DESTINATION], graph, mode="naive")


def drive_all(folder: Path, host: str, port: int, only_missing: bool) -> None:
    """Drive every calibration drive and save its telemetry."""
    from pyotter.modules.driver.carla_runner import run_scenario

    folder.mkdir(parents=True, exist_ok=True)
    route = free_route()
    print(f"route {ORIGIN} to {DESTINATION}: {route.distance_m:.0f} m, {route.estimated_time_s:.1f} s at the limit")
    for drive in DRIVES:
        path = folder / f"{drive.name}.json.gz"
        if only_missing and path.exists():
            continue
        graph = drive.graph()
        spawns = World.roll_hazards(graph, WorldHazardLibrary(), drive.seed, duration_s=DURATION_S)
        scenario = Driver.scenario(graph, spawns, replace(route, forecast_hash=graph.forecast_hash()), name=drive.name)
        telemetry = run_scenario(scenario, host=host, port=port, log=lambda line: None)
        telemetry.save(path)
        print(f"  {drive.name}: {len(spawns.traffic)} traffic cars, {telemetry.outcome.value} "
              f"after {telemetry.duration_s:.1f} s", flush=True)


def planned_added_s(route: PlannerComputedWaypoints, graph: WorldRoadGraph, k_ref: float, signal_delay_s: float,
                    queue_delay_s: float, steps: list[int] | None = None) -> float:
    """The time the planner's model adds on a forecast, for chosen constants.

    Args:
        steps: The indexes of the route's steps to count. None counts them all.
    """
    constants = SimpleNamespace(k_ref=k_ref, signal_delay_s=signal_delay_s, queue_delay_s=queue_delay_s,
                                stop_loss_s=CONFIG.planner.traffic.stop_loss_s)
    times = traffic_times(graph, constants)
    added_s = 0.0
    for index, step in enumerate(route.steps):
        if steps is None or index in steps:
            planned_s = times[step.segment_id].time_s(step.start_offset_m, step.end_offset_m, step.target_speed_kmh)
            added_s += planned_s - step.distance_m / (step.target_speed_kmh / 3.6)
    return added_s


def open_road(route: PlannerComputedWaypoints, graph: WorldRoadGraph) -> list[int]:
    """The indexes of the route's steps that are outside a junction and do not lead into a traffic light."""
    ids = route.segment_ids
    found = []
    for index, segment_id in enumerate(ids):
        into_light = index + 1 < len(ids) and graph.has_signal(ids[index + 1])
        if not graph.get_segment(segment_id).in_junction and not into_light:
            found.append(index)
    return found


def moving_s(telemetry: DrivingScenarioTelemetry, route: PlannerComputedWaypoints, steps: list[int]) -> float:
    """The seconds a drive spent moving on chosen steps of the route."""
    ends, driven_m = [], 0.0
    for step in route.steps:
        driven_m += step.distance_m
        ends.append(driven_m)
    index, total_s = 0, 0.0
    for progress_m, speed_mps in zip(telemetry.signals[Signal.PROGRESS_M], telemetry.signals[Signal.SPEED_MPS]):
        while index < len(ends) - 1 and progress_m >= ends[index]:
            index += 1
        if index in steps and abs(speed_mps) > STANDING_MPS:
            total_s += telemetry.delta_s
    return total_s


def best_k_ref(planned_s, held_s: list[float]) -> tuple[float, float, list[float]]:
    """The `k_ref` on the grid whose planned time behind traffic is closest to the drives.

    Args:
        planned_s: Gives, for a `k_ref`, the planned time behind traffic per drive.
        held_s: Per drive, the time it spent moving on open road beyond the drive without traffic.

    Returns:
        The `k_ref`, its root mean squared error, and every `k_ref` that fits within 0.1 s of it.
    """
    errors = {}
    for k_ref in K_REF_GRID:
        squared = sum((planned - held) ** 2 for planned, held in zip(planned_s(k_ref), held_s))
        errors[k_ref] = math.sqrt(squared / len(held_s))
    best = min(errors, key=errors.get)
    return best, errors[best], [k_ref for k_ref, error in errors.items() if error - errors[best] < 0.1]


def best_delays(held_s: list[float], lights: list[float], queued: list[float], added_s: list[float],
                ) -> tuple[float, float, float]:
    """The signal and queue delays, neither below zero, with the least squared error.

    Args:
        held_s: Per drive, the time the model adds on roads.
        lights: Per drive, the traffic lights on the route.
        queued: Per drive, the traffic cars expected on the roads into those lights.
        added_s: Per drive, the time the drive took beyond the free drive.

    Returns:
        The signal delay, the queue delay, and the root mean squared error.
    """
    rest = [observed - held for observed, held in zip(added_s, held_s)]

    def error(signal_s: float, queue_s: float) -> float:
        return sum((r - signal_s * n - queue_s * q) ** 2 for r, n, q in zip(rest, lights, queued))

    nn = sum(n * n for n in lights)
    qq = sum(q * q for q in queued)
    nq = sum(n * q for n, q in zip(lights, queued))
    nr = sum(n * r for n, r in zip(lights, rest))
    qr = sum(q * r for q, r in zip(queued, rest))
    choices = [(0.0, 0.0)]
    if nn > 0.0:
        choices.append((max(0.0, nr / nn), 0.0))
    if qq > 0.0:
        choices.append((0.0, max(0.0, qr / qq)))
    determinant = nn * qq - nq * nq
    if determinant > 1e-9:
        signal_s, queue_s = (nr * qq - qr * nq) / determinant, (qr * nn - nr * nq) / determinant
        if signal_s >= 0.0 and queue_s >= 0.0:
            choices.append((signal_s, queue_s))
    signal_s, queue_s = min(choices, key=lambda choice: error(*choice))
    return signal_s, queue_s, math.sqrt(error(signal_s, queue_s) / len(rest))


def arrived(folder: Path, drive: Drive) -> DrivingScenarioTelemetry | None:
    """A drive's telemetry, or None, with the reason printed, for one that is missing or did not arrive."""
    path = folder / f"{drive.name}.json.gz"
    if not path.exists():
        print(f"  left out {drive.name}: not driven yet")
        return None
    telemetry = DrivingScenarioTelemetry.load(path)
    if telemetry.outcome is not Outcome.ARRIVED:
        print(f"  left out {drive.name}: {telemetry.outcome.value} after {telemetry.duration_s:.1f} s")
        return None
    return telemetry


def print_means(title: str, drives: list[Drive], driven: list[float], planned: list[float]) -> None:
    """Print the mean driven and planned seconds of the drives at each density."""
    print(f"  {title}, mean by density (cars per km: driven, planned):")
    for per_km in sorted({drive.per_km for drive in drives}):
        chosen = [index for index, drive in enumerate(drives) if drive.per_km == per_km]
        print(f"    {per_km:>4.0f}: {sum(driven[index] for index in chosen) / len(chosen):6.1f} s, "
              f"{sum(planned[index] for index in chosen) / len(chosen):6.1f} s")


def fit(folder: Path) -> None:
    """Fit the three constants to the saved drives and print them."""
    route = free_route()
    free, lights_only = arrived(folder, FREE), arrived(folder, LIGHTS_ONLY)
    if free is None or lights_only is None:
        raise SystemExit("the fit needs the drive with no lights and the drive with lights and no traffic")
    print(f"route {ORIGIN} to {DESTINATION}: {route.distance_m:.0f} m, planned {route.estimated_time_s:.1f} s "
          f"at the limit, driven in {free.duration_s:.1f} s with no traffic and no lights")
    found = [(drive, arrived(folder, drive)) for drive in DRIVES[2:]]
    drives = [LIGHTS_ONLY] + [drive for drive, telemetry in found if telemetry is not None]
    runs = [lights_only] + [telemetry for _, telemetry in found if telemetry is not None]
    graphs = [drive.graph() for drive in drives]

    open_steps = open_road(route, LIGHTS_ONLY.graph())
    open_s = sum(route.steps[index].estimated_time_s for index in open_steps)
    without_traffic_s = moving_s(lights_only, route, open_steps)
    held_s = [moving_s(run, route, open_steps) - without_traffic_s for run in runs]

    def planned_held_s(k_ref: float) -> list[float]:
        return [planned_added_s(route, graph, k_ref, 0.0, 0.0, open_steps) for graph in graphs]

    k_ref, held_error_s, close = best_k_ref(planned_held_s, held_s)

    added_s = [run.duration_s - free.duration_s for run in runs]
    on_roads = [planned_added_s(route, graph, k_ref, 0.0, 0.0) for graph in graphs]
    lights = [planned_added_s(route, graph, k_ref, 1.0, 0.0) - road for graph, road in zip(graphs, on_roads)]
    queued = [planned_added_s(route, graph, k_ref, 0.0, 1.0) - road for graph, road in zip(graphs, on_roads)]
    signal_s, queue_s, added_error_s = best_delays(on_roads, lights, queued, added_s)
    planned = [planned_added_s(route, graph, k_ref, signal_s, queue_s) for graph in graphs]

    print(f"  {'drive':<12} {'lights':>6} {'queued':>7} {'held s':>7} {'added s':>8} {'planned s':>10}")
    for drive, crossed, waiting, held, observed, model in zip(drives, lights, queued, held_s, added_s, planned):
        print(f"  {drive.name:<12} {crossed:>6.0f} {waiting:>7.2f} {held:>7.1f} {observed:>8.1f} {model:>10.1f}")
    print_means(f"time moving on the {open_s:.0f} s of open road, beyond the drive without traffic", drives, held_s,
                planned_held_s(k_ref))
    print_means("time added to the whole trip", drives, added_s, planned)
    print(f"fit over {len(drives)} drives")
    print(f"  k_ref: {k_ref:g} (root mean squared error {held_error_s:.1f} s; any value from {min(close):g} to "
          f"{max(close):g} fits within 0.1 s of it)")
    print(f"  signal_delay_s: {signal_s:.1f}")
    print(f"  queue_delay_s: {queue_s:.1f} (root mean squared error of the whole trip {added_error_s:.1f} s)")
    print(f"configured: k_ref {CONFIG.planner.traffic.k_ref:g}, signal_delay_s "
          f"{CONFIG.planner.traffic.signal_delay_s:g}, queue_delay_s {CONFIG.planner.traffic.queue_delay_s:g}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("drive", "fit"))
    parser.add_argument("--folder", type=Path, default=FOLDER, help="where the drives' telemetry is kept")
    parser.add_argument("--host", default=CONFIG.carla.host)
    parser.add_argument("--port", type=int, default=CONFIG.carla.port)
    parser.add_argument("--only-missing", action="store_true", help="drive only the drives with no saved telemetry")
    args = parser.parse_args()
    if args.action == "drive":
        drive_all(args.folder, args.host, args.port, args.only_missing)
    else:
        fit(args.folder)


if __name__ == "__main__":
    main()
