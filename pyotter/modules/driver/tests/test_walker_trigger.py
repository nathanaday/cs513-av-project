import math
import unittest
from types import SimpleNamespace

from pyotter.core import WorldRoadGraph
from pyotter.core.models.world_road_graph import SegmentPosition
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver.carla_runner import _CarState, _Walkers
from pyotter.modules.driver.models.driving_scenario_telemetry import TelemetryEventKind
from pyotter.modules.driver.tests.test_driver import telemetry
from pyotter.modules.world import EventSpawn, PedestrianMotion


class _FakeCarla:
    """Just enough of the carla module for the walkers."""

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

    class WalkerControl:
        def __init__(self, direction, speed):
            self.direction, self.speed = direction, speed


class _FakeActor:
    def __init__(self, transform):
        self.id = id(self)
        self.transform = transform
        self.bounding_box = SimpleNamespace(extent=SimpleNamespace(z=0.9))
        self.controls = []

    def get_location(self):
        return self.transform.location

    def get_transform(self):
        return self.transform

    def apply_control(self, control):
        self.controls.append(control)

    def destroy(self):
        pass


class _FakeWorld:
    def get_blueprint_library(self):
        return self

    def filter(self, pattern):
        return [SimpleNamespace(id="walker.pedestrian.0001")]

    def try_spawn_actor(self, blueprint, transform):
        return _FakeActor(transform)


class WalkerTrigger(unittest.TestCase):
    def setUp(self):
        self.graph = WorldRoadGraph.from_template("town10")
        self.segment = self.graph.get_segment("r15.s0.l-1")
        middle = self.segment.length_m / 2
        position = SegmentPosition(self.segment.id, middle)
        events = (
            EventSpawn("pedestrian", position, 1.0),
            EventSpawn("pedestrian", position, 1.0, PedestrianMotion(trigger_m=15.0, give_up_s=20.0)),
            EventSpawn("pedestrian", position, 1.0, PedestrianMotion(trigger_m=15.0)),
        )
        self.record = telemetry(samples=1)
        self.walkers = _Walkers(_FakeCarla, _FakeWorld(), self.graph, events, self.record, {self.segment.id})
        self.x, self.y, _ = self.segment.point_at(middle)
        self.yaw = self.segment.heading_at(middle)

    def car_behind(self, meters):
        """The car on the lane, this many meters before the walkers, facing them."""
        yaw = math.radians(self.yaw)
        return _CarState(self.x - meters * math.cos(yaw), self.y - meters * math.sin(yaw), 0.0, self.yaw, 8.0)

    def triggers(self):
        return self.record.events_of(TelemetryEventKind.HAZARD_TRIGGERED)

    def test_a_walker_that_waits_moves_only_once_the_car_is_close(self):
        self.walkers.update(1.0, self.car_behind(60.0))
        crossing, waiting, _ = self.walkers.walking
        self.assertGreater(crossing.control.speed, 0.0)
        self.assertEqual(waiting.control.speed, 0.0)
        self.walkers.update(1.05, self.car_behind(40.0))
        self.assertEqual(waiting.end_s, math.inf)
        self.walkers.update(1.10, self.car_behind(12.0))
        self.assertLess(waiting.end_s, math.inf)
        self.assertGreater(waiting.control.speed, 0.0)
        first = self.triggers()[0]
        self.assertLess(first.detail["distance_m"], 15.0)
        self.assertNotIn("gave_up", first.detail)

    def test_a_walker_ignores_a_car_off_the_route_or_behind_it(self):
        self.walkers.route_segments = set()
        self.walkers.update(1.0, self.car_behind(5.0))
        self.walkers.update(2.0, self.car_behind(5.0))
        self.assertEqual(self.triggers(), [])
        self.walkers.route_segments = {self.segment.id}
        self.walkers.update(3.0, self.car_behind(-5.0))
        self.assertEqual(self.triggers(), [])

    def test_a_rolled_walker_gives_up_in_time_and_a_placed_one_waits_on(self):
        self.walkers.update(1.0, self.car_behind(80.0))
        _, rolled, placed = self.walkers.walking
        self.walkers.update(21.0, self.car_behind(80.0))
        self.assertLess(rolled.end_s, math.inf)
        self.assertEqual(placed.end_s, math.inf)
        self.assertTrue(self.triggers()[0].detail["gave_up"])

    def test_the_end_of_a_walk_carries_the_same_detail_as_its_start(self):
        self.walkers.update(1.0, self.car_behind(60.0))
        self.walkers.update(1.10, self.car_behind(12.0))
        self.walkers.update(60.0, self.car_behind(60.0))
        starts = [event.detail for event in self.record.events_of(TelemetryEventKind.HAZARD_STARTED)]
        ends = [event.detail for event in self.record.events_of(TelemetryEventKind.HAZARD_ENDED)]
        self.assertEqual(ends, starts)

    def test_a_waiting_walker_stands_outside_the_cars_path(self):
        self.walkers.update(1.0, self.car_behind(60.0))
        settings = CONFIG.driver.runner.walker
        location = self.walkers.walking[1].actor.get_location()
        off = math.hypot(location.x - self.x, location.y - self.y)
        self.assertAlmostEqual(off, settings.start_off_m, places=3)
        self.assertGreater(off, CONFIG.driver.controller.path_half_width_m + settings.radius_m)


if __name__ == "__main__":
    unittest.main()
