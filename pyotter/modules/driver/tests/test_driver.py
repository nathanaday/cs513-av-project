import math
import tempfile
import unittest
from pathlib import Path

from pyotter import Driver, Planner, World
from pyotter.core import DrivingSafetyReq, RoadGraphError, WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver import (
    NO_GAP_M, CloseCallLevel, ConflictKind, DriverModel, DrivingSafetyEvaluation, DrivingScenario,
    DrivingScenarioTelemetry, Outcome, RoadUserTrack, Signal, TelemetryEventKind,
)
from pyotter.modules.driver.close_calls import braking_limit
from pyotter.modules.driver.controller import (
    RouteFollower, SpeedControl, allowed_speed, anticipated, box_gap, lookahead_m, nearest_conflict, road_grip,
    sight_speed, steer_toward, walker_gap, walker_too_close,
)


def world():
    hazards, graph = WorldHazardLibrary(), WorldRoadGraph.from_template("town10")
    for segment in graph.segments_in_junction(189):
        segment.assign_hazard_probability([(hazards.pedestrian, 0.03)])
    graph.set_condition(hazards.wet_road, probability=1.0, severity=0.8)
    graph.set_time_of_day(17.5)
    return hazards, graph


def telemetry(samples=200, **changes):
    """A steady, uneventful drive at 8 m/s, with chosen signals replaced."""
    record = DrivingScenarioTelemetry("steady", "g", "Town10HD_Opt", 1, "naive", 0.0, DriverModel(), 0.05, outcome="arrived")
    for tick in range(samples):
        sample = {signal.value: 0.0 for signal in Signal}
        sample.update(time_s=tick * 0.05, speed_mps=8.0, speed_limit_mps=8.33, target_speed_mps=8.0,
                      allowed_speed_mps=8.0, progress_m=tick * 0.4, gap_m=NO_GAP_M, gap_ahead_m=NO_GAP_M, detection_range_m=60.0,
                      x=tick * 0.4, conflict_room_m=NO_GAP_M)
        sample.update({name: values[tick] for name, values in changes.items()})
        record.add_sample(**sample)
    return record


class Scenario(unittest.TestCase):
    def setUp(self):
        self.hazards, self.graph = world()
        self.a, self.b = self.graph.spawn_points[18], self.graph.spawn_points[127]
        self.route = Planner.route(self.a, self.b, self.graph, risk_scale=2)
        self.spawns = World.roll_hazards(self.graph, self.hazards, seed=5, duration_s=120)

    def test_scenario_rejects_parts_that_do_not_belong_together(self):
        other = WorldRoadGraph.from_template("town10")
        other.set_time_of_day(8.0)
        with self.assertRaises(RoadGraphError):
            Driver.scenario(other, self.spawns, self.route)
        short = World.roll_hazards(self.graph, self.hazards, seed=5, duration_s=20)
        with self.assertRaises(RoadGraphError):
            Driver.scenario(self.graph, short, self.route)

    def test_driver_model_turns_conditions_into_range_and_braking(self):
        driver = DriverModel()
        self.assertEqual(driver.detection_range(0.0), 60.0)
        self.assertEqual(driver.detection_range(0.5), 30.0)
        self.assertEqual(driver.detection_range(1.0), 5.0)
        self.assertEqual(driver.planned_deceleration(0.0), 3.0)
        self.assertEqual(driver.planned_deceleration(1.0), 1.5)
        with self.assertRaises(ValueError):
            DrivingSafetyReq(min_gap_m=-1.0)

    def test_driver_model_plans_within_comfort_on_a_car_that_can_brake_harder(self):
        driver = DriverModel()
        self.assertEqual((driver.comfortable_deceleration_mps2, driver.safety.comfort_deceleration_mps2,
                          driver.max_braking_mps2), (3.0, 3.4, CONFIG.driver.model.max_braking_mps2))
        with self.assertRaises(ValueError):
            DriverModel(comfortable_deceleration_mps2=3.5)
        with self.assertRaises(ValueError):
            DriverModel(comfortable_deceleration_mps2=0.0)
        with self.assertRaises(ValueError):
            DriverModel(max_braking_mps2=3.0)
        with self.assertRaises(ValueError):
            DriverModel(safety=DrivingSafetyReq(comfort_deceleration_mps2=2.0))
        DriverModel(safety=DrivingSafetyReq(comfort_deceleration_mps2=5.0), max_braking_mps2=5.0)


class Control(unittest.TestCase):
    def setUp(self):
        _, graph = world()
        route = Planner.route(graph.spawn_points[18], graph.spawn_points[127], graph, risk_scale=2)
        self.route, self.follower = route, RouteFollower(graph, route)

    def test_follower_measures_the_route_and_reads_the_plan_along_it(self):
        self.assertAlmostEqual(self.follower.length_m, self.route.distance_m, delta=0.5)
        first, last = self.route.steps[0], self.route.steps[-1]
        self.assertEqual(self.follower.plan_at(0.0), (first.target_speed_kmh / 3.6, 50 / 3.6, first.segment_id))
        self.assertEqual(self.follower.plan_at(self.follower.length_m)[2], last.segment_id)

    def test_until_it_slows_ahead_the_follower_drives_the_planned_speed(self):
        self.assertEqual(self.follower.speed_at(10.0), self.follower.plan_at(10.0)[0])

    def test_slowing_ahead_holds_each_bend_to_its_speed_and_brakes_before_it(self):
        self.follower.slow_ahead(slowing_mps2=1.8, lateral_mps2=3.0)
        speeds = [self.follower.speed_at(float(along)) for along in range(int(self.follower.length_m))]
        for along, speed in enumerate(speeds):
            self.assertLessEqual(speed, self.follower.plan_at(float(along))[0] + 1e-9)
        self.assertLess(min(speeds), 40.0 / 3.6)            # the route has a bend
        self.assertAlmostEqual(max(speeds), 50.0 / 3.6)     # and has a straight
        for before, after in zip(speeds, speeds[1:]):
            self.assertLessEqual(before ** 2 - after ** 2, 2.0 * 1.8 * 1.0 + 1e-6)

    def test_locate_follows_the_car_and_never_goes_back(self):
        x, y = self.follower.point_at(50.0)
        self.assertAlmostEqual(self.follower.locate(x, y, 45.0), 50.0, delta=0.01)
        self.assertEqual(self.follower.locate(x, y, 58.0), 58.0)

    def test_gap_ahead_sees_only_what_is_in_the_path_and_in_reach(self):
        x, y = self.follower.point_at(40.0)
        self.assertAlmostEqual(self.follower.gap_ahead(10.0, [(x, y, 0.4)], 60.0), 29.6, delta=0.05)
        self.assertIsNone(self.follower.gap_ahead(10.0, [(x, y, 0.4)], 20.0))
        self.assertIsNone(self.follower.gap_ahead(50.0, [(x, y, 0.4)], 60.0))
        self.assertIsNone(self.follower.gap_ahead(10.0, [(x + 30.0, y + 30.0, 0.4)], 60.0))

    def _left_of_route(self, along_m):
        """The unit vector pointing to the left of the route at a distance along it."""
        x0, y0 = self.follower.point_at(along_m)
        x1, y1 = self.follower.point_at(along_m + 1.0)
        length = math.hypot(x1 - x0, y1 - y0)
        return -(y1 - y0) / length, (x1 - x0) / length

    def test_anticipation_sees_a_walker_heading_into_the_path(self):
        x, y = self.follower.point_at(40.0)
        nx, ny = self._left_of_route(40.0)
        start = (x + 6.0 * nx, y + 6.0 * ny)                # 6 m beside the route, outside the path
        walker = (*start, 0.4, -1.4 * nx, -1.4 * ny)        # walking toward it at 1.4 m/s
        self.assertIsNone(self.follower.gap_ahead(10.0, [(*start, 0.4)], 60.0))
        coming = anticipated([walker], 3.0, 0.25)
        self.assertAlmostEqual(self.follower.gap_ahead(10.0, coming, 60.0), 29.6, delta=0.5)

    def test_a_walker_starts_outside_the_path_and_crosses_all_of_it(self):
        walker, path_half_width = CONFIG.driver.runner.walker, CONFIG.driver.controller.path_half_width_m
        self.assertGreater(walker.start_off_m, path_half_width + walker.radius_m)
        self.assertGreater(walker.walk_m - walker.start_off_m, path_half_width + walker.radius_m)

    def test_the_car_stops_for_a_walker_at_or_coming_to_arms_length_from_any_side(self):
        # The car at the origin faces +x, 4.8 m long and 2 m wide; clearance 1 m, looking 1 s ahead.
        def close(x, y, vx, vy):
            return walker_too_close((0.0, 0.0, 0.0), 2.4, 1.0, [(x, y, 0.4, vx, vy)], 1.0, 1.0)

        self.assertFalse(close(0.0, 2.9, 0.0, 0.0))     # standing 1.5 m beside the car
        self.assertTrue(close(0.0, 2.0, 0.0, 0.0))      # 0.6 m beside it, not in front
        self.assertTrue(close(0.0, 3.5, 0.0, -1.4))     # 2.1 m away, walking toward it
        self.assertFalse(close(0.0, 3.5, 0.0, 1.4))     # 2.1 m away, walking off
        self.assertFalse(walker_too_close((0.0, 0.0, 0.0), 2.4, 1.0, [], 1.0, 1.0))

    def test_no_anticipation_is_only_where_they_are_now(self):
        self.assertEqual(anticipated([(1.0, 2.0, 0.4, 1.4, 0.0)], 0.0, 0.25), [(1.0, 2.0, 0.4)])
        self.assertEqual(len(anticipated([(1.0, 2.0, 0.4, 1.4, 0.0)], 3.0, 0.25)), 13)

    def test_steering_turns_toward_the_target(self):
        self.assertEqual(steer_toward(0, 0, 0, (10.0, 0.0), 2.9, 70.0), 0.0)
        self.assertGreater(steer_toward(0, 0, 0, (10.0, 3.0), 2.9, 70.0), 0.0)
        self.assertLess(steer_toward(0, 0, 0, (10.0, -3.0), 2.9, 70.0), 0.0)
        self.assertEqual(steer_toward(0, 0, 0, (0.0, 3.0), 2.9, 30.0), 1.0)
        self.assertEqual((lookahead_m(0.0), lookahead_m(30.0)), (3.0, 8.0))

    def test_allowed_speed_lets_the_car_stop_in_the_room_it_has(self):
        self.assertEqual(allowed_speed(8.0, None, 3.0), 8.0)
        self.assertAlmostEqual(allowed_speed(8.0, 6.0, 3.0), 6.0)
        self.assertEqual(allowed_speed(8.0, -1.0, 3.0), 0.0)
        self.assertEqual(allowed_speed(8.0, 100.0, 3.0), 8.0)

    def test_the_car_drives_no_faster_than_it_can_stop_within_its_sight(self):
        # 8 m of sight, a 2.4 m half-length and a 2 m gap leave 3.6 m to stop in at 3 m/s2.
        self.assertAlmostEqual(sight_speed(8.0, 2.4, 2.0, 3.0), (2 * 3.0 * 3.6) ** 0.5)
        self.assertGreater(sight_speed(60.0, 2.4, 2.0, 3.0), 50 / 3.6)   # clear sight: no cap in town
        self.assertGreater(sight_speed(3.0, 2.4, 2.0, 3.0), 0.0)         # sees almost nothing: still creeps
        self.assertTrue(DriverModel().drive_within_sight)

    def test_speed_control_stays_inside_the_safety_limits(self):
        throttle, brake = SpeedControl(DriverModel(max_braking_mps2=8.0)).command(0.0, 8.0, 0.05)
        self.assertAlmostEqual(throttle, 2.0 / 9.0)   # speeds up under the acceleration limit, not at full throttle
        gentle = DriverModel(safety=DrivingSafetyReq(max_acceleration_mps2=1.5), max_braking_mps2=8.0)
        self.assertAlmostEqual(SpeedControl(gentle).command(0.0, 8.0, 0.05)[0], 1.5 / 9.0)
        self.assertEqual(brake, 0.0)
        throttle, brake = SpeedControl(DriverModel(max_braking_mps2=8.0)).command(8.0, 0.0, 0.05)
        self.assertEqual(throttle, 0.0)
        self.assertAlmostEqual(brake, (3.4 - 0.037 * 8.0 * 9.0) / 8.0)   # holding a speed: comfortable braking
        holding, _ = SpeedControl(DriverModel(max_braking_mps2=8.0)).command(8.0, 8.0, 0.05)
        self.assertAlmostEqual(holding, 0.037 * 8.0)

    def test_an_obstacle_too_close_for_gentle_braking_gets_harder_braking(self):
        _, gentle = SpeedControl(DriverModel(max_braking_mps2=8.0)).command(6.0, 5.0, 0.05)
        _, firm = SpeedControl(DriverModel(max_braking_mps2=8.0)).command(6.0, 5.0, 0.05, stop_within_m=4.0)
        _, limit = SpeedControl(DriverModel(max_braking_mps2=8.0)).command(6.0, 5.0, 0.05, stop_within_m=0.5)
        self.assertEqual(gentle, 0.0)
        self.assertAlmostEqual(firm, (6.0 ** 2 / 8.0 - 0.037 * 6.0 * 9.0) / 8.0)
        self.assertEqual(limit, 1.0)
        _, dry = SpeedControl(DriverModel(max_braking_mps2=8.0)).command(6.0, 5.0, 0.05, stop_within_m=6.0)
        _, slippery = SpeedControl(DriverModel(max_braking_mps2=8.0), grip=0.5).command(6.0, 5.0, 0.05, stop_within_m=6.0)
        self.assertAlmostEqual(slippery, 2 * dry)
        _, beyond_grip = SpeedControl(DriverModel(max_braking_mps2=8.0), grip=0.5).command(6.0, 5.0, 0.05, stop_within_m=4.0)
        self.assertEqual(beyond_grip, 1.0)   # 4.5 m/s2 asked, 4 m/s2 is all the wet tires give
        self.assertEqual(SpeedControl(DriverModel(max_braking_mps2=8.0)).command(0.1, 0.0, 0.05), (0.0, 0.6))

    def test_a_stop_may_brake_past_comfort_up_to_the_car_limit(self):
        strong = DriverModel(max_braking_mps2=10.0)
        self.assertEqual(SpeedControl(strong).braking_limit_mps2(), 10.0)
        self.assertEqual(SpeedControl(strong, grip=0.5).braking_limit_mps2(), 5.0)
        self.assertAlmostEqual(SpeedControl(strong, grip=0.0).braking_limit_mps2(), 10.0 * 0.1)
        # 8 m/s with 4 m of room asks for 8 m/s2: past comfort, within this car's limit.
        _, hard = SpeedControl(strong).command(8.0, 0.0, 0.05, stop_within_m=4.0)
        self.assertAlmostEqual(hard, (8.0 - 0.037 * 8.0 * 9.0) / 10.0)
        _, emergency = SpeedControl(strong).command(8.0, 0.0, 0.05, stop_within_m=0.0)
        self.assertEqual(emergency, 1.0)

    def test_the_brake_presses_harder_until_the_car_slows_as_asked(self):
        # A brake as weak as CARLA's at part pedal: little more than coasting until 0.7, then steep.
        def deceleration(brake):
            return 2.3 + 1.5 * brake if brake < 0.7 else 3.35 + 30.0 * (brake - 0.7)
        control, speed, measured, achieved = SpeedControl(DriverModel()), 8.0, None, []
        for _ in range(30):
            room = max(speed, 0.0) ** 2 / (2.0 * 6.0)   # room that asks for 6 m/s2
            _, brake = control.command(speed, 0.0, 0.05, stop_within_m=room, measured_mps2=measured)
            measured = -deceleration(brake)
            speed += measured * 0.05
            achieved.append(-measured)
        self.assertLess(achieved[0], 4.0)                    # the pedal model alone: too weak
        self.assertTrue(all(5.5 < a < 7.0 for a in achieved[5:19]))   # within 0.25 s: near the 6 m/s2 asked
        control.command(speed, 8.0, 0.05, measured_mps2=measured)
        self.assertEqual(control.brake_trim, 0.0)            # dropped once the car speeds up again

    def test_box_gap_is_measured_from_the_body(self):
        self.assertAlmostEqual(box_gap(0, 0, 0, 2.4, 1.0, 10.0, 0.0, 0.4), 7.2)
        self.assertAlmostEqual(box_gap(0, 0, 0, 2.4, 1.0, 0.0, 3.0, 0.4), 1.6)
        self.assertAlmostEqual(box_gap(0, 0, 90, 2.4, 1.0, 0.0, 10.0, 0.4), 7.2)
        self.assertLess(box_gap(0, 0, 0, 2.4, 1.0, 1.0, 0.5, 0.4), 0.0)


class Evaluation(unittest.TestCase):
    def test_an_uneventful_drive_keeps_every_requirement(self):
        result = Driver.evaluate(telemetry())
        self.assertTrue(result.satisfied)
        self.assertEqual([r.name for r in result.requirements], ["no_collision", "min_gap", "min_gap_ahead", "braking_comfort", "acceleration", "speed_limit", "no_red_entry"])
        self.assertAlmostEqual(result.get("braking_comfort").robustness, 3.4)
        self.assertAlmostEqual(result.get("speed_limit").robustness, 8.33 + 3 / 3.6 - 8.0)
        self.assertEqual(result.get("min_gap").formula, "always (gap_m >= 2)")

    def test_a_near_miss_is_kept_but_reported_as_the_closest(self):
        gaps = [NO_GAP_M] * 200
        gaps[100:110] = [6.0, 4.0, 3.0, 2.6, 2.4, 2.6, 3.0, 4.0, 6.0, 9.0]
        result = Driver.evaluate(telemetry(gap_m=gaps))
        gap = result.get("min_gap")
        self.assertTrue(result.satisfied)
        self.assertAlmostEqual(gap.robustness, 0.4)
        self.assertAlmostEqual(gap.margin_ratio, 0.2)
        self.assertAlmostEqual(gap.worst_time_s, 104 * 0.05)
        self.assertEqual(result.closest.name, "min_gap")

    def test_breaches_are_named_with_how_far_and_when(self):
        gaps, braking, hits = [NO_GAP_M] * 200, [0.0] * 200, [0.0] * 200
        gaps[50], hits[150] = 0.5, 1.0
        braking[115:130] = [-5.0] * 15   # 0.75 s of braking past the comfort threshold
        record = telemetry(gap_m=gaps, acceleration_mps2=braking, collision=hits)
        record.add_event(7.5, "collision", other="walker.pedestrian.0001")
        result = Driver.evaluate(record)
        self.assertFalse(result.satisfied)
        self.assertEqual([r.name for r in result.breached], ["no_collision", "min_gap", "braking_comfort"])
        self.assertAlmostEqual(result.get("min_gap").robustness, -1.5)
        self.assertAlmostEqual(result.get("braking_comfort").robustness, -1.6)
        comfort = result.get("braking_comfort")
        self.assertEqual((comfort.worst_time_s, comfort.worst_value), (5.75, -5.0))
        self.assertEqual(result.collisions, 1)
        self.assertEqual(result.closest.name, "no_collision")
        self.assertIn("BREACHED", result.summary())

    def test_a_walker_walking_into_a_stopped_car_is_not_a_collision(self):
        speeds, hits = [8.0] * 200, [0.0] * 200
        speeds[140:] = [0.0] * 60   # the car has stopped
        hits[150] = 1.0             # and a walker walks into it
        record = telemetry(speed_mps=speeds, collision=hits)
        record.add_event(7.5, "collision", other="walker.pedestrian.0001")
        result = Driver.evaluate(record)
        self.assertTrue(result.get("no_collision").satisfied)
        self.assertEqual(result.collisions, 0)

    def test_a_walker_close_to_a_stopped_car_is_not_a_gap_breach(self):
        speeds, gaps = [8.0] * 200, [NO_GAP_M] * 200
        speeds[100:] = [0.0] * 100        # the car has stopped
        gaps[60], gaps[150] = 3.0, 0.5    # 3 m while moving, then 0.5 m while stopped
        result = Driver.evaluate(telemetry(speed_mps=speeds, gap_m=gaps, gap_ahead_m=gaps))
        self.assertTrue(result.get("min_gap").satisfied)
        self.assertAlmostEqual(result.get("min_gap").robustness, 1.0)   # from the 3 m while moving
        self.assertAlmostEqual(result.get("min_gap").worst_time_s, 60 * 0.05)

    def test_no_road_user_reads_as_the_cap_not_the_placeholder(self):
        cap_m = CONFIG.driver.evaluation.gap_cap_m
        result = Driver.evaluate(telemetry())
        self.assertAlmostEqual(result.get("min_gap").robustness, cap_m - 2.0)
        self.assertAlmostEqual(result.get("min_gap_ahead").robustness, cap_m - 5.0)

    def test_one_tick_of_acceleration_past_the_limit_is_not_a_breach(self):
        spike = [0.0] * 200
        spike[20], spike[90] = 11.0, -9.0
        result = Driver.evaluate(telemetry(acceleration_mps2=spike))
        self.assertTrue(result.satisfied)
        self.assertAlmostEqual(result.get("braking_comfort").robustness, 3.4)
        self.assertEqual(result.get("acceleration").formula, "always (eventually[0,0.5] (acceleration_mps2 <= 3))")

    def test_sustained_braking_past_the_comfort_threshold_is_flagged(self):
        firm, brief = [0.0] * 200, [0.0] * 200
        firm[100:120] = [-4.0] * 20      # 1 s, longer than the sustained time
        brief[100:106] = [-4.0] * 6      # 0.3 s, shorter
        result = Driver.evaluate(telemetry(acceleration_mps2=firm))
        self.assertEqual([r.name for r in result.breached], ["braking_comfort"])
        self.assertAlmostEqual(result.get("braking_comfort").robustness, -0.6)
        self.assertTrue(Driver.evaluate(telemetry(acceleration_mps2=brief)).satisfied)
        lenient = Driver.evaluate(telemetry(acceleration_mps2=firm), DrivingSafetyReq(comfort_deceleration_mps2=4.5))
        self.assertTrue(lenient.satisfied)

    def test_gap_ahead_is_checked_along_the_route_against_its_own_limit(self):
        ahead = [NO_GAP_M] * 200
        ahead[60:63] = [9.0, 6.5, 8.0]
        result = Driver.evaluate(telemetry(gap_ahead_m=ahead))
        self.assertTrue(result.satisfied)
        self.assertEqual(result.get("min_gap_ahead").formula, "always (gap_ahead_m >= 5)")
        self.assertAlmostEqual(result.get("min_gap_ahead").robustness, 1.5)
        self.assertAlmostEqual(result.get("min_gap_ahead").worst_time_s, 61 * 0.05)
        strict = Driver.evaluate(telemetry(gap_ahead_m=ahead), DrivingSafetyReq(min_gap_ahead_m=8.0))
        self.assertEqual([r.name for r in strict.breached], ["min_gap_ahead"])

    def test_a_requirement_gives_the_value_it_compares_against_its_threshold(self):
        slow = [0.0] * 200
        slow[100:120] = [-4.0] * 20      # 1 s of braking, longer than the sustained time
        slow[150] = -9.0                 # one tick, which the sustained time ignores
        trace = telemetry(acceleration_mps2=slow).signals
        by_name = {requirement.name: requirement for requirement in Driver.requirements(DrivingSafetyReq())}
        braking = by_name["braking_comfort"]
        self.assertEqual((braking.threshold, braking.stay_above), (-3.4, True))
        self.assertEqual(min(braking.values(trace)), -4.0)
        self.assertAlmostEqual(min(braking.margins(trace)), -0.6)
        speed = by_name["speed_limit"]
        self.assertAlmostEqual(speed.values(trace)[0], 8.0 - 8.33)
        self.assertEqual(by_name["min_gap"].values(trace), trace[Signal.GAP_M])

    def test_other_requirements_can_be_applied_to_the_same_run(self):
        gaps = [4.0] * 200
        self.assertTrue(Driver.evaluate(telemetry(gap_m=gaps)).satisfied)
        strict = Driver.evaluate(telemetry(gap_m=gaps), DrivingSafetyReq(min_gap_m=5.0))
        self.assertEqual([r.name for r in strict.breached], ["min_gap"])

    def test_telemetry_survives_a_save_and_an_empty_one_is_refused(self):
        record = telemetry()
        record.scenario_fingerprint = "ab" * 32
        record.add_event(1.0, "hazard_started", hazard_id="pedestrian")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "telemetry.json.gz"
            record.save(path)
            loaded = DrivingScenarioTelemetry.load(path)
        self.assertEqual(loaded, record)
        self.assertEqual(Driver.evaluate(loaded).scenario_fingerprint, "ab" * 32)
        self.assertAlmostEqual(loaded.duration_s, 199 * 0.05)
        self.assertTrue(math.isclose(loaded.distance_m, 199 * 0.4))
        with self.assertRaises(ValueError):
            Driver.evaluate(telemetry(samples=0))
        self.assertIs(loaded.outcome, Outcome.ARRIVED)
        self.assertEqual(loaded.events_of(TelemetryEventKind.HAZARD_STARTED), loaded.events_of("hazard_started"))

    def test_telemetry_written_before_conflicts_were_recorded_reads_as_not_recorded(self):
        data = telemetry().to_dict()
        del data["signals"]["conflict_kind"], data["signals"]["conflict_room_m"]
        old = DrivingScenarioTelemetry.from_dict(data)
        self.assertFalse(old.records_conflicts)
        self.assertEqual(set(old.signals[Signal.CONFLICT_KIND]), {ConflictKind.NOT_RECORDED})
        result = Driver.evaluate(old)
        self.assertIsNone(result.close_calls)
        self.assertEqual(result.real_close_calls, ())
        self.assertIn("close calls: not recorded in this run", result.summary())
        self.assertTrue(telemetry().records_conflicts)

    def test_telemetry_with_uneven_or_unknown_signals_is_refused(self):
        record = telemetry()
        record.add_sample(time_s=1.0)
        with self.assertRaises(ValueError):
            record.validate()
        with self.assertRaises(KeyError):
            record.add_sample(altitude_m=1.0)
        with self.assertRaises(ValueError):
            DrivingScenarioTelemetry("x", "g", "Town10HD_Opt", 1, "naive", 0.0, DriverModel(), 0.05, outcome="lost")


def conflict(first, last, room_m, kind=ConflictKind.PEDESTRIAN, samples=200):
    """The two conflict signals of a run with one road user to stay clear of, between two samples."""
    kinds, rooms = [0.0] * samples, [NO_GAP_M] * samples
    kinds[first:last] = [float(kind)] * (last - first)
    rooms[first:last] = [room_m] * (last - first)
    return {"conflict_kind": kinds, "conflict_room_m": rooms}


class CloseCalls(unittest.TestCase):
    """The steady drive is at 8 m/s, so stopping in a room of r meters takes 32 / r m/s2."""

    def test_an_uneventful_drive_has_none(self):
        result = Driver.evaluate(telemetry())
        self.assertEqual(result.close_calls, ())
        self.assertIsNone(result.worst_close_call)
        self.assertIn("close calls: 0", result.summary())

    def test_a_road_user_the_car_can_stop_short_of_in_comfort_is_not_one(self):
        # 32 / (12 - 2) = 3.2 m/s2 to keep the 2 m gap, under the comfort threshold of 3.4.
        self.assertEqual(Driver.evaluate(telemetry(**conflict(100, 120, 12.0))).close_calls, ())

    def test_one_is_read_when_it_begins(self):
        signals = conflict(100, 120, 5.0)
        signals["conflict_room_m"][110:120] = [0.5] * 10      # the room shrinks later, which does not change it
        result = Driver.evaluate(telemetry(**signals))
        call, = result.close_calls
        self.assertEqual((call.kind, call.start_s, call.end_s), ("pedestrian", 100 * 0.05, 119 * 0.05))
        self.assertEqual((call.speed_mps, call.room_m), (8.0, 5.0))
        self.assertAlmostEqual(call.needed_deceleration_mps2, 6.4)
        self.assertAlmostEqual(call.braking_demand, 6.4 / 7.0)
        self.assertAlmostEqual(call.time_to_conflict_s, 0.625)
        self.assertIs(call.level, CloseCallLevel.HARD_STOP)
        self.assertTrue(result.satisfied)                     # a close call breaches no requirement

    def test_the_level_is_the_braking_needed_to_avoid_touching(self):
        def level(room_m, **changes):
            call, = Driver.evaluate(telemetry(**conflict(100, 120, room_m), **changes)).close_calls
            return call.level
        self.assertIs(level(10.0), CloseCallLevel.YIELD)               # 3.2 m/s2, yet 4 to keep the gap
        self.assertIs(level(6.0), CloseCallLevel.HARD_STOP)            # 5.3 m/s2
        self.assertIs(level(4.0), CloseCallLevel.BEYOND_BRAKING)       # 8 m/s2, past the car's 7

    def test_a_wet_road_lowers_what_the_car_can_brake(self):
        record = telemetry(**conflict(100, 120, 6.0))
        record.conditions["wet_road"] = 1.0
        call, = Driver.evaluate(record).close_calls
        self.assertAlmostEqual(braking_limit(record), 7.0 * 0.4)
        self.assertIs(call.level, CloseCallLevel.BEYOND_BRAKING)
        self.assertAlmostEqual(call.braking_demand, (32.0 / 6.0) / 2.8)

    def test_braking_demand_is_reported_up_to_its_cap(self):
        call, = Driver.evaluate(telemetry(**conflict(100, 120, 0.0))).close_calls
        self.assertEqual(call.room_m, CONFIG.driver.evaluation.close_calls.least_room_m)
        self.assertEqual(call.braking_demand, CONFIG.driver.evaluation.close_calls.demand_cap)

    def test_stretches_of_one_kind_close_in_time_are_one(self):
        def calls(*stretches):
            kinds, rooms = [0.0] * 200, [NO_GAP_M] * 200
            for first, last, kind in stretches:
                kinds[first:last] = [float(kind)] * (last - first)
                rooms[first:last] = [5.0] * (last - first)
            return Driver.evaluate(telemetry(conflict_kind=kinds, conflict_room_m=rooms)).close_calls
        walker, crossing = ConflictKind.PEDESTRIAN, ConflictKind.CROSSING_VEHICLE
        self.assertEqual(len(calls((50, 60, walker), (70, 80, walker))), 1)       # 0.5 s apart
        self.assertEqual(len(calls((50, 60, walker), (100, 110, walker))), 2)     # 2 s apart
        self.assertEqual([call.kind for call in calls((50, 60, walker), (70, 80, crossing))],
                         ["pedestrian", "crossing_vehicle"])
        self.assertEqual(calls((50, 51, walker)), ())                             # one tick is too short

    def test_a_car_standing_still_has_none(self):
        speeds = [8.0] * 200
        speeds[90:] = [0.0] * 110
        self.assertEqual(Driver.evaluate(telemetry(speed_mps=speeds, **conflict(100, 120, 0.5))).close_calls, ())

    def test_a_close_call_knows_how_near_its_road_user_came(self):
        # The car drives along +x and is at x = 40 m at sample 100.
        record = telemetry(**conflict(100, 120, 5.0))
        record.road_users.append(RoadUserTrack("pedestrian", time_s=[4.0, 9.0], x=[48.0, 48.0], y=[6.0, 0.0],
                                               z=[0.0, 0.0], yaw_deg=[-90.0, -90.0]))
        record.road_users.append(RoadUserTrack("traffic", time_s=[0.0, 9.9], x=[41.0, 41.0], y=[3.0, 3.0],
                                               z=[0.0, 0.0], yaw_deg=[0.0, 0.0]))    # a vehicle is not a pedestrian
        call, = Driver.evaluate(record).close_calls
        self.assertFalse(call.false_alarm)
        self.assertLess(call.nearest_m, 5.0)
        self.assertGreater(call.nearest_m, 1.0)

    def test_a_close_call_whose_road_user_stayed_away_is_a_false_alarm(self):
        record = telemetry(**conflict(100, 104, 1.0, ConflictKind.CROSSING_VEHICLE))
        runner = RoadUserTrack("red_light_runner", {"half_length_m": 2.4, "half_width_m": 1.0},
                               time_s=[0.0, 9.9], x=[40.0, 40.0], y=[45.0, 45.0], z=[0.0, 0.0], yaw_deg=[0.0, 0.0])
        record.road_users.append(runner)
        result = Driver.evaluate(record)
        call, = result.close_calls
        self.assertTrue(call.false_alarm)
        self.assertGreater(call.nearest_m, 30.0)
        self.assertEqual(result.real_close_calls, ())
        self.assertIn("close calls: 0, and 1 false alarm", result.summary())
        untracked, = Driver.evaluate(telemetry(**conflict(100, 104, 1.0))).close_calls
        self.assertIsNone(untracked.nearest_m)
        self.assertTrue(untracked.false_alarm)

    def test_a_conflict_that_is_gone_again_at_once_is_a_false_alarm(self):
        def call(last):
            record = telemetry(**conflict(100, last, 5.0))
            record.road_users.append(RoadUserTrack("pedestrian", time_s=[0.0, 9.9], x=[45.0, 45.0], y=[2.0, 2.0],
                                                   z=[0.0, 0.0], yaw_deg=[0.0, 0.0]))
            return Driver.evaluate(record).close_calls[0]
        self.assertAlmostEqual(call(102).conflict_s, 0.1)
        self.assertTrue(call(102).false_alarm)
        self.assertAlmostEqual(call(120).conflict_s, 1.0)
        self.assertFalse(call(120).false_alarm)
        signals = conflict(100, 120, 5.0)
        signals["conflict_kind"][104] = 0.0               # out of the driver's sight for one tick
        broken, = Driver.evaluate(telemetry(**signals)).close_calls
        self.assertAlmostEqual(broken.conflict_s, 0.95)

    def test_past_the_cars_braking_a_close_call_gives_the_speed_left(self):
        stoppable, = Driver.evaluate(telemetry(**conflict(100, 120, 6.0))).close_calls
        self.assertEqual(stoppable.speed_left_mps, 0.0)
        late, = Driver.evaluate(telemetry(**conflict(100, 120, 2.5))).close_calls
        self.assertIs(late.level, CloseCallLevel.BEYOND_BRAKING)
        self.assertAlmostEqual(late.speed_left_mps, math.sqrt(8.0 ** 2 - 2.0 * 7.0 * 2.5))
        self.assertIn("with 19 km/h left", late.summary())

    def test_a_collision_while_moving_is_marked_on_its_close_call(self):
        record = telemetry(**conflict(100, 120, 5.0))
        record.add_event(5.5, "collision", other="walker.pedestrian.0001")
        call, = Driver.evaluate(record).close_calls
        self.assertTrue(call.collided)
        clean, = Driver.evaluate(telemetry(**conflict(100, 120, 5.0))).close_calls
        self.assertFalse(clean.collided)

    def test_an_evaluation_counts_its_close_calls_and_survives_a_save(self):
        signals = conflict(60, 70, 10.0)
        signals["conflict_kind"][140:150] = [float(ConflictKind.CROSSING_VEHICLE)] * 10
        signals["conflict_room_m"][140:150] = [4.0] * 10
        record = telemetry(**signals)
        for kind in ("pedestrian", "traffic"):
            record.road_users.append(RoadUserTrack(kind, time_s=[0.0, 9.9], x=[30.0, 60.0], y=[2.0, 2.0],
                                                   z=[0.0, 0.0], yaw_deg=[0.0, 0.0]))
        result = Driver.evaluate(record)
        self.assertEqual([call.level for call in result.close_calls], ["yield", "beyond_braking"])
        self.assertEqual(result.worst_close_call.kind, "crossing_vehicle")
        self.assertEqual(len(result.close_calls_of(CloseCallLevel.YIELD)), 1)
        self.assertIn("close calls: 2 (1 yield, 1 beyond braking), 25.1 per km, worst braking demand 114%",
                      result.summary())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "evaluation.json"
            result.save(path)
            self.assertEqual(DrivingSafetyEvaluation.load(path), result)

    def test_the_driver_names_the_road_user_with_the_least_room(self):
        walker, ahead = ConflictKind.PEDESTRIAN, ConflictKind.VEHICLE_AHEAD
        self.assertEqual(nearest_conflict([(walker, None), (ahead, None)]), (ConflictKind.NONE, NO_GAP_M))
        self.assertEqual(nearest_conflict([(walker, 12.0), (ahead, 7.5)]), (ahead, 7.5))
        self.assertEqual(nearest_conflict([(walker, -1.0), (ahead, 7.5)]), (walker, 0.0))

    def test_a_walkers_gap_is_measured_from_the_cars_body(self):
        car = (0.0, 0.0, 0.0)
        self.assertIsNone(walker_gap(car, 2.4, 1.0, []))
        beside, ahead = (0.0, 3.0, 0.4, 0.0, 0.0), (9.0, 0.0, 0.4, 0.0, 0.0)
        self.assertAlmostEqual(walker_gap(car, 2.4, 1.0, [beside, ahead]), 1.6)

    def test_a_wet_road_keeps_less_grip(self):
        self.assertEqual(road_grip(0.0), 1.0)
        self.assertAlmostEqual(road_grip(1.0), 1.0 - CONFIG.driver.runner.wet_friction_loss)

    def test_a_track_gives_where_its_road_user_was_between_samples(self):
        track = RoadUserTrack("traffic", time_s=[1.0, 1.5], x=[0.0, 6.0], y=[2.0, 2.0], z=[0.0, 0.0],
                              yaw_deg=[0.0, 10.0])
        self.assertEqual(track.at(1.25), (3.0, 2.0, 0.0))
        self.assertEqual(track.at(1.5), (6.0, 2.0, 0.0))
        self.assertIsNone(track.at(0.9))
        self.assertIsNone(track.at(1.6))


if __name__ == "__main__":
    unittest.main()
