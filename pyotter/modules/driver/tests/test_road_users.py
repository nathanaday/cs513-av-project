import math
import tempfile
import unittest
from pathlib import Path

from pyotter import Driver
from pyotter.core import WorldRoadGraph
from pyotter.core.models.world_road_graph import SegmentPosition
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver import DrivingScenarioTelemetry, RoadUserTrack
from pyotter.modules.driver.road_users import (
    Footprint, car_triggers, in_sight, parked_footprint, sight_blocked, walker_path,
)
from pyotter.modules.world import ParkedVehicle, PedestrianMotion, WalkerBehavior
from pyotter.modules.driver.tests.test_driver import telemetry

WALKER = CONFIG.driver.runner.walker


def crossing_run(graph, *, ended=True):
    """A 10 s run with one pedestrian on the first road lane, starting at 2 s."""
    segment = next(segment for segment in graph.get_segments() if not segment.in_junction)
    record = telemetry(samples=200)
    detail = {"hazard_id": "pedestrian", "segment_id": segment.id, "offset_m": 5.0}
    record.add_event(2.0, "hazard_started", **detail)
    if ended:
        record.add_event(2.0 + WALKER.walk_m / WALKER.speed_mps, "hazard_ended", **detail)
    return record, segment


class Tracks(unittest.TestCase):
    def setUp(self):
        self.graph = WorldRoadGraph.from_template("town10")

    def test_a_walker_starts_right_of_the_lane_and_walks_across_it(self):
        segment = self.graph.get_segments()[0]
        path = walker_path(segment, 5.0)
        x, y, _ = segment.point_at(5.0)
        heading = math.radians(segment.heading_at(5.0))
        self.assertAlmostEqual(math.hypot(path.x - x, path.y - y), WALKER.start_off_m)
        # To the right of the heading in CARLA's frame, walking back across the lane.
        self.assertGreater(-math.sin(heading) * (path.x - x) + math.cos(heading) * (path.y - y), 0.0)
        end_x, end_y, _ = path.point_at(path.duration_s + 5.0)
        self.assertAlmostEqual(math.hypot(end_x - path.x, end_y - path.y), WALKER.walk_m)

    def test_a_walker_without_a_motion_crosses_as_a_crossing_motion_does(self):
        segment = self.graph.get_segments()[0]
        self.assertEqual(walker_path(segment, 5.0), walker_path(segment, 5.0, PedestrianMotion()))

    def test_a_standing_walker_stays_where_it_starts(self):
        segment = self.graph.get_segments()[0]
        path = walker_path(segment, 5.0, PedestrianMotion(WalkerBehavior.STAND))
        self.assertEqual(path.speed_mps, 0.0)
        self.assertEqual(path.duration_s, math.inf)
        self.assertEqual(path.point_at(100.0), (path.x, path.y, path.z))

    def test_a_walker_beside_the_lane_walks_parallel_to_it_at_its_speed(self):
        segment = self.graph.get_segments()[0]
        heading = math.radians(segment.heading_at(5.0))
        for against, sign in ((False, 1.0), (True, -1.0)):
            motion = PedestrianMotion(WalkerBehavior.WALK_ALONG, speed_mps=2.0, against_traffic=against)
            path = walker_path(segment, 5.0, motion)
            self.assertAlmostEqual(path.direction_x, sign * math.cos(heading))
            self.assertAlmostEqual(path.direction_y, sign * math.sin(heading))
            self.assertAlmostEqual(path.duration_s, WALKER.walk_along_m / 2.0)
            self.assertEqual(path.speed_mps, 2.0)

    def test_the_car_triggers_a_walker_ahead_within_reach_only(self):
        # The car faces +x (yaw 0) from the origin.
        self.assertTrue(car_triggers(20.0, 15.0, 5.0, 0.0, 0.0, 0.0))
        self.assertFalse(car_triggers(20.0, 25.0, 0.0, 0.0, 0.0, 0.0))
        self.assertFalse(car_triggers(20.0, -5.0, 0.0, 0.0, 0.0, 0.0))
        self.assertTrue(car_triggers(20.0, 0.0, 10.0, 0.0, 0.0, 90.0))

    def test_a_walker_may_start_at_its_own_offset_from_the_lane(self):
        segment = self.graph.get_segments()[0]
        path = walker_path(segment, 5.0, PedestrianMotion(start_off_m=4.6))
        x, y, _ = segment.point_at(5.0)
        self.assertAlmostEqual(math.hypot(path.x - x, path.y - y), 4.6)

    def test_a_parked_vehicle_stands_right_of_the_lane_facing_along_it(self):
        segment = self.graph.get_segment("r20.s0.l5")
        footprint = parked_footprint(segment, ParkedVehicle(SegmentPosition(segment.id, 20.0), 3.0))
        x, y, _ = segment.point_at(20.0)
        heading = math.radians(segment.heading_at(20.0))
        self.assertAlmostEqual(footprint.yaw_deg, segment.heading_at(20.0))
        self.assertAlmostEqual(footprint.local(x, y)[1], -3.0)
        self.assertAlmostEqual(-math.sin(heading) * (footprint.x - x) + math.cos(heading) * (footprint.y - y), 3.0)

    def test_a_run_without_recorded_road_users_has_its_pedestrians_rebuilt(self):
        record, segment = crossing_run(self.graph)
        (track,) = Driver.road_users(record, self.graph)
        self.assertTrue(track.rebuilt)
        self.assertEqual(track.kind, "pedestrian")
        self.assertAlmostEqual(track.time_s[0], 2.0)
        self.assertLessEqual(track.time_s[-1], 2.0 + WALKER.walk_m / WALKER.speed_mps)
        start = walker_path(segment, 5.0)
        self.assertAlmostEqual(track.x[0], start.x)
        self.assertAlmostEqual(track.y[0], start.y)

    def test_a_pedestrian_that_never_ended_walks_until_the_run_does(self):
        record, _ = crossing_run(self.graph, ended=False)
        record.add_event(3.0, "hazard_blocked", hazard_id="pedestrian", segment_id="x", offset_m=0.0)
        (track,) = Driver.road_users(record, self.graph)
        self.assertAlmostEqual(track.time_s[-1], record.signals["time_s"][-1])

    def test_recorded_road_users_are_kept_and_survive_a_save(self):
        record, _ = crossing_run(self.graph)
        track = RoadUserTrack(kind="pedestrian", detail={"segment_id": "r1.s0.l1"})
        track.add_sample(2.0, 1.0, 2.0, 0.0, 90.0)
        track.add_sample(2.05, 1.0, 2.07, 0.0, 90.0)
        record.road_users.append(track)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "telemetry.json.gz"
            record.save(path)
            loaded = DrivingScenarioTelemetry.load(path)
        self.assertEqual(loaded, record)
        self.assertEqual(Driver.road_users(loaded, self.graph), [track])

    def test_telemetry_written_before_road_users_were_tracked_still_loads(self):
        data = telemetry(samples=3).to_dict()
        del data["road_users"]
        self.assertEqual(DrivingScenarioTelemetry.from_dict(data).road_users, [])

    def test_a_track_with_uneven_columns_is_refused(self):
        record = telemetry(samples=3)
        track = RoadUserTrack(kind="pedestrian", time_s=[0.0], x=[0.0, 1.0], y=[0.0], z=[0.0], yaw_deg=[0.0])
        record.road_users.append(track)
        with self.assertRaises(ValueError):
            record.validate()


if __name__ == "__main__":
    unittest.main()


class LineOfSight(unittest.TestCase):
    # A 4 m by 2 m box at (10, 0), turned 90 degrees: it spans x 9 to 11 and y -2 to 2.
    BOX = Footprint(10.0, 0.0, 0.0, 90.0, 2.0, 1.0)

    def test_a_line_through_the_box_is_blocked(self):
        self.assertTrue(sight_blocked((0.0, 0.0), (20.0, 0.0), self.BOX))
        self.assertTrue(sight_blocked((0.0, 1.9), (20.0, 1.9), self.BOX))
        self.assertTrue(sight_blocked((10.0, -5.0), (10.0, 5.0), self.BOX))

    def test_a_line_beside_or_short_of_the_box_is_clear(self):
        self.assertFalse(sight_blocked((0.0, 2.1), (20.0, 2.1), self.BOX))
        self.assertFalse(sight_blocked((0.0, 0.0), (8.9, 0.0), self.BOX))
        self.assertFalse(sight_blocked((0.0, 0.0), (20.0, 10.0), self.BOX))

    def test_a_road_user_is_in_sight_within_reach_and_with_nothing_between(self):
        self.assertTrue(in_sight((0.0, 0.0), (5.0, 0.0), 10.0, [self.BOX]))
        self.assertFalse(in_sight((0.0, 0.0), (20.0, 0.0), 30.0, [self.BOX]))
        self.assertFalse(in_sight((0.0, 0.0), (0.0, 20.0), 10.0, []))


class HiddenPedestrian(unittest.TestCase):
    """The parked-car scenario of make_pedestrian_scenarios.py: on lane r20.s0.l5, a car parked 3.15 m right
    of the lane center, and a pedestrian 4.6 m right of it, 1 m past that car's front bumper."""

    WALKER_OFFSET_M = 30.0
    TRIGGER_M = 22.0

    def setUp(self):
        graph = WorldRoadGraph.from_template("town10")
        self.segment = graph.get_segment("r20.s0.l5")
        center_m = self.WALKER_OFFSET_M - 1.0 - ParkedVehicle.half_length_m
        parked = ParkedVehicle(SegmentPosition(self.segment.id, center_m), 3.15)
        self.blockers = [parked_footprint(self.segment, parked)]
        self.walker = walker_path(self.segment, self.WALKER_OFFSET_M, PedestrianMotion(start_off_m=4.6))

    def car_at(self, distance_m):
        """A car on the lane center, `distance_m` along the lane before the pedestrian."""
        x, y, _ = self.segment.point_at(self.WALKER_OFFSET_M - distance_m)
        return x, y

    def test_the_parked_car_leaves_room_beside_the_passing_car(self):
        footprint = self.blockers[0]
        lane_x, lane_y, _ = self.segment.point_at(20.0)
        inner_edge_m = -footprint.local(lane_x, lane_y)[1] - footprint.half_width_m
        ego_half_width_m = 1.08
        self.assertGreater(inner_edge_m - ego_half_width_m, 0.95)

    def test_the_waiting_pedestrian_is_hidden_from_the_lane_until_the_car_reaches_the_parked_cars_front(self):
        start = (self.walker.x, self.walker.y)
        for distance_m in (self.TRIGGER_M, 15.0, 8.0, 3.0):
            self.assertFalse(in_sight(self.car_at(distance_m), start, 60.0, self.blockers), distance_m)
        self.assertTrue(in_sight(self.car_at(1.5), start, 60.0, self.blockers))

    def test_the_pedestrian_comes_into_sight_once_it_steps_past_the_parked_car(self):
        car = self.car_at(12.0)
        hidden_x, hidden_y, _ = self.walker.point_at(1.2 / self.walker.speed_mps)   # 3.4 m right: in the path
        seen_x, seen_y, _ = self.walker.point_at(2.4 / self.walker.speed_mps)       # 2.2 m right
        self.assertFalse(in_sight(car, (hidden_x, hidden_y), 60.0, self.blockers))
        self.assertTrue(in_sight(car, (seen_x, seen_y), 60.0, self.blockers))
