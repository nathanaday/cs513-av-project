import math
import unittest
from types import SimpleNamespace

from pyotter import Driver, Planner, World
from pyotter.core import WorldHazardLibrary, WorldRoadGraph
from pyotter.core.models.world_road_graph import SegmentPosition
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver.controller import RouteFollower, RoutePoint, RouteWindow
from pyotter.modules.driver.models.driving_scenario_telemetry import (
    DrivingScenarioTelemetry, Signal, TelemetryEventKind,
)
from pyotter.modules.driver.tests.test_driver import telemetry
from pyotter.modules.driver.traffic import (
    ItineraryProgress, LightState, RedLightStop, StopLine, Vehicle, crosses, crossing_room, following_room,
    runner_due, seconds_to_line, stop_lines, vehicle_ahead, vehicle_crossing,
)
from pyotter.modules.driver.traffic_actors import TrafficActors, TrafficLights
from pyotter.modules.world import EventSpawn, TrafficCar, WorldHazardProbability

SETTINGS = CONFIG.driver.runner.traffic
PATH_M = 1.08 + SETTINGS.path_margin_m   # the car's half width and the margin
HALF_LENGTH_M, HALF_WIDTH_M = 2.4, 1.08


def straight(length_m=100.0, progress_m=0.0, reach_m=60.0) -> RouteWindow:
    """A route along +x from the origin, cut into 2 m pieces."""
    points = [RoutePoint(float(x), 0.0, 0.0, float(x)) for x in range(0, int(length_m) + 1, 2)]
    return RouteWindow(progress_m, reach_m, list(zip(points, points[1:])))


def left_curve(radius_m=20.0) -> RouteWindow:
    """A route along +x for 20 m, then a quarter circle to the left."""
    points = [RoutePoint(float(x), 0.0, 0.0, float(x)) for x in range(0, 21, 2)]
    for step in range(1, 16):
        angle = math.radians(6.0 * step)
        points.append(RoutePoint(20.0 + radius_m * math.sin(angle), radius_m * (1.0 - math.cos(angle)), 0.0,
                                 20.0 + radius_m * angle))
    return RouteWindow(0.0, 60.0, list(zip(points, points[1:])))


def vehicle(x, y, yaw_deg=0.0, speed_mps=0.0) -> Vehicle:
    yaw = math.radians(yaw_deg)
    return Vehicle(x, y, yaw_deg, speed_mps * math.cos(yaw), speed_mps * math.sin(yaw), HALF_LENGTH_M, HALF_WIDTH_M)


def commute_graph() -> WorldRoadGraph:
    graph = WorldRoadGraph.from_template("town10")
    World.forecast(graph, WorldHazardProbability("trial", time_of_day_h=8.0, signals=True, traffic_per_km=12.0))
    return graph


class Following(unittest.TestCase):
    def test_a_vehicle_is_circles_of_its_half_width_along_its_length(self):
        circles = vehicle(10.0, 5.0, yaw_deg=90.0).circles()
        self.assertEqual(len(circles), 4)
        self.assertTrue(all(radius == HALF_WIDTH_M and abs(x - 10.0) < 1e-9 for x, _, radius in circles))
        self.assertAlmostEqual(circles[0][1] - HALF_WIDTH_M, 5.0 - HALF_LENGTH_M)
        self.assertAlmostEqual(circles[-1][1] + HALF_WIDTH_M, 5.0 + HALF_LENGTH_M)
        self.assertAlmostEqual(vehicle(0.0, 0.0, speed_mps=4.0).circles(after_s=2.0)[0][0], 8.0 - 1.32)

    def test_the_gap_to_a_vehicle_ahead_is_to_its_rear(self):
        ahead = vehicle_ahead(straight(), vehicle(30.0, 0.0, speed_mps=6.0), PATH_M)
        self.assertAlmostEqual(ahead.gap_m, 30.0 - HALF_LENGTH_M)
        self.assertAlmostEqual(ahead.along_mps, 6.0)

    def test_a_vehicle_in_the_next_lane_or_out_of_reach_is_not_in_the_path(self):
        self.assertIsNone(vehicle_ahead(straight(), vehicle(30.0, 3.5), PATH_M))
        self.assertIsNone(vehicle_ahead(straight(), vehicle(30.0, -3.5, yaw_deg=180.0), PATH_M))
        self.assertIsNone(vehicle_ahead(straight(), vehicle(80.0, 0.0), PATH_M))
        self.assertIsNone(vehicle_ahead(straight(progress_m=40.0), vehicle(30.0, 0.0), PATH_M))
        # A walker in the same place is in the wide path it steps in through.
        follower_width_m = CONFIG.driver.controller.path_half_width_m
        self.assertIsNone(straight().place(30.0, 3.0, 0.4, PATH_M))
        self.assertIsNotNone(straight().place(30.0, 3.0, 0.4, follower_width_m))

    def test_a_vehicle_ahead_is_an_obstacle_where_it_would_stop(self):
        braking_mps2 = 7.5
        moving = following_room(straight(), [vehicle(30.0, 0.0, speed_mps=6.0)], PATH_M, braking_mps2)
        standing = following_room(straight(), [vehicle(30.0, 0.0)], PATH_M, braking_mps2)
        self.assertAlmostEqual(standing, 30.0 - HALF_LENGTH_M)
        self.assertAlmostEqual(moving, standing + 6.0 ** 2 / (2.0 * braking_mps2))
        nearest = following_room(straight(), [vehicle(50.0, 0.0), vehicle(30.0, 0.0, speed_mps=6.0)], PATH_M, braking_mps2)
        self.assertEqual(nearest, moving)
        self.assertIsNone(following_room(straight(), [vehicle(30.0, 3.5)], PATH_M, braking_mps2))

    def test_an_oncoming_vehicle_in_the_path_counts_where_it_is(self):
        ahead = vehicle_ahead(straight(), vehicle(30.0, 0.5, yaw_deg=180.0, speed_mps=6.0), PATH_M)
        self.assertEqual(ahead.along_mps, 0.0)
        self.assertAlmostEqual(ahead.stops_m(7.5), ahead.gap_m)


class Crossing(unittest.TestCase):
    def test_a_heading_crosses_when_it_is_neither_along_nor_against_the_route(self):
        self.assertTrue(crosses(90.0, 0.0))
        self.assertTrue(crosses(-60.0, 0.0))
        self.assertTrue(crosses(200.0, 90.0))
        self.assertFalse(crosses(20.0, 0.0))
        self.assertFalse(crosses(170.0, 0.0))
        self.assertFalse(crosses(-179.0, 179.0))

    def test_a_vehicle_about_to_cross_is_an_obstacle_where_it_crosses(self):
        # 16 m to the side of the route, 40 m ahead, driving at it at 8 m/s: it crosses in 2 s.
        runner = vehicle(40.0, -16.0, yaw_deg=90.0, speed_mps=8.0)
        distance_m = vehicle_crossing(straight(), runner, PATH_M, 3.0, 0.25)
        self.assertAlmostEqual(distance_m, 40.0 - HALF_WIDTH_M)
        self.assertEqual(crossing_room(straight(), [vehicle(30.0, 3.5), runner], PATH_M, 3.0, 0.25), distance_m)

    def test_no_prediction_for_a_standing_vehicle_a_short_horizon_or_one_that_misses(self):
        self.assertIsNone(vehicle_crossing(straight(), vehicle(40.0, -16.0, yaw_deg=90.0), PATH_M, 3.0, 0.25))
        self.assertIsNone(vehicle_crossing(straight(), vehicle(40.0, -16.0, 90.0, 8.0), PATH_M, 0.0, 0.25))
        self.assertIsNone(vehicle_crossing(straight(), vehicle(40.0, -16.0, 90.0, 8.0), PATH_M, 1.0, 0.25))
        self.assertIsNone(vehicle_crossing(straight(), vehicle(40.0, -16.0, -90.0, 8.0), PATH_M, 3.0, 0.25))

    def test_vehicles_along_or_against_the_route_are_not_predicted(self):
        self.assertIsNone(vehicle_crossing(straight(), vehicle(20.0, 3.5, 0.0, 8.0), PATH_M, 3.0, 0.25))
        self.assertIsNone(vehicle_crossing(straight(), vehicle(50.0, -3.5, 180.0, 8.0), PATH_M, 3.0, 0.25))

    def test_an_oncoming_car_on_a_curve_does_not_stop_the_car(self):
        # The route bends left from +x to +y and ends at (40, 20). The oncoming lane is 3.5 m
        # inside the bend. A car in it that has not yet reached the bend drives straight at the
        # car's lane, and its straight prediction cuts that lane part way round the bend, where
        # it is driving against the route more than across it.
        window = left_curve()
        oncoming = vehicle(36.5, 30.0, yaw_deg=-90.0, speed_mps=8.0)
        self.assertIsNone(vehicle_ahead(window, oncoming, PATH_M))
        self.assertIsNone(vehicle_crossing(window, oncoming, PATH_M, 3.0, 0.25))
        # The same prediction with no heading test would have found the car's lane.
        hits = [window.place(x, y, r, PATH_M) for step in range(1, 13) for x, y, r in oncoming.circles(step * 0.25)]
        self.assertTrue(any(hit is not None for hit in hits))


class RedLights(unittest.TestCase):
    def setUp(self):
        self.stop = RedLightStop(StopLine(100.0, "r255.s0.l-1"))

    def observe(self, state, progress_m, speed_mps=8.0):
        return self.stop.observe(state, progress_m, speed_mps, HALF_LENGTH_M, 3.0)

    def test_a_route_has_a_stop_line_where_it_enters_each_light_controlled_lane(self):
        graph = commute_graph()
        route = Planner.route(graph.spawn_points[18], graph.spawn_points[127], graph, mode="naive")
        follower = RouteFollower(graph, route)
        lines = stop_lines(graph, route, follower)
        self.assertEqual([line.segment_id for line in lines],
                         [sid for sid in route.segment_ids if graph.has_signal(sid)])
        self.assertGreaterEqual(len(lines), 2)
        for line in lines:
            start = graph.get_segment(line.segment_id).point_at(0.0)
            self.assertAlmostEqual(math.dist(follower.point_at(line.along_m), start[:2]), 0.0, places=3)
        graph.set_signals(False)
        self.assertEqual(stop_lines(graph, route, follower), [])

    def test_a_route_that_starts_inside_a_junction_lane_has_no_line_there(self):
        graph = commute_graph()
        lane = graph.get_segment("r255.s0.l-1")
        end = SegmentPosition(lane.successors[0], 2.0)
        inside = Planner.route(SegmentPosition(lane.id, 5.0), end, graph, mode="naive")
        self.assertEqual(stop_lines(graph, inside, RouteFollower(graph, inside)), [])

    def test_red_is_an_obstacle_short_of_the_line_and_green_is_not(self):
        room_m, entered = self.observe(LightState.RED, 60.0)
        self.assertAlmostEqual(room_m, 40.0 - HALF_LENGTH_M - SETTINGS.stop_line_m)
        self.assertFalse(entered)
        self.assertEqual(self.observe(LightState.GREEN, 60.0), (None, False))

    def test_yellow_stops_a_car_that_can_and_lets_one_that_cannot_pass(self):
        self.assertIsNotNone(self.observe(LightState.YELLOW, 60.0)[0])   # 34.6 m of room, 10.7 m needed
        other = RedLightStop(StopLine(100.0, "r255.s0.l-1"))
        self.assertIsNone(other.observe(LightState.YELLOW, 90.0, 8.0, HALF_LENGTH_M, 3.0)[0])   # 4.6 m of room

    def test_yellow_stops_a_car_that_can_neither_stop_gently_nor_reach_the_line_in_time(self):
        # On a wet road at 50 km/h: 53.6 m needed at 1.8 m/s2, and 41.7 m covered in the yellow's 3 s.
        speed_mps, front_m = 50 / 3.6, 47.0
        stop = RedLightStop(StopLine(100.0, "r255.s0.l-1"))
        room_m, _ = stop.observe(LightState.YELLOW, 100.0 - front_m - HALF_LENGTH_M, speed_mps, HALF_LENGTH_M, 1.8)
        self.assertAlmostEqual(room_m, front_m - SETTINGS.stop_line_m)
        near = RedLightStop(StopLine(100.0, "r255.s0.l-1"))
        self.assertIsNone(near.observe(LightState.YELLOW, 100.0 - 40.0 - HALF_LENGTH_M, speed_mps, HALF_LENGTH_M, 1.8)[0])

    def test_the_car_is_seconds_from_a_line_it_is_about_to_cross(self):
        line = StopLine(100.0, "r255.s0.l-1")
        self.assertAlmostEqual(seconds_to_line(line, LightState.GREEN, 60.0, 10.0, HALF_LENGTH_M), 3.76)
        self.assertAlmostEqual(seconds_to_line(line, LightState.YELLOW, 60.0, 10.0, HALF_LENGTH_M), 3.76)
        self.assertIsNone(seconds_to_line(line, LightState.RED, 60.0, 10.0, HALF_LENGTH_M))
        self.assertIsNone(seconds_to_line(line, LightState.GREEN, 99.0, 10.0, HALF_LENGTH_M))   # front past the line
        self.assertIsNone(seconds_to_line(line, LightState.GREEN, 60.0, 0.1, HALF_LENGTH_M))    # standing

    def test_a_runner_is_due_from_its_start_or_when_the_car_it_waits_for_is_close(self):
        self.assertFalse(runner_due(5.0, None, None, 4.9, None))
        self.assertTrue(runner_due(5.0, None, None, 5.0, None))
        self.assertFalse(runner_due(5.0, 3.0, 20.0, 6.0, None))
        self.assertFalse(runner_due(5.0, 3.0, 20.0, 6.0, 3.1))
        self.assertTrue(runner_due(5.0, 3.0, 20.0, 6.0, 3.0))
        self.assertFalse(runner_due(5.0, 3.0, 20.0, 4.0, 1.0))    # before its start
        self.assertTrue(runner_due(5.0, 3.0, 20.0, 25.0, None))   # gave up waiting

    def test_the_choice_on_yellow_holds_until_the_light_changes(self):
        self.assertIsNone(self.observe(LightState.YELLOW, 90.0, speed_mps=8.0)[0])
        self.assertIsNone(self.observe(LightState.YELLOW, 90.5, speed_mps=1.0)[0])
        self.assertIsNotNone(self.observe(LightState.RED, 91.0, speed_mps=1.0)[0])
        self.assertIsNone(self.observe(LightState.GREEN, 91.0)[0])
        self.assertIsNotNone(self.observe(LightState.YELLOW, 91.0, speed_mps=1.0)[0])

    def test_entering_is_the_front_crossing_the_line_on_red(self):
        self.assertFalse(self.observe(LightState.RED, 97.0)[1])
        room_m, entered = self.observe(LightState.RED, 97.7)   # the front is now 0.1 m past the line
        self.assertTrue(entered)
        self.assertIsNone(room_m)
        self.assertFalse(self.observe(LightState.RED, 98.0)[1])
        other = RedLightStop(StopLine(100.0, "r255.s0.l-1"))
        other.observe(LightState.YELLOW, 97.0, 8.0, HALF_LENGTH_M, 3.0)
        self.assertFalse(other.observe(LightState.YELLOW, 97.7, 8.0, HALF_LENGTH_M, 3.0)[1])

    def test_a_red_entry_breaches_its_requirement(self):
        clean = Driver.evaluate(telemetry())
        self.assertGreater(clean.get("no_red_entry").robustness, 0.0)
        entries = [0.0] * 200
        entries[120] = 1.0
        result = Driver.evaluate(telemetry(red_entry=entries))
        self.assertEqual([r.name for r in result.breached], ["no_red_entry"])
        self.assertEqual(result.get("no_red_entry").worst_time_s, 6.0)

    def test_a_run_recorded_before_red_lights_reads_as_entering_on_none(self):
        data = telemetry().to_dict()
        del data["signals"]["red_entry"]
        loaded = DrivingScenarioTelemetry.from_dict(data)
        self.assertEqual(loaded.signals[Signal.RED_ENTRY], [0.0] * 200)
        self.assertTrue(Driver.evaluate(loaded).satisfied)


class Itinerary(unittest.TestCase):
    def setUp(self):
        self.graph = WorldRoadGraph.from_template("town10")
        self.itinerary = ("r18.s0.l-1", "r19.s0.l-1", "r255.s0.l-1")
        self.itinerary += (self.graph.get_segment("r255.s0.l-1").successors[0],)
        self.progress = ItineraryProgress(self.graph, self.itinerary)

    def test_progress_moves_on_at_each_lane_end(self):
        first = self.graph.get_segment(self.itinerary[0])
        self.assertFalse(self.progress.advance(*first.point_at(first.length_m / 2.0)[:2]))
        self.assertTrue(self.progress.advance(*first.point_at(first.length_m)[:2]))
        self.assertEqual(self.progress.segment.id, self.itinerary[1])
        self.assertTrue(self.progress.passed(self.itinerary[0]))
        self.assertFalse(self.progress.passed(self.itinerary[1]))

    def test_progress_stops_at_the_last_segment(self):
        for sid in self.itinerary[:-1]:
            segment = self.graph.get_segment(sid)
            self.assertTrue(self.progress.advance(*segment.point_at(segment.length_m)[:2]))
        last = self.graph.get_segment(self.itinerary[-1])
        self.assertFalse(self.progress.advance(*last.point_at(last.length_m)[:2]))
        self.assertEqual(self.progress.path_ahead(), [])

    def test_the_path_ahead_has_a_point_near_the_end_of_each_junction_lane(self):
        lane = self.graph.get_segment("r255.s0.l-1")
        points = self.progress.path_ahead()
        self.assertEqual(points, [lane.point_at(lane.length_m - SETTINGS.path_point_before_end_m)])
        long_one = World.roll_hazards(commute_graph(), WorldHazardLibrary(), 3, duration_s=120.0).traffic[0]
        self.assertEqual(len(ItineraryProgress(self.graph, long_one.itinerary).path_ahead()), SETTINGS.path_points_ahead)


class _FakeCarla:
    """Just enough of the carla module for the traffic."""

    TrafficLightState = SimpleNamespace(Red="Red", Yellow="Yellow", Green="Green", Off="Off")

    class Location:
        def __init__(self, x=0.0, y=0.0, z=0.0):
            self.x, self.y, self.z = x, y, z

    class Vector3D(Location):
        pass

    class Rotation:
        def __init__(self, yaw=0.0):
            self.yaw = yaw

    class Transform:
        def __init__(self, location, rotation):
            self.location, self.rotation = location, rotation

    class VehicleControl:
        def __init__(self, **values):
            self.values = values


class _FakeVehicle:
    def __init__(self, transform):
        self.id = id(self)
        self.transform = transform
        self.bounding_box = SimpleNamespace(extent=SimpleNamespace(x=HALF_LENGTH_M, y=HALF_WIDTH_M, z=0.75))
        self.autopilot = None
        self.is_alive = True
        self.velocity = _FakeCarla.Vector3D()

    def get_transform(self):
        return self.transform

    def get_location(self):
        return self.transform.location

    def get_velocity(self):
        return self.velocity

    def set_target_velocity(self, velocity):
        self.velocity = velocity

    def apply_control(self, control):
        pass

    def set_autopilot(self, on, port):
        self.autopilot = on
        self.autopilot_port = port


class _FakeLight:
    def __init__(self, number, lanes, graph):
        self.id = number
        self.state = "Red"
        self.resets = 0
        self.lanes = [graph.get_segment(sid) for sid in lanes]

    def get_affected_lane_waypoints(self):
        return [SimpleNamespace(road_id=lane.road_id, section_id=lane.section_id, lane_id=lane.lane_id)
                for lane in self.lanes]

    def get_group_traffic_lights(self):
        return [self]

    def reset_group(self):
        self.resets += 1


class _FakeManager:
    def __init__(self):
        self.paths, self.ignored, self.speeds, self.seed = {}, {}, {}, None

    def set_synchronous_mode(self, on):
        self.synchronous = on

    def set_random_device_seed(self, seed):
        self.seed = seed

    def set_hybrid_physics_mode(self, on):
        pass

    def auto_lane_change(self, actor, on):
        pass

    def ignore_lights_percentage(self, actor, percent):
        self.ignored[actor.id] = percent

    def set_desired_speed(self, actor, speed_kmh):
        self.speeds[actor.id] = speed_kmh

    def set_path(self, actor, points):
        self.paths.setdefault(actor.id, []).append(points)


class _FakeWorld:
    def __init__(self, graph, occupied=()):
        self.lights = [_FakeLight(number, [sid], graph) for number, sid in enumerate(graph.signal_lanes)]
        self.occupied = occupied
        self.manager = _FakeManager()

    def get_actors(self):
        return SimpleNamespace(filter=lambda pattern: self.lights)

    def get_blueprint_library(self):
        return SimpleNamespace(find=lambda name: name)

    def try_spawn_actor(self, blueprint, transform):
        if any(math.hypot(transform.location.x - x, transform.location.y - y) < 1.0 for x, y in self.occupied):
            return None
        return _FakeVehicle(transform)

    def get_trafficmanager(self, port):
        self.manager_port = port
        return self.manager


class Actors(unittest.TestCase):
    def setUp(self):
        self.graph = commute_graph()
        self.spawns = World.roll_hazards(self.graph, WorldHazardLibrary(), 5, duration_s=60.0)
        self.world = _FakeWorld(self.graph)
        self.record = telemetry(samples=1)
        self.far = (1000.0, 1000.0, 0.0)

    def actors(self, spawns=None, world=None, **options):
        world = world or self.world
        lights = TrafficLights(_FakeCarla, world, self.graph)
        return TrafficActors(_FakeCarla, world, world, self.graph, spawns or self.spawns, self.record, lights,
                             lambda line: None, **options)

    def runner_event(self, start_s=2.0, trigger_s=None, give_up_s=None):
        lane = "r255.s0.l-1"
        car = TrafficCar(SegmentPosition("r18.s0.l-1", 2.0), "vehicle.audi.tt", 0.95,
                         ("r18.s0.l-1", "r19.s0.l-1", lane, self.graph.get_segment(lane).successors[0]))
        return EventSpawn("red_light_runner", SegmentPosition(lane, 0.0), start_s, None, car, trigger_s, give_up_s)

    def with_runner(self, **changes):
        from dataclasses import replace
        return replace(self.spawns, traffic=(), events=(self.runner_event(**changes),))

    def test_lights_are_mapped_by_the_lanes_they_control_and_reset_once_each(self):
        lights = TrafficLights(_FakeCarla, self.world, self.graph)
        lights.reset()
        self.assertTrue(all(light.resets == 1 for light in self.world.lights))
        lane = self.graph.signal_lanes[0]
        self.assertIs(lights.state(lane), LightState.RED)
        self.world.lights[0].state = "Yellow"
        self.assertIs(lights.state(lane), LightState.YELLOW)
        self.world.lights[0].state = "Off"
        self.assertIs(lights.state(lane), LightState.GREEN)

    def test_a_light_missing_on_the_server_is_an_error(self):
        self.world.lights.pop()
        with self.assertRaises(RuntimeError):
            TrafficLights(_FakeCarla, self.world, self.graph)

    def test_traffic_manager_is_reached_on_the_port_of_the_drive(self):
        traffic = self.actors()
        self.assertEqual(self.world.manager_port, CONFIG.carla.traffic_manager_port)
        traffic = self.actors(port=2375)
        traffic.spawn_all()
        traffic.start()
        traffic.release()
        self.assertEqual(self.world.manager_port, 2375)
        self.assertEqual({car.actor.autopilot_port for car in traffic.cars}, {2375})

    def test_every_car_is_placed_then_handed_over_with_its_path_and_speed(self):
        traffic = self.actors()
        traffic.spawn_all()
        self.assertEqual(len(traffic.cars), len(self.spawns.traffic))
        self.assertEqual(self.world.manager.seed, 5)
        self.assertTrue(all(car.actor.autopilot is None for car in traffic.cars))
        traffic.start()
        manager = self.world.manager
        for car in traffic.cars:
            self.assertTrue(car.actor.autopilot)
            self.assertEqual(manager.ignored[car.actor.id], 0.0)
            self.assertAlmostEqual(manager.speeds[car.actor.id], car.car.speed_factor * 50.0)
            self.assertEqual(len(manager.paths[car.actor.id]), 1)
            self.assertTrue(1 <= len(manager.paths[car.actor.id][0]) <= SETTINGS.path_points_ahead)
        self.assertEqual(len(self.record.road_users), len(traffic.cars))
        self.assertEqual({track.kind for track in self.record.road_users}, {"traffic"})

    def test_a_car_whose_place_is_occupied_is_logged_and_skipped(self):
        first = self.spawns.traffic[0]
        place = self.graph.get_segment(first.position.segment_id).point_at(first.position.offset_m)[:2]
        traffic = self.actors(world=_FakeWorld(self.graph, occupied=(place,)))
        traffic.spawn_all()
        self.assertEqual(len(traffic.cars), len(self.spawns.traffic) - 1)
        blocked = self.record.events_of(TelemetryEventKind.HAZARD_BLOCKED)
        self.assertEqual([event.detail["segment_id"] for event in blocked], [first.position.segment_id])

    def test_cars_are_tracked_less_often_than_the_tick_and_keep_their_paths_fresh(self):
        traffic = self.actors()
        traffic.spawn_all()
        traffic.start()
        ticks = 2 * round(SETTINGS.track_every_s / self.record.delta_s)
        for tick in range(ticks):
            traffic.update(tick * self.record.delta_s, self.far, 60.0, lambda x, y, z: False)
        self.assertEqual({len(track) for track in self.record.road_users}, {2})
        resends = ticks // round(SETTINGS.path_resend_s / self.record.delta_s)
        self.assertEqual({len(paths) for paths in self.world.manager.paths.values()}, {1 + resends})

    def test_a_runner_is_born_at_speed_on_red_with_lights_ignored_until_it_leaves_the_junction(self):
        traffic = self.actors(self.with_runner())
        for light in self.world.lights:
            light.state = "Green"
        traffic.update(2.5, self.far, 60.0, lambda x, y, z: True)
        self.assertEqual(traffic.cars, [])   # due, and waiting for a red light
        for light in self.world.lights:
            light.state = "Red"
        traffic.update(3.0, self.far, 60.0, lambda x, y, z: True)   # in the open, but out of the driver's reach
        runner = traffic.cars[0]
        self.assertIsNone(runner.actor.autopilot)   # handed to Traffic Manager a tick after its birth
        traffic.update(3.05, self.far, 60.0, lambda x, y, z: True)
        self.assertEqual(self.world.manager.ignored[runner.actor.id], 100.0)
        self.assertTrue(runner.actor.autopilot)
        self.assertAlmostEqual(math.hypot(runner.actor.velocity.x, runner.actor.velocity.y), 0.95 * 50.0 / 3.6)
        started = self.record.events_of(TelemetryEventKind.HAZARD_STARTED)
        self.assertEqual([event.detail["hazard_id"] for event in started], ["red_light_runner"])
        self.assertEqual(self.record.road_users[0].kind, "red_light_runner")
        for sid in runner.car.itinerary[:3]:
            segment = self.graph.get_segment(sid)
            x, y, _ = segment.point_at(segment.length_m)
            runner.actor.transform.location = _FakeCarla.Location(x, y, 0.0)
            traffic.update(4.0, self.far, 60.0, lambda x, y, z: True)
        self.assertEqual(self.world.manager.ignored[runner.actor.id], 0.0)
        self.assertEqual(len(self.record.events_of(TelemetryEventKind.HAZARD_ENDED)), 1)

    def test_a_waiting_runner_is_born_when_the_car_is_about_to_enter_its_junction(self):
        traffic = self.actors(self.with_runner(trigger_s=3.0, give_up_s=20.0))
        update = lambda now_s, arrivals: traffic.update(now_s, self.far, 60.0, lambda x, y, z: True, arrivals)
        update(3.0, {})                 # due and on red, but the car is nowhere near
        update(4.0, {189: 5.0})         # the car is 5 s from the junction
        update(5.0, {23: 1.0})          # the car is about to enter another junction
        self.assertEqual(traffic.cars, [])
        update(6.0, {189: 2.9})
        self.assertEqual(len(traffic.cars), 1)
        started = self.record.events_of(TelemetryEventKind.HAZARD_STARTED)
        self.assertEqual(started[0].detail["trigger_s"], 3.0)

    def test_a_waiting_runner_gives_up_and_runs_the_next_red(self):
        traffic = self.actors(self.with_runner(trigger_s=3.0, give_up_s=20.0))
        traffic.update(21.9, self.far, 60.0, lambda x, y, z: True)
        self.assertEqual(traffic.cars, [])
        traffic.update(22.0, self.far, 60.0, lambda x, y, z: True)
        self.assertEqual(len(traffic.cars), 1)

    def test_a_car_the_simulator_destroyed_is_forgotten_and_logged(self):
        traffic = self.actors()
        traffic.spawn_all()
        traffic.start()
        placed = len(traffic.cars)
        gone = traffic.cars[0]
        gone.actor.is_alive = False
        traffic.update(1.0, self.far, 60.0, lambda x, y, z: True)
        self.assertEqual(len(traffic.cars), placed - 1)
        self.assertNotIn(gone.actor.id, traffic.actor_ids())
        [ended] = self.record.events_of(TelemetryEventKind.HAZARD_ENDED)
        self.assertEqual((ended.detail["hazard_id"], ended.detail["reason"]), ("traffic", "removed"))

    def test_a_runner_is_not_born_in_the_drivers_sight_or_on_top_of_a_vehicle(self):
        birth = self.graph.get_segment("r18.s0.l-1").point_at(2.0)
        heading = self.graph.get_segment("r18.s0.l-1").heading_at(2.0)
        behind = math.radians(heading + 180.0)
        watching = (birth[0] + 30.0 * math.cos(behind), birth[1] + 30.0 * math.sin(behind), heading)
        traffic = self.actors(self.with_runner())
        traffic.update(3.0, watching, 60.0, lambda x, y, z: True)
        self.assertEqual(traffic.cars, [])
        traffic = self.actors(self.with_runner())
        traffic.update(3.0, (birth[0] + 3.0, birth[1], heading), 60.0, lambda x, y, z: False)
        self.assertEqual(traffic.cars, [])
        blocked = self.record.events_of(TelemetryEventKind.HAZARD_BLOCKED)
        self.assertEqual([event.detail["reason"] for event in blocked], ["in sight", "occupied"])
        # Hidden from the driver at the same place, it is born.
        traffic = self.actors(self.with_runner())
        traffic.update(3.0, watching, 60.0, lambda x, y, z: False)
        self.assertEqual(len(traffic.cars), 1)

    def test_only_cars_near_the_driver_and_in_place_are_reported(self):
        traffic = self.actors()
        traffic.spawn_all()
        location = traffic.cars[0].actor.get_location()
        near = traffic.near((location.x, location.y, 0.0), 30.0, 1.0)
        self.assertIn(traffic.cars[0], [car for car, _, _ in near])
        self.assertLess(len(near), len(traffic.cars))
        self.assertEqual(traffic.near(self.far, 30.0, 1.0), [])


if __name__ == "__main__":
    unittest.main()
