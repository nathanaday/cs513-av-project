import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from pyotter import World
from pyotter.core import RoadGraphError, WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.world import WorldHazardProbability, WorldHazardSpawns


def trigger_m(event):
    """How close the car comes before the pedestrian moves, or None if it moves at its start time."""
    return None if event.motion is None else event.motion.trigger_m


class StepOut(unittest.TestCase):
    def setUp(self):
        self.hazards = WorldHazardLibrary()
        self.graph = WorldRoadGraph.from_template("town10")
        self.forecast = WorldHazardProbability("busy", pedestrians_per_km_s=0.5, junction_factor=3.0,
                                               ahead_on_road=0.6, ahead_in_junction=0.2)

    def roll(self, forecast, seed=8, duration_s=120.0):
        World.forecast(self.graph, forecast)
        return World.roll_hazards(self.graph, self.hazards, seed, duration_s=duration_s)

    def test_lanes_in_junctions_get_their_own_chance_of_waiting(self):
        World.forecast(self.graph, self.forecast)
        road = self.graph.get_segment("r15.s0.l-1")
        junction = self.graph.segments_in_junction(189)[0]
        self.assertEqual(road.ahead_probability("pedestrian"), 0.6)
        self.assertEqual(junction.ahead_probability("pedestrian"), 0.2)

    def test_waiting_changes_no_time_or_place(self):
        never = self.roll(replace(self.forecast, ahead_on_road=0.0, ahead_in_junction=0.0))
        often = self.roll(self.forecast)
        self.assertEqual([(e.position, e.start_s) for e in never.events], [(e.position, e.start_s) for e in often.events])
        self.assertTrue(all(event.motion is None for event in never.events))

    def test_about_the_chance_wait_and_each_within_the_distance_range(self):
        spawns = self.roll(replace(self.forecast, ahead_in_junction=0.6))
        waiting = [event for event in spawns.events if trigger_m(event) is not None]
        self.assertGreater(len(spawns.events), 500)
        self.assertAlmostEqual(len(waiting) / len(spawns.events), 0.6, delta=0.05)
        # The distance a car at the limit of 50 km/h covers in the configured time.
        near_s, far_s = CONFIG.world.pedestrians.ahead_s
        self.assertTrue(all(near_s * 50 / 3.6 <= trigger_m(event) <= far_s * 50 / 3.6 for event in waiting))
        give_up_s = CONFIG.world.pedestrians.give_up_s
        self.assertTrue(all(event.motion.give_up_s == give_up_s for event in waiting))

    def test_the_same_seed_gives_the_same_pedestrians(self):
        self.assertEqual(self.roll(self.forecast), self.roll(self.forecast))
        self.assertNotEqual(self.roll(self.forecast).events, self.roll(self.forecast, seed=9).events)

    def test_spawns_keep_the_distance_and_older_files_still_load(self):
        spawns = self.roll(self.forecast, duration_s=20.0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "spawns.json"
            spawns.save(path)
            self.assertEqual(WorldHazardSpawns.load(path), spawns)
        data = spawns.to_dict()
        for event in data["events"]:
            event.pop("motion", None)
        self.assertTrue(all(event.motion is None for event in WorldHazardSpawns.from_dict(data).events))

    def test_the_forecast_hash_counts_the_chance_of_waiting(self):
        World.forecast(self.graph, self.forecast)
        often = self.graph.forecast_hash()
        World.forecast(self.graph, replace(self.forecast, ahead_on_road=0.1))
        self.assertNotEqual(self.graph.forecast_hash(), often)

    def test_a_chance_of_waiting_outside_0_to_1_is_refused(self):
        with self.assertRaises(RoadGraphError):
            replace(self.forecast, ahead_on_road=1.5)
        segment = self.graph.get_segment("r15.s0.l-1")
        with self.assertRaises(RoadGraphError):
            segment.assign_hazard_probability([("pedestrian", 0.1, -0.2)])

    def test_a_forecast_without_waiting_keeps_its_old_hash(self):
        segment = self.graph.get_segment("r15.s0.l-1")
        segment.assign_hazard_probability([("pedestrian", 0.1)])
        before = self.graph.forecast_hash()
        segment.assign_hazard_probability([("pedestrian", 0.1, 0.0)])
        self.assertEqual(self.graph.forecast_hash(), before)


if __name__ == "__main__":
    unittest.main()
