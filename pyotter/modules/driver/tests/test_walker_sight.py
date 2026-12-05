import unittest
from types import SimpleNamespace

from pyotter.modules.driver.carla_runner import _CarState, _Walker, _Walkers
from pyotter.modules.driver.models.driving_scenario_telemetry import TelemetryEventKind
from pyotter.modules.driver.road_users import Footprint
from pyotter.modules.driver.tests.test_driver import telemetry


def fake_walker(x, y, start_s=0.0):
    """A walker standing at (x, y), with just what the sight check reads."""
    location = SimpleNamespace(x=x, y=y, z=0.0)
    actor = SimpleNamespace(get_location=lambda: location)
    control = SimpleNamespace(direction=SimpleNamespace(x=0.0, y=0.0), speed=0.0)
    detail = {"hazard_id": "pedestrian", "segment_id": "r1.s0.l1", "offset_m": 0.0}
    return _Walker(actor, control, control, None, None, start_s, float("inf"), detail, None, 0.9)


class WalkerSight(unittest.TestCase):
    def setUp(self):
        library = SimpleNamespace(filter=lambda pattern: [])
        world = SimpleNamespace(get_blueprint_library=lambda: library)
        self.record = telemetry(samples=0)
        self.walkers = _Walkers(None, world, None, (), self.record)
        self.car = _CarState(0.0, 0.0, 0.0, 0.0, 5.0)
        # A parked car between x 9 and 11, across y -2 to 2.
        self.blockers = [Footprint(10.0, 0.0, 0.0, 90.0, 2.0, 1.0)]

    def test_a_walker_behind_a_parked_car_is_not_seen(self):
        self.walkers.walking = [fake_walker(15.0, 0.0), fake_walker(15.0, 8.0)]
        seen = self.walkers.visible(self.car, 60.0, self.blockers, 1.0)
        self.assertEqual([(motion[0], motion[1]) for motion in seen], [(15.0, 8.0)])

    def test_the_first_sight_of_each_walker_is_logged_once_with_its_distance(self):
        hidden = fake_walker(15.0, 0.0)
        self.walkers.walking = [hidden]
        self.walkers.visible(self.car, 60.0, self.blockers, 1.0)
        self.assertEqual(self.record.events_of(TelemetryEventKind.HAZARD_SEEN), [])
        hidden.actor = SimpleNamespace(get_location=lambda: SimpleNamespace(x=6.0, y=8.0, z=0.0))
        self.walkers.visible(self.car, 60.0, self.blockers, 2.0)
        self.walkers.visible(self.car, 60.0, self.blockers, 2.05)
        (event,) = self.record.events_of(TelemetryEventKind.HAZARD_SEEN)
        self.assertEqual((event.time_s, event.detail["distance_m"]), (2.0, 10.0))

    def test_a_walker_spawned_on_this_tick_is_not_yet_seen(self):
        self.walkers.walking = [fake_walker(5.0, 0.0, start_s=1.0)]
        self.assertEqual(self.walkers.visible(self.car, 60.0, [], 1.0), [])
        self.assertEqual(len(self.walkers.visible(self.car, 60.0, [], 1.05)), 1)
