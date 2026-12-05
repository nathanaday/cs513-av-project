import math
import tempfile
import unittest
from pathlib import Path

from pyotter import Driver
from pyotter.core import WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver import DrivingScenarioTelemetry, RoadUserTrack
from pyotter.modules.driver.road_users import car_triggers, walker_path
from pyotter.modules.world import PedestrianMotion, WalkerBehavior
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
