"""Measure what CARLA's Traffic Manager and traffic lights do, on a running CARLA server.

pyotter hands its traffic cars to Traffic Manager and reads CARLA's traffic
lights. This script answers the five questions that design rests on. Each
answer is printed with the numbers behind it.

1. Is a run with traffic repeatable? One scenario with about 30 traffic cars
   is driven three times, and every signal of the car and every traffic
   car's track are compared. Whether the map is reloaded before each run is
   `driver.runner.traffic.reload_world` in pyotter/config.yaml.
2. Do traffic cars keep to their paths? Each track of the first run is
   compared with the itinerary its car was rolled with. One more car is given
   a path that ends, to see what it does next.
3. What do the traffic lights do? The lights of each junction, the lanes each
   controls, and the changes of every light after a reset, twice.
4. Do traffic cars brake for the car and for walkers? A traffic car meets a
   car standing in its lane, and a walker crossing it.
5. Does a red-light runner cross on red, and does it brake for a vehicle in
   its path? A car with lights ignored is started at speed upstream of a red
   light: alone, with lights obeyed, with a car standing in the junction, and
   with a car crossing at a constant speed.

The script needs a Python with the CARLA client, such as the toolchain image
on CARC. The server's settings are restored and every actor removed afterwards.

    python measure_traffic.py                    # all five questions
    python measure_traffic.py --question 3 5
"""

from __future__ import annotations

import argparse
import math

from pyotter import Driver, Planner, World
from pyotter.core import WorldHazardLibrary, WorldRoadGraph
from pyotter.core.models.world_road_graph import RoadSegment, SegmentPosition
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver.models.driving_scenario_telemetry import DrivingScenarioTelemetry, Signal
from pyotter.modules.driver.road_users import walker_path
from pyotter.modules.driver.traffic import ItineraryProgress
from pyotter.modules.driver.traffic_actors import TrafficLights
from pyotter.modules.world import WorldHazardProbability

TICK_S = CONFIG.driver.tick_s
PORT = CONFIG.carla.traffic_manager_port
TRAFFIC = CONFIG.driver.runner.traffic
ORIGIN, DESTINATION = 18, 127
REPEATS = 3
PER_KM = 10.0                  # about 30 traffic cars on Town10
SEED = 3
STRAIGHT_LANE = "r20.s0.l5"    # 55 m, straight
LONG_LANE = "r10.s0.l-2"       # the longest lane
RUNNER_LANE = "r255.s0.l-1"    # through junction 189, red for 44 s after a reset
CROSSING_LANE = "r467.s0.l-1"  # crosses the runner's lane in junction 189
CAR_BLUEPRINT = "vehicle.tesla.model3"
CRUISE_KMH = 26.0
CRUISE_MPS = 7.0
SETTLE_TICKS = 20
LIGHT_WATCH_S = 130.0


class Bench:
    """A synchronous world with Traffic Manager, and the actors a measurement places in it."""

    def __init__(self, carla, client, graph: WorldRoadGraph):
        self.carla, self.client, self.graph = carla, client, graph
        self.world = client.get_world()
        self.map = self.world.get_map()
        self.library = self.world.get_blueprint_library()
        self.manager = client.get_trafficmanager(PORT)
        self.actors = []

    def __enter__(self) -> Bench:
        self.original = self.world.get_settings()
        settings = self.world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = TICK_S
        self.world.apply_settings(settings)
        self.manager.set_synchronous_mode(True)
        self.manager.set_random_device_seed(SEED)
        self.manager.set_hybrid_physics_mode(False)
        return self

    def __exit__(self, *error) -> None:
        self.clear()
        self.manager.set_synchronous_mode(False)
        self.world.apply_settings(self.original)

    def tick(self, ticks: int = 1) -> None:
        for _ in range(ticks):
            self.world.tick()

    def place(self, segment_id: str, offset_m: float):
        """The transform of a point on a lane, facing along it, lifted clear of the road."""
        segment = self.graph.get_segment(segment_id)
        x, y, z = segment.point_at(offset_m)
        location = self.carla.Location(x, y, z + CONFIG.driver.runner.spawn_lift_m)
        return self.carla.Transform(location, self.carla.Rotation(yaw=segment.heading_at(offset_m)))

    def spawn_car(self, transform, hero: bool = False):
        blueprint = self.library.find(CAR_BLUEPRINT)
        if hero:
            blueprint.set_attribute("role_name", "hero")
        actor = self.world.spawn_actor(blueprint, transform)
        self.actors.append(actor)
        return actor

    def spawn_walker(self, x: float, y: float, z: float, yaw_deg: float):
        blueprint = sorted(self.library.filter("walker.pedestrian.*"), key=lambda found: found.id)[0]
        place = self.carla.Transform(self.carla.Location(x, y, z + 1.0), self.carla.Rotation(yaw=yaw_deg))
        actor = self.world.spawn_actor(blueprint, place)
        self.actors.append(actor)
        return actor

    def collisions_of(self, actor) -> list[str]:
        """A list that fills with the type of each actor this one hits."""
        hits = []
        sensor = self.world.spawn_actor(self.library.find("sensor.other.collision"), self.carla.Transform(),
                                        attach_to=actor)
        sensor.listen(lambda event: hits.append(event.other_actor.type_id))
        self.actors.append(sensor)
        return hits

    def hand_over(self, actor, itinerary: list[str], ignore_lights: bool = False) -> None:
        """Give a car to Traffic Manager the way a run does: its path, its speed, lane changes off."""
        points = ItineraryProgress(self.graph, tuple(itinerary)).path_ahead()
        self.manager.auto_lane_change(actor, False)
        self.manager.ignore_lights_percentage(actor, 100.0 if ignore_lights else 0.0)
        self.manager.set_desired_speed(actor, CRUISE_KMH)
        self.manager.set_path(actor, [self.carla.Location(x, y, z) for x, y, z in points])
        actor.set_autopilot(True, PORT)

    def push(self, actor, speed_mps: float) -> None:
        """Set a car's velocity along its heading."""
        yaw = math.radians(actor.get_transform().rotation.yaw)
        actor.set_target_velocity(self.carla.Vector3D(speed_mps * math.cos(yaw), speed_mps * math.sin(yaw), 0.0))

    def hold(self, actor) -> None:
        actor.apply_control(self.carla.VehicleControl(brake=1.0, hand_brake=True))

    def clear(self) -> None:
        """Remove every actor this bench placed."""
        for actor in self.actors:
            if actor.type_id.startswith("sensor."):
                actor.stop()
            elif actor.type_id.startswith("vehicle."):
                actor.set_autopilot(False, PORT)
        self.client.apply_batch_sync([self.carla.command.DestroyActor(actor.id) for actor in self.actors])
        self.actors = []
        self.tick(5)


def speed_of(actor) -> float:
    velocity = actor.get_velocity()
    return math.hypot(velocity.x, velocity.y)


def apart(first, second) -> float:
    """The distance between two actors' centers, on the ground."""
    a, b = first.get_location(), second.get_location()
    return math.hypot(a.x - b.x, a.y - b.y)


def straight_on(graph: WorldRoadGraph, segment_id: str, hops: int = 8) -> list[str]:
    """An itinerary from a lane that takes the straightest successor at each end."""
    itinerary = [segment_id]
    for _ in range(hops):
        segment = graph.get_segment(itinerary[-1])
        heading = segment.heading_at(segment.length_m)

        def turn(next_id: str) -> float:
            after = graph.get_segment(next_id)
            return abs((after.heading_at(after.length_m) - heading + 180.0) % 360.0 - 180.0)

        itinerary.append(min(sorted(segment.successors), key=turn))
    return itinerary


def upstream(graph: WorldRoadGraph, segment_id: str, back_m: float) -> tuple[SegmentPosition, list[str]]:
    """The point a distance before a lane's start, and the lanes from there to that start."""
    predecessors = graph.predecessors()
    chain = []
    while True:
        before = sorted(predecessors[segment_id])[0]
        chain.insert(0, before)
        length_m = graph.get_segment(before).length_m
        if back_m <= length_m:
            return SegmentPosition(before, length_m - back_m), chain
        back_m -= length_m
        segment_id = before


def distance_to_lane(segment: RoadSegment, x: float, y: float) -> float:
    """The distance from a point to a lane's centerline, to the nearest of its points."""
    return min(math.hypot(point.x - x, point.y - y) for point in segment.centerline)


def scenario(graph: WorldRoadGraph):
    """Town10 with lights and about 30 traffic cars, and the naive route across it."""
    recipe = WorldHazardProbability("measure-traffic", time_of_day_h=8.0, signals=True, traffic_per_km=PER_KM)
    World.forecast(graph, recipe)
    spawns = World.roll_hazards(graph, WorldHazardLibrary(), SEED, duration_s=300.0)
    route = Planner.route(graph.spawn_points[ORIGIN], graph.spawn_points[DESTINATION], graph, mode="naive")
    return Driver.scenario(graph, spawns, route, name="measure-traffic")


def drive_repeats(host: str, port: int) -> tuple[object, list[DrivingScenarioTelemetry]]:
    """Drive the scenario `REPEATS` times."""
    from pyotter.modules.driver.carla_runner import run_scenario

    built = scenario(WorldRoadGraph.from_template("town10"))
    runs = [run_scenario(built, host=host, port=port, log=lambda line: None) for _ in range(REPEATS)]
    return built, runs


def question_1(built, runs: list[DrivingScenarioTelemetry]) -> None:
    """Compare every signal of the car and every traffic car's track between repeats."""
    print(f"1. Is a run repeatable? {len(built.spawns.traffic)} traffic cars, the car on route {ORIGIN} to "
          f"{DESTINATION}, {REPEATS} runs, reload_world {TRAFFIC.reload_world}")
    first = runs[0]
    for index, run in enumerate(runs[1:], start=2):
        if len(run.signals[Signal.TIME_S]) != len(first.signals[Signal.TIME_S]):
            print(f"   run {index}: {run.duration_s:.2f} s against {first.duration_s:.2f} s in run 1")
            continue
        worst_signal = max(abs(a - b) for signal in Signal for a, b in zip(first.signals[signal], run.signals[signal]))
        worst_track = 0.0
        for one, other in zip(first.road_users, run.road_users):
            steps = zip(one.x, one.y, other.x, other.y)
            worst_track = max([worst_track] + [math.hypot(x - u, y - v) for x, y, u, v in steps])
        same_events = first.events == run.events
        print(f"   run {index} against run 1: largest difference in any signal of the car {worst_signal:g}, "
              f"in any traffic car's position {worst_track:g} m, same events {same_events}")
    print(f"   run 1: {first.outcome.value} after {first.duration_s:.1f} s")


def question_2(carla, client, built, run: DrivingScenarioTelemetry) -> None:
    """Compare each traffic car's track with its itinerary, then let one car's path end."""
    graph = built.graph
    rolled = {(car.position.segment_id, round(car.position.offset_m, 2)): car for car in built.spawns.traffic}
    kept, worst_m = 0, 0.0
    tracks = [track for track in run.road_users if track.kind == "traffic"]
    for track in tracks:
        car = rolled[(track.detail["segment_id"], track.detail["offset_m"])]
        lanes = [graph.get_segment(segment_id) for segment_id in car.itinerary]
        off_m = max(min(distance_to_lane(lane, x, y) for lane in lanes) for x, y in zip(track.x, track.y))
        worst_m = max(worst_m, off_m)
        kept += off_m < CONFIG.driver.runner.traffic.lane_end_reach_m
    print(f"2. Do traffic cars keep to their paths? {kept} of {len(tracks)} stayed on their itineraries for "
          f"{run.duration_s:.0f} s; the furthest any was from its own: {worst_m:.2f} m")

    with Bench(carla, client, graph) as bench:
        itinerary = straight_on(graph, LONG_LANE, hops=2)
        car = bench.spawn_car(bench.place(LONG_LANE, 20.0))
        bench.tick(SETTLE_TICKS)
        bench.hand_over(car, itinerary)
        start = car.get_location()
        end = graph.get_segment(itinerary[-1])
        end_x, end_y, _ = end.point_at(end.length_m)
        passed_s, driven_after_m, last = None, 0.0, start
        for tick in range(round(90.0 / TICK_S)):
            bench.tick()
            here = car.get_location()
            if passed_s is None and math.hypot(here.x - end_x, here.y - end_y) < TRAFFIC.lane_end_reach_m:
                passed_s = tick * TICK_S
            if passed_s is not None:
                driven_after_m += math.hypot(here.x - last.x, here.y - last.y)
            last = here
        if passed_s is None:
            print("   the car with a short path did not reach the end of it in 90 s")
        else:
            print(f"   a car whose path ended after {passed_s:.1f} s drove on for {driven_after_m:.0f} m in the "
                  f"next {90.0 - passed_s:.0f} s, at {speed_of(car):.1f} m/s at the end: it chooses its own way")


def question_3(carla, client, graph: WorldRoadGraph) -> None:
    """List the lights and the lanes they control, and log every change after a reset, twice."""
    graph.set_signals(True)
    with Bench(carla, client, graph) as bench:
        lights = TrafficLights(carla, bench.world, graph)
        actors = sorted(bench.world.get_actors().filter("traffic.traffic_light*"), key=lambda light: light.id)
        by_light: dict[int, list[str]] = {}
        for segment_id, light in lights.by_lane.items():
            by_light.setdefault(light.id, []).append(segment_id)
        junctions = sorted({graph.get_segment(segment_id).junction_id for segment_id in lights.by_lane})
        print(f"3. What do the lights do? {len(actors)} lights control {len(lights.by_lane)} junction lanes "
              f"in junctions {junctions}")
        without = sorted(junction.id for junction in graph.get_junctions() if junction.id not in junctions)
        print(f"   junctions with no lights: {without}")
        for light in actors:
            lanes = sorted(by_light.get(light.id, []))
            junction = graph.get_segment(lanes[0]).junction_id if lanes else None
            print(f"   light {light.id}, junction {junction}: green {light.get_green_time():g} s, yellow "
                  f"{light.get_yellow_time():g} s, red {light.get_red_time():g} s, lanes {lanes}")
        logs = []
        for _ in range(2):
            lights.reset()
            bench.tick(SETTLE_TICKS)
            state = {light.id: None for light in actors}
            log = []
            for tick in range(round(LIGHT_WATCH_S / TICK_S)):
                for light in actors:
                    if str(light.state) != state[light.id]:
                        state[light.id] = str(light.state)
                        log.append((round(tick * TICK_S, 2), light.id, state[light.id]))
                bench.tick()
            logs.append(log)
        print(f"   after a reset, {len(logs[0])} changes in {LIGHT_WATCH_S:g} s; the same twice: {logs[0] == logs[1]}")
        for light in actors:
            greens = [time_s for time_s, light_id, state in logs[0] if light_id == light.id and state == "Green"]
            if len(greens) > 1:
                print(f"   light {light.id}: green at {greens[0]:g} s, then every {greens[1] - greens[0]:g} s")


def question_4(carla, client, graph: WorldRoadGraph) -> None:
    """Put a standing car, then a crossing walker, in front of a traffic car."""
    print("4. Do traffic cars brake for the car and for walkers?")
    with Bench(carla, client, graph) as bench:
        for hero in (True, False):
            car = bench.spawn_car(bench.place(LONG_LANE, 20.0))
            standing = bench.spawn_car(bench.place(LONG_LANE, 90.0), hero=hero)
            hits = bench.collisions_of(car)
            for _ in range(SETTLE_TICKS):
                bench.hold(standing)
                bench.tick()
            bench.hand_over(car, straight_on(graph, LONG_LANE))
            least_m, top_mps = math.inf, 0.0
            for _ in range(round(30.0 / TICK_S)):
                bench.hold(standing)
                bench.tick()
                least_m, top_mps = min(least_m, apart(car, standing)), max(top_mps, speed_of(car))
            role = "the role name hero" if hero else "no role name"
            print(f"   a car standing 70 m ahead, with {role}: the traffic car reached {top_mps:.1f} m/s and "
                  f"stopped at {speed_of(car):.2f} m/s, centers {least_m:.2f} m apart, {len(hits)} collisions")
            bench.clear()

        lane = graph.get_segment(STRAIGHT_LANE)
        for step_out_m in (30.0, 14.0):
            car = bench.spawn_car(bench.place(STRAIGHT_LANE, 3.0))
            hits = bench.collisions_of(car)
            path = walker_path(lane, 45.0)
            walker = bench.spawn_walker(path.x, path.y, path.z, path.yaw_deg)
            direction = carla.Vector3D(path.direction_x, path.direction_y, 0.0)
            bench.tick(SETTLE_TICKS)
            first = walker.get_location()
            bench.hand_over(car, straight_on(graph, STRAIGHT_LANE))
            least_m, slowest_mps, walking = math.inf, math.inf, False
            for _ in range(round(25.0 / TICK_S)):
                walking = walking or apart(car, walker) < step_out_m
                here = walker.get_location()
                walked_m = math.hypot(here.x - first.x, here.y - first.y)
                pace = 1.4 if walking and walked_m < 12.0 else 0.0
                walker.apply_control(carla.WalkerControl(direction=direction, speed=pace))
                bench.tick()
                least_m = min(least_m, apart(car, walker))
                if walking:
                    slowest_mps = min(slowest_mps, speed_of(car))
            print(f"   a walker stepping out when the traffic car is {step_out_m:g} m away: the car slowed to "
                  f"{slowest_mps:.2f} m/s, centers {least_m:.2f} m apart, {len(hits)} collisions")
            bench.clear()


def meeting_point(graph: WorldRoadGraph) -> tuple[float, float]:
    """How far along the runner's lane and the crossing lane their centerlines meet."""
    runner, crossing = graph.get_segment(RUNNER_LANE), graph.get_segment(CROSSING_LANE)
    best = (math.inf, 0.0, 0.0)
    for i in range(round(runner.length_m * 4)):
        x, y, _ = runner.point_at(i / 4)
        for j in range(round(crossing.length_m * 4)):
            u, v, _ = crossing.point_at(j / 4)
            best = min(best, (math.hypot(x - u, y - v), i / 4, j / 4))
    return best[1], best[2]


def question_5(carla, client, graph: WorldRoadGraph) -> None:
    """Start a car at speed upstream of a red light, alone and against a car in its path."""
    graph.set_signals(True)
    birth, chain = upstream(graph, RUNNER_LANE, CONFIG.world.red_light_runners.upstream_m)
    itinerary = chain + straight_on(graph, RUNNER_LANE, hops=6)
    runner_m, crossing_m = meeting_point(graph)
    meet_x, meet_y, meet_z = graph.get_segment(RUNNER_LANE).point_at(runner_m)
    line_x, line_y, _ = graph.get_segment(RUNNER_LANE).point_at(0.0)
    approach = sorted(graph.predecessors()[CROSSING_LANE])[0]
    run_up_m = graph.get_segment(approach).length_m - 1.0 + crossing_m
    print(f"5. Does a runner cross on red, and brake for a vehicle in its path? Born {birth.offset_m:.0f} m along "
          f"{birth.segment_id}, {CONFIG.world.red_light_runners.upstream_m:g} m before {RUNNER_LANE}, at {CRUISE_MPS:g} m/s")
    with Bench(carla, client, graph) as bench:
        lights = TrafficLights(carla, bench.world, graph)
        alone_s = None
        for case in ("lights ignored", "lights obeyed", "a car standing in the junction", "a car crossing at a constant speed"):
            lights.reset()
            bench.tick(SETTLE_TICKS)
            runner = bench.spawn_car(bench.place(birth.segment_id, birth.offset_m))
            hits = bench.collisions_of(runner)
            other, leave_s = None, 0.0
            if case.startswith("a car standing"):
                heading = graph.get_segment(CROSSING_LANE).heading_at(crossing_m)
                place = carla.Transform(carla.Location(meet_x, meet_y, meet_z + 0.5), carla.Rotation(yaw=heading))
                other = bench.spawn_car(place, hero=True)
            if case.startswith("a car crossing"):
                other = bench.spawn_car(bench.place(approach, 1.0), hero=True)
                leave_s = alone_s - run_up_m / CRUISE_MPS
            bench.tick(10)
            bench.push(runner, CRUISE_MPS)
            bench.hand_over(runner, itinerary, ignore_lights=case != "lights obeyed")
            entered, reached_s, least_m, slowest_mps = None, None, math.inf, math.inf
            for tick in range(round(25.0 / TICK_S)):
                now_s = tick * TICK_S
                if case.startswith("a car standing"):
                    bench.hold(other)
                if case.startswith("a car crossing"):
                    bench.push(other, CRUISE_MPS if now_s >= leave_s else 0.0)
                bench.tick()
                here = runner.get_location()
                if entered is None and math.hypot(here.x - line_x, here.y - line_y) < 1.5:
                    entered = f"at {now_s:.1f} s on {lights.state(RUNNER_LANE).value} at {speed_of(runner):.1f} m/s"
                if reached_s is None and math.hypot(here.x - meet_x, here.y - meet_y) < 1.0:
                    reached_s = now_s
                if other is not None:
                    least_m = min(least_m, apart(runner, other))
                if tick > 5:
                    slowest_mps = min(slowest_mps, speed_of(runner))
            if case == "lights ignored":
                alone_s = reached_s
            against = f", centers {least_m:.2f} m apart" if other is not None else ""
            print(f"   {case}: entered the junction {entered or 'never'}, slowest {slowest_mps:.2f} m/s{against}, "
                  f"{len(hits)} collisions")
            bench.clear()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=CONFIG.carla.host)
    parser.add_argument("--port", type=int, default=CONFIG.carla.port)
    parser.add_argument("--question", type=int, nargs="+", choices=range(1, 6), default=list(range(1, 6)))
    args = parser.parse_args()

    import carla

    client = carla.Client(args.host, args.port)
    client.set_timeout(CONFIG.carla.drive_timeout_s)
    graph = WorldRoadGraph.from_template("town10")
    if client.get_world().get_map().name.split("/")[-1] != graph.map_name:
        client.load_world(graph.map_name)

    if {1, 2} & set(args.question):
        built, runs = drive_repeats(args.host, args.port)
        if 1 in args.question:
            question_1(built, runs)
        if 2 in args.question:
            question_2(carla, client, built, runs[0])
    if 3 in args.question:
        question_3(carla, client, WorldRoadGraph.from_template("town10"))
    if 4 in args.question:
        question_4(carla, client, WorldRoadGraph.from_template("town10"))
    if 5 in args.question:
        question_5(carla, client, WorldRoadGraph.from_template("town10"))


if __name__ == "__main__":
    main()
