import math
import tempfile
import unittest
from pathlib import Path

from pyotter import Planner, World
from pyotter.core import ConditionForecast, RoadGraphError, WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.core.utilities.sun import expected_visibility_loss
from pyotter.modules.world import WorldHazardProbability


class Forecast(unittest.TestCase):
    def setUp(self):
        self.hazards = WorldHazardLibrary()
        self.graph = WorldRoadGraph.from_template("town10")

    def test_every_named_forecast_fits_town10_and_rolls(self):
        names = World.forecast_names()
        self.assertEqual(names[0], "clear-noon")
        self.assertEqual(names[-1], "storm-crowds")
        hashes = set()
        for name in names:
            graph = WorldRoadGraph.from_template("town10")
            World.forecast(graph, name)
            spawns = World.roll_hazards(graph, self.hazards, seed=3, duration_s=60.0)
            self.assertEqual(spawns.probabilities_hash, graph.forecast_hash())
            hashes.add(graph.forecast_hash())
        self.assertEqual(len(hashes), len(names))

    def test_a_named_forecast_is_recognized_on_any_copy_of_its_graph(self):
        graph = World.forecast_template("town10", "rush-hour-sunset")
        self.assertEqual(World.identify_forecast(graph), "rush-hour-sunset")
        self.assertEqual(World.identify_forecast(WorldRoadGraph.from_dict(graph.to_dict())), "rush-hour-sunset")
        graph.set_time_of_day(9.0)
        self.assertIsNone(World.identify_forecast(graph))
        self.assertEqual(World.forecast_template("town10", "rush-hour-sunset").time_of_day_h, 17.5)

    def test_a_hand_made_forecast_has_no_name(self):
        for segment in self.graph.segments_in_junction(189):
            segment.assign_hazard_probability([(self.hazards.pedestrian, 0.03)])
        self.assertIsNone(World.identify_forecast(self.graph))

    def test_the_summary_gives_each_events_reach_and_every_condition(self):
        for segment in self.graph.segments_in_junction(189):
            segment.assign_hazard_probability([(self.hazards.pedestrian, 0.03)])
        self.graph.set_condition(self.hazards.wet_road, probability=0.9, severity="high")
        self.graph.set_time_of_day(17.5)
        summary = World.summarize(self.graph)
        lanes = len(self.graph.segments_in_junction(189))
        self.assertIsNone(summary.name)
        self.assertEqual(summary.forecast_hash, self.graph.forecast_hash())
        self.assertEqual((summary.segments, summary.time_of_day_h), (len(self.graph.segments), 17.5))
        self.assertEqual([condition.hazard_id for condition in summary.conditions], ["wet_road"])
        (pedestrian,) = summary.events
        self.assertEqual((pedestrian.hazard_id, pedestrian.segments, pedestrian.junction_ids), ("pedestrian", lanes, (189,)))
        self.assertAlmostEqual(pedestrian.starts_per_s, 0.03 * lanes)
        self.assertEqual(World.summarize(World.forecast_template("town10", "drizzle")).name, "drizzle")

    def test_applying_a_forecast_replaces_the_old_one(self):
        World.forecast(self.graph, "storm-crowds")
        World.forecast(self.graph, "clear-noon")
        self.assertEqual(set(self.graph.conditions), set())
        self.assertEqual(self.graph.time_of_day_h, 12.0)
        self.assertEqual(self.graph.event_ids(), {"pedestrian"})

    def test_conditions_come_from_the_config(self):
        forecast = World.forecast(self.graph, "heavy-rain")
        wet = self.graph.get_condition("wet_road")
        self.assertEqual((wet.probability, wet.variability), (1.0, 0.1))
        self.assertAlmostEqual(wet.severity, 5 / 6)
        self.assertEqual(forecast.time_of_day_h, 15.0)

    def test_pedestrians_scale_with_length_junctions_and_hotspots(self):
        forecast = WorldHazardProbability("test", pedestrians_per_km_s=0.1, junction_factor=3.0, hotspots=((189, 2.0),))
        expected = lambda segment, factor: 1.0 - math.exp(-0.1 * segment.length_m / 1000 * factor)
        road = self.graph.get_segment("r15.s0.l-1")
        busy = self.graph.segments_in_junction(189)[0]
        quiet = self.graph.segments_in_junction(841)[0]
        self.assertAlmostEqual(forecast.pedestrian_probability(road), expected(road, 1.0))
        self.assertAlmostEqual(forecast.pedestrian_probability(busy), expected(busy, 6.0))
        self.assertAlmostEqual(forecast.pedestrian_probability(quiet), expected(quiet, 3.0))

    def test_a_road_hotspot_raises_every_lane_of_its_road_and_no_junction(self):
        forecast = WorldHazardProbability("test", pedestrians_per_km_s=0.1, junction_factor=3.0, road_hotspots=((15, 8.0),),
                                          ahead_on_road=0.6)
        expected = lambda segment, factor: 1.0 - math.exp(-0.1 * segment.length_m / 1000 * factor)
        lanes = [segment for segment in self.graph.get_segments() if segment.road_id == 15]
        self.assertGreater(len(lanes), 1)
        for lane in lanes:
            self.assertAlmostEqual(forecast.pedestrian_probability(lane), expected(lane, 8.0))
        other = self.graph.get_segment("r17.s0.l-1")
        junction = self.graph.segments_in_junction(841)[0]
        self.assertAlmostEqual(forecast.pedestrian_probability(other), expected(other, 1.0))
        self.assertAlmostEqual(forecast.pedestrian_probability(junction), expected(junction, 3.0))
        World.forecast(self.graph, forecast)
        self.assertEqual(WorldHazardProbability.from_dict(forecast.to_dict()), forecast)

    def test_a_forecast_with_no_road_hotspot_stores_none(self):
        self.assertNotIn("road_hotspots", WorldHazardProbability.from_config("storm-crowds").to_dict())

    def test_a_road_hotspot_must_be_a_road_outside_the_junctions(self):
        inside = self.graph.segments_in_junction(841)[0].road_id
        for road_id in (99999, inside):
            with self.assertRaisesRegex(RoadGraphError, "not a road outside"):
                World.forecast(self.graph, WorldHazardProbability("x", pedestrians_per_km_s=0.1, road_hotspots=((road_id, 2.0),)))

    def test_no_pedestrians_assigns_no_event(self):
        wet = ConditionForecast("wet_road", 1.0, 0.5)
        forecast = WorldHazardProbability("dry", conditions=(wet,), time_of_day_h=10.0)
        World.forecast(self.graph, forecast)
        self.assertEqual(self.graph.event_ids(), set())
        self.assertEqual(self.graph.hazard_ids(), {"wet_road"})

    def test_a_forecast_saves_and_loads_to_the_same_forecast(self):
        forecast = WorldHazardProbability.from_config("storm-crowds")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "storm-crowds.json"
            forecast.save(path)
            self.assertEqual(WorldHazardProbability.load(path), forecast)
        with self.assertRaises(RoadGraphError):
            WorldHazardProbability.from_dict({"name": "x"})

    def test_rejects_unknown_names_hotspots_and_negative_rates(self):
        with self.assertRaises(RoadGraphError):
            World.forecast(self.graph, "sunny-mars")
        with self.assertRaises(RoadGraphError):
            World.forecast(self.graph, WorldHazardProbability("x", pedestrians_per_km_s=0.1, hotspots=((99999, 2.0),)))
        with self.assertRaises(RoadGraphError):
            WorldHazardProbability("x", pedestrians_per_km_s=-1.0)


class Night(unittest.TestCase):
    def setUp(self):
        self.hazards = WorldHazardLibrary()
        self.graph = WorldRoadGraph.from_template("town10")
        self.graph.set_condition(self.hazards.wet_road, probability=1.0, severity=0.5)

    def roll(self, hour):
        self.graph.set_time_of_day(hour)
        return World.roll_hazards(self.graph, self.hazards, seed=5, duration_s=10.0).sun

    def test_the_dark_costs_visibility_only_at_night(self):
        self.assertEqual(self.roll(12.0).night_loss, 0.0)
        self.assertEqual(self.roll(17.5).night_loss, 0.0)
        self.assertAlmostEqual(self.roll(22.0).night_loss, CONFIG.world.sun.night_visibility_loss)
        dusk = self.roll(18.25).night_loss
        self.assertTrue(0.0 < dusk < CONFIG.world.sun.night_visibility_loss)

    def test_the_planner_sees_the_night_in_the_forecast(self):
        self.graph.set_time_of_day(12.0)
        day = expected_visibility_loss(self.graph)
        self.graph.set_time_of_day(22.0)
        night = expected_visibility_loss(self.graph)
        self.assertTrue(all(night[sid] > day[sid] for sid in day))

    def test_a_night_world_still_plans(self):
        World.forecast(self.graph, "foggy-night")
        start, end = self.graph.spawn_points[18], self.graph.spawn_points[127]
        naive = Planner.route(start, end, self.graph, mode="naive")
        careful = Planner.route(start, end, self.graph, mode="risk-aware", risk_scale=2.0)
        self.assertGreaterEqual(careful.estimated_time_s, naive.estimated_time_s)


if __name__ == "__main__":
    unittest.main()
