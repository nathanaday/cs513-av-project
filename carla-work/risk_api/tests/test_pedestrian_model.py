import csv
import importlib.util
import math
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
RISK_API_DIR = ROOT / "carla-work" / "risk_api"
PLANNER_DIR = ROOT / "carla-work" / "client-runners"
for directory in (str(RISK_API_DIR), str(PLANNER_DIR)):
    if directory not in sys.path:
        sys.path.insert(0, directory)

from pedestrian_model import (  # noqa: E402
    DEFAULT_PARAMS,
    PedestrianParams,
    pedestrian_odds_column,
    pedestrian_probability,
    pedestrian_rolls,
)
from planner.world_risk import forecast_from_risk_api, read_odds, read_registry  # noqa: E402
from risk_api import RiskAPI  # noqa: E402


def load_carla_module():
    class Vector3D:
        def __init__(self, x=0.0, y=0.0, z=0.0):
            self.x, self.y, self.z = x, y, z

    class Location:
        def __init__(self, x=0.0, y=0.0, z=0.0):
            self.x, self.y, self.z = x, y, z

        def __add__(self, other):
            return Location(self.x + other.x, self.y + other.y, self.z + other.z)

        def __sub__(self, other):
            return Vector3D(self.x - other.x, self.y - other.y, self.z - other.z)

        def distance(self, other):
            return math.sqrt((self.x - other.x) ** 2 + (self.y - other.y) ** 2
                             + (self.z - other.z) ** 2)

    class Transform:
        def __init__(self, location):
            self.location = location

        def get_forward_vector(self):
            return Vector3D(1.0, 0.0, 0.0)

    class WalkerControl:
        def __init__(self, direction, speed):
            self.direction, self.speed = direction, speed

    carla = types.ModuleType("carla")
    carla.Location = Location
    carla.Vector3D = Vector3D
    carla.Transform = Transform
    carla.WalkerControl = WalkerControl

    module_name = "pedestrian_model_carla_test_double"
    spec = importlib.util.spec_from_file_location(
        module_name, RISK_API_DIR / "carla_pedestrians.py"
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"carla": carla, module_name: module}):
        spec.loader.exec_module(module)
    return module, carla


CARLA_PEDESTRIANS, FAKE_CARLA = load_carla_module()
FAKE_CARLA.LaneType = types.SimpleNamespace(Driving=object())


def load_scenario_module():
    module_name = "pedestrian_scenario_test_double"
    spec = importlib.util.spec_from_file_location(
        module_name, RISK_API_DIR / "pedestrian_scenario.py"
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {
        "carla": FAKE_CARLA,
        "carla_pedestrians": CARLA_PEDESTRIANS,
        module_name: module,
    }):
        spec.loader.exec_module(module)
    return module


PEDESTRIAN_SCENARIO = load_scenario_module()


class GeneratorTests(unittest.TestCase):
    SEGMENTS = ("r296.s0.l-1", "r296.s0.l2", "r6.s0.l-1")

    def test_seed_and_segment_streams_are_route_and_order_independent(self):
        full = pedestrian_rolls(41, self.SEGMENTS)
        reordered = pedestrian_rolls(41, reversed(self.SEGMENTS))
        subset = pedestrian_rolls(41, [self.SEGMENTS[1]])
        filtered = [row for row in full if row["segment_id"] == self.SEGMENTS[1]]

        self.assertEqual(full, reordered)
        self.assertEqual(subset, filtered)
        self.assertNotEqual(full, pedestrian_rolls(42, self.SEGMENTS))

    def test_odds_are_per_second_thinned_crossing_probability(self):
        probability = pedestrian_probability(DEFAULT_PARAMS)
        odds = pedestrian_odds_column(self.SEGMENTS)

        self.assertEqual(set(odds), set(self.SEGMENTS))
        self.assertTrue(all(math.isclose(value, probability, abs_tol=1e-15)
                            for value in odds.values()))
        self.assertTrue(0.001 <= probability <= 0.05)
        self.assertAlmostEqual(
            probability,
            1.0 - (1.0 - DEFAULT_PARAMS.p_appear_per_s) ** DEFAULT_PARAMS.p_cross,
        )

    def test_probability_is_rejected_outside_risk_api_sensible_range(self):
        with self.assertRaisesRegex(ValueError, "outside the configured sensible range"):
            PedestrianParams(p_appear_per_s=0.001, p_cross=0.5)

    def test_empirical_one_second_frequency_matches_published_probability(self):
        params = PedestrianParams(horizon_s=1.0)
        trials = 30_000
        incident_count = sum(
            any(row["will_cross"] for row in pedestrian_rolls(seed, ["r296.s0.l-1"], params))
            for seed in range(trials)
        )
        observed = incident_count / trials
        expected = pedestrian_probability(params)

        self.assertLess(abs(observed - expected), 0.0015,
                        f"observed {observed:.5f}, expected {expected:.5f}")

    def test_longer_dwell_exposes_more_of_same_fixed_roll_schedule(self):
        params = PedestrianParams(p_appear_per_s=0.05, p_cross=1.0, horizon_s=180.0)
        rolls = pedestrian_rolls(23, ["r296.s0.l-1"], params)
        short_dwell_events = sum(
            row["will_cross"] and row["t_after_entry_s"] <= 1.0 for row in rolls
        )
        long_dwell_events = sum(
            row["will_cross"] and row["t_after_entry_s"] <= 180.0 for row in rolls
        )

        self.assertGreater(long_dwell_events, short_dwell_events)


class ReferenceConsistencyTests(unittest.TestCase):
    def test_rate_by_mode_matches_planner_probability_conversion(self):
        segment_id = "r296.s0.l-1"
        pedestrian_p = pedestrian_probability(DEFAULT_PARAMS)
        catalog = {
            "schema_version": 1,
            "catalog_id": "pedestrian-test",
            "segments": {segment_id: {"length_m": 100.0, "successors": []}},
        }
        registry_path = RISK_API_DIR / "hazards.csv"
        registry = read_registry(registry_path)
        enabled = [hazard for hazard, row in registry.items() if row["enabled"]]

        with tempfile.TemporaryDirectory() as directory:
            odds_path = Path(directory) / "risk_pedestrian_test.csv"
            with odds_path.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=["segment_id", *enabled])
                writer.writeheader()
                row = {"segment_id": segment_id, **{hazard: 0.0 for hazard in enabled}}
                row["p_pedestrian"] = pedestrian_p
                writer.writerow(row)

            risk_api = RiskAPI(odds_path, registry_path)
            rate = risk_api.rate_by_mode(segment_id)["pedestrian_proximity"]
            forecast = forecast_from_risk_api(
                catalog, registry, read_odds(odds_path, registry)
            )

        planner_p = forecast["segments"][segment_id]["pedestrian"]
        self.assertAlmostEqual(planner_p, 1.0 - math.exp(-rate), places=12)
        self.assertAlmostEqual(planner_p, pedestrian_p, places=12)


class CarlaModuleTests(unittest.TestCase):
    def test_spawn_trigger_event_logging_completion_and_cleanup(self):
        class Blueprint:
            id = "walker.pedestrian.0001"

            @staticmethod
            def has_attribute(_name):
                return True

            @staticmethod
            def set_attribute(_name, _value):
                return None

        class BlueprintLibrary:
            @staticmethod
            def filter(_pattern):
                return [Blueprint()]

        class Walker:
            def __init__(self, actor_id, location):
                self.id = actor_id
                self.location = location
                self.controls = []
                self.is_alive = True

            def apply_control(self, control):
                self.controls.append(control)

            def get_location(self):
                return self.location

            def destroy(self):
                self.is_alive = False

        class World:
            def __init__(self):
                self.walkers = []

            @staticmethod
            def get_blueprint_library():
                return BlueprintLibrary()

            def try_spawn_actor(self, _blueprint, transform):
                walker = Walker(len(self.walkers) + 1, transform.location)
                self.walkers.append(walker)
                return walker

        class Ego:
            def __init__(self, x=0.0):
                self.location = FAKE_CARLA.Location(x, 0.0, 0.0)

            def get_location(self):
                return self.location

            def get_transform(self):
                return FAKE_CARLA.Transform(self.location)

        path = CARLA_PEDESTRIANS.CrossingPath(
            FAKE_CARLA.Location(8.0, 0.0, 0.0),
            FAKE_CARLA.Location(10.0, 0.0, 0.0),
            FAKE_CARLA.Location(10.0, 2.0, 0.0),
            FAKE_CARLA.Vector3D(0.0, 1.0, 0.0),
            2.0,
        )
        rolls = [
            {"event_id": "r1:pedestrian:00000", "segment_id": "r1",
             "t_after_entry_s": 0.0, "trigger_dist_m": 18.0, "side": "left",
             "walk_speed_mps": 1.4, "will_cross": True},
            {"event_id": "r1:pedestrian:00001", "segment_id": "r1",
             "t_after_entry_s": 0.0, "trigger_dist_m": 18.0, "side": "right",
             "walk_speed_mps": 1.4, "will_cross": False},
            {"event_id": "r1:pedestrian:00002", "segment_id": "r1",
             "t_after_entry_s": 0.0, "trigger_dist_m": 5.0, "side": "left",
             "walk_speed_mps": 1.4, "will_cross": True},
        ]
        world, events = World(), []
        controller = CARLA_PEDESTRIANS.CarlaPedestrianCrossings(
            world,
            rolls,
            lambda _record: path,
            lambda kind, timestamp, **detail: events.append((kind, timestamp, detail)),
            segment_ids=("r1", "empty"),
        )
        try:
            controller.enter_segment("r1", 0.0)
            controller.step(Ego(), 0.05)
            self.assertEqual(len(world.walkers), 3)
            self.assertEqual(
                [kind for kind, _time, _detail in events],
                ["pedestrian_spawned", "pedestrian_spawned", "pedestrian_spawned",
                 "pedestrian_crossing_started"],
            )
            crossing_walker = world.walkers[0]
            crossing_walker.location = FAKE_CARLA.Location(10.0, 2.6, 0.0)
            controller.step(Ego(), 0.10)
            self.assertEqual(events[-1][0], "pedestrian_crossing_completed")
            self.assertEqual(events[-1][2]["event_id"], rolls[0]["event_id"])
            controller.enter_segment("empty", 0.15)
            controller.step(Ego(8.0), 0.20)
            self.assertEqual(
                sum(kind == "pedestrian_crossing_started" for kind, _, _ in events),
                1,
            )
        finally:
            controller.close()
        self.assertTrue(all(not walker.is_alive for walker in world.walkers))

    def test_scenario_resolves_catalog_segment_and_crossing_path(self):
        class Transform:
            location = FAKE_CARLA.Location(10.0, 20.0, 1.0)

            @staticmethod
            def get_right_vector():
                return FAKE_CARLA.Vector3D(0.0, 2.0, 0.0)

        class Waypoint:
            transform = Transform()
            lane_width = 4.0

        class WorldMap:
            def __init__(self):
                self.lookup = None

            def get_waypoint_xodr(self, road_id, lane_id, s):
                self.lookup = (road_id, lane_id, s)
                return Waypoint()

        world_map = WorldMap()
        catalog = {
            "segments": {
                "r12.s3.l-1": {
                    "road_id": 12,
                    "section_id": 3,
                    "lane_id": -1,
                    "length_m": 8.0,
                    "geometry": [{"s": 40.0}, {"s": 43.5}],
                }
            }
        }
        path = PEDESTRIAN_SCENARIO.resolve_crossing_path(
            world_map, catalog, {"segment_id": "r12.s3.l-1", "side": "right"}
        )

        self.assertEqual(world_map.lookup, (12, -1, 43.5))
        self.assertEqual((path.start_location.x, path.start_location.y), (10.0, 23.0))
        self.assertEqual((path.end_location.x, path.end_location.y), (10.0, 17.0))
        self.assertEqual((path.direction.x, path.direction.y), (0.0, -1.0))
        self.assertEqual(path.length_m, 6.0)

    def test_scenario_uses_planner_segment_id_shape(self):
        waypoint = types.SimpleNamespace(road_id=296, section_id=0, lane_id=-1)

        self.assertEqual(
            PEDESTRIAN_SCENARIO.segment_id(waypoint),
            "r296.s0.l-1",
        )


class ScenarioSanityTests(unittest.TestCase):
    def test_30_kmh_unbraked_conflict_and_20_kmh_braking_margin(self):
        # A 3 m lateral offset at 1.4 m/s puts the walker at the conflict point
        # at almost exactly the time an 18 m approach takes at 30 km/h.
        conflict_distance_m = 18.0
        walker_speed_mps = 1.4
        pedestrian_time_to_conflict_s = 3.0 / walker_speed_mps
        ego_30_time_to_conflict_s = conflict_distance_m / (30.0 / 3.6)
        collision_window_s = 0.15
        unbraked_collision = (
            abs(ego_30_time_to_conflict_s - pedestrian_time_to_conflict_s) <= collision_window_s
        )
        self.assertTrue(unbraked_collision)

        speed_20_mps = 20.0 / 3.6
        reaction_s = 0.5
        braking_mps2 = 5.5
        stopping_distance_m = (
            speed_20_mps * reaction_s + speed_20_mps ** 2 / (2.0 * braking_mps2)
        )
        stop_time_s = reaction_s + speed_20_mps / braking_mps2
        self.assertAlmostEqual(stopping_distance_m, 5.58, places=2)
        self.assertLess(stopping_distance_m, conflict_distance_m)
        self.assertLess(stop_time_s, pedestrian_time_to_conflict_s)

        stopping_targets = {
            (30.0, 5.5): 10.48,
            (30.0, 3.5): 14.09,
            (20.0, 5.5): 5.58,
            (20.0, 3.5): 7.19,
        }
        for (speed_kmh, deceleration), expected in stopping_targets.items():
            with self.subTest(speed_kmh=speed_kmh, deceleration=deceleration):
                speed_mps = speed_kmh / 3.6
                distance = (
                    speed_mps * reaction_s + speed_mps ** 2 / (2.0 * deceleration)
                )
                self.assertAlmostEqual(distance, expected, places=2)


if __name__ == "__main__":
    unittest.main()
