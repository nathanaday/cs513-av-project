import json
import math
import unittest

from pyotter import World
from pyotter.core import RoadGraphError, WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.world import WorldHazardProbability, WorldHazardSpawns

SETTINGS = CONFIG.world.traffic
LONG_ROAD = "r10.s0.l-2"


def commute(**changes) -> WorldHazardProbability:
    fields = dict(name="trial", time_of_day_h=8.0, signals=True, traffic_per_km=12.0,
                  traffic_hotspots=((189, 3.0),), traffic_variability=0.2,
                  red_light_runs_per_junction_s=0.005, runner_hotspots=((189, 4.0),))
    fields.update(changes)
    return WorldHazardProbability(**fields)


def forecast(recipe: WorldHazardProbability) -> WorldRoadGraph:
    graph = WorldRoadGraph.from_template("town10")
    World.forecast(graph, recipe)
    return graph


class TrafficForecast(unittest.TestCase):
    def setUp(self):
        self.graph = forecast(commute())

    def test_traffic_and_runners_need_signals(self):
        with self.assertRaises(RoadGraphError):
            WorldHazardProbability("no-lights", traffic_per_km=5.0)
        with self.assertRaises(RoadGraphError):
            WorldHazardProbability("no-lights", red_light_runs_per_junction_s=0.01)
        graph = WorldRoadGraph.from_template("town10")
        graph.get_segment(LONG_ROAD).traffic_per_km = 10.0
        with self.assertRaises(RoadGraphError):
            World.check_forecast(graph, WorldHazardLibrary())
        graph.set_signals(True)
        World.check_forecast(graph, WorldHazardLibrary())

    def test_signals_put_the_maps_lights_in_force(self):
        self.assertTrue(self.graph.signals)
        self.assertEqual(len(self.graph.signal_lanes), 56)
        junctions = {self.graph.get_segment(sid).junction_id for sid in self.graph.signal_lanes}
        self.assertEqual(junctions, {23, 189, 468, 532, 719})
        self.assertTrue(self.graph.has_signal("r255.s0.l-1"))
        self.assertFalse(self.graph.has_signal("r516.s0.l1"))  # a lane of junction 468 with no light
        plain = forecast(WorldHazardProbability("plain", time_of_day_h=8.0))
        self.assertFalse(plain.signals)
        self.assertFalse(plain.has_signal("r255.s0.l-1"))

    def test_every_lane_has_a_density_and_hotspots_have_more(self):
        self.assertEqual(self.graph.get_segment(LONG_ROAD).traffic_per_km, 12.0)
        for lane in self.graph.segments_in_junction(189):
            self.assertEqual(lane.traffic_per_km, 36.0)
            for successor in lane.successors:
                self.assertEqual(self.graph.get_segment(successor).traffic_per_km, 36.0)
        # r18 leads into r19, which leads into the junction: the whole road is busier
        self.assertEqual(self.graph.get_segment("r18.s0.l-1").traffic_per_km, 36.0)
        self.assertEqual({segment.traffic_per_km for segment in self.graph.get_segments()}, {12.0, 36.0})
        self.assertIn("traffic", self.graph.hazard_ids())

    def test_a_junctions_runner_rate_is_shared_by_its_light_controlled_lanes(self):
        for junction_id, rate in ((189, 0.02), (719, 0.005)):
            lanes = self.graph.signal_lanes_in(junction_id)
            chance = lanes[0].hazard_probability("red_light_runner")
            self.assertAlmostEqual(chance, 1.0 - math.exp(-rate / len(lanes)))
            self.assertTrue(all(lane.hazard_probability("red_light_runner") == chance for lane in lanes))
        self.assertEqual(self.graph.get_segment("r516.s0.l1").hazard_probability("red_light_runner"), 0.0)
        self.assertEqual(self.graph.get_segment(LONG_ROAD).hazard_probability("red_light_runner"), 0.0)

    def test_a_runner_off_a_light_controlled_lane_is_rejected(self):
        self.graph.get_segment("r516.s0.l1").assign_hazard_probability([("red_light_runner", 0.01)])
        with self.assertRaises(RoadGraphError):
            World.check_forecast(self.graph, WorldHazardLibrary())

    def test_traffic_and_signals_change_the_forecast_hash(self):
        hashes = {
            forecast(recipe).forecast_hash() for recipe in (
                WorldHazardProbability("a", time_of_day_h=8.0),
                WorldHazardProbability("b", time_of_day_h=8.0, signals=True),
                commute(red_light_runs_per_junction_s=0.0),
                commute(red_light_runs_per_junction_s=0.0, traffic_variability=0.3),
                commute(red_light_runs_per_junction_s=0.0, traffic_per_km=13.0),
            )
        }
        self.assertEqual(len(hashes), 5)

    def test_unset_fields_are_left_out_of_saved_forms(self):
        plain = forecast(WorldHazardProbability("plain", time_of_day_h=8.0, pedestrians_per_km_s=0.02))
        data = plain.to_dict()
        self.assertNotIn("signal_lanes", data)
        self.assertNotIn("traffic_variability", data)
        self.assertTrue(all("traffic_per_km" not in segment for segment in data["segments"].values()))
        recipe = WorldHazardProbability("plain", time_of_day_h=8.0).to_dict()
        self.assertNotIn("signals", recipe)
        self.assertNotIn("traffic_per_km", recipe)
        spawns = World.roll_hazards(plain, WorldHazardLibrary(), 1, duration_s=30.0).to_dict()
        self.assertNotIn("traffic", spawns)
        self.assertNotIn("traffic_level", spawns)
        self.assertTrue(all("vehicle" not in event for event in spawns["events"]))

    def test_forecast_and_recipe_survive_a_save(self):
        data = json.loads(json.dumps(self.graph.to_dict()))
        self.assertEqual(WorldRoadGraph.from_dict(data), self.graph)
        recipe = commute()
        self.assertEqual(WorldHazardProbability.from_dict(json.loads(json.dumps(recipe.to_dict()))), recipe)

    def test_summary_reports_the_traffic(self):
        summary = World.summarize(self.graph)
        self.assertTrue(summary.signals)
        self.assertEqual(summary.traffic.peak_per_km, 36.0)
        self.assertEqual(summary.traffic.variability, 0.2)
        self.assertTrue(12.0 < summary.traffic.per_km < 36.0)
        self.assertIn(189, summary.traffic.busy_junction_ids)
        self.assertIsNone(World.summarize(forecast(WorldHazardProbability("plain", time_of_day_h=8.0))).traffic)


class TrafficRoll(unittest.TestCase):
    def setUp(self):
        self.hazards = WorldHazardLibrary()
        self.graph = forecast(commute())

    def roll(self, seed=7, duration_s=150.0, graph=None):
        return World.roll_hazards(graph or self.graph, self.hazards, seed, duration_s=duration_s)

    def test_same_seed_gives_the_same_traffic_and_another_seed_does_not(self):
        self.assertEqual(self.roll().traffic, self.roll().traffic)
        self.assertNotEqual(self.roll().traffic, self.roll(seed=8).traffic)

    def test_cars_start_outside_junctions_inside_the_margins_and_a_headway_apart(self):
        spawns = self.roll()
        self.assertGreater(len(spawns.traffic), 20)
        by_segment = {}
        for car in spawns.traffic:
            segment = self.graph.get_segment(car.position.segment_id)
            self.assertFalse(segment.in_junction)
            self.assertGreaterEqual(car.position.offset_m, SETTINGS.end_margin_m)
            self.assertLessEqual(car.position.offset_m, segment.length_m - SETTINGS.end_margin_m)
            self.assertIn(car.blueprint, SETTINGS.blueprints)
            self.assertTrue(SETTINGS.speed_factor[0] <= car.speed_factor <= SETTINGS.speed_factor[1])
            by_segment.setdefault(segment.id, []).append(car.position.offset_m)
        for offsets in by_segment.values():
            self.assertEqual(offsets, sorted(offsets))
            for before, after in zip(offsets, offsets[1:]):
                self.assertGreaterEqual(after - before, SETTINGS.headway_m)

    def test_the_count_on_a_road_follows_its_density_and_the_runs_level(self):
        road = self.graph.get_segment(LONG_ROAD)
        expected = road.traffic_per_km * road.length_m / 1000.0
        ratios = []
        for seed in range(300):
            spawns = self.roll(seed=seed, duration_s=1.0)
            self.assertTrue(0.8 <= spawns.traffic_level <= 1.2)
            count = sum(car.position.segment_id == LONG_ROAD for car in spawns.traffic)
            ratios.append(count / (expected * spawns.traffic_level))
        self.assertAlmostEqual(sum(ratios) / len(ratios), 1.0, delta=0.08)

    def test_a_density_too_high_for_the_headway_fills_the_lane(self):
        graph = forecast(commute(traffic_per_km=500.0, traffic_hotspots=(), traffic_variability=0.0))
        road = graph.get_segment(LONG_ROAD)
        offsets = [car.position.offset_m for car in self.roll(graph=graph).traffic if car.position.segment_id == LONG_ROAD]
        usable_m = road.length_m - 2.0 * SETTINGS.end_margin_m
        self.assertTrue(usable_m / SETTINGS.headway_m - 1 <= len(offsets) <= usable_m / SETTINGS.headway_m + 1)

    def test_an_itinerary_follows_the_lanes_for_the_whole_run(self):
        for car in self.roll().traffic:
            self.assertEqual(car.itinerary[0], car.position.segment_id)
            for here, there in zip(car.itinerary, car.itinerary[1:]):
                self.assertIn(there, self.graph.get_segment(here).successors)
            length_m = sum(self.graph.get_segment(sid).length_m for sid in car.itinerary) - car.position.offset_m
            self.assertGreaterEqual(length_m, 150.0 * 30.0 / 3.6)

    def test_turns_favor_the_busier_road(self):
        # r4.s0.l-2 leads straight on to junction 189's roads or turns away from them.
        graph = forecast(commute(traffic_hotspots=((189, 50.0),)))
        turns = {"busy": 0, "quiet": 0}
        for seed in range(40):
            for car in self.roll(seed=seed, graph=graph).traffic:
                for here, there in zip(car.itinerary, car.itinerary[1:]):
                    choices = graph.get_segment(here).successors
                    beyond = {sid: graph.get_segment(graph.get_segment(sid).successors[0]).traffic_per_km
                              for sid in choices if graph.get_segment(sid).in_junction}
                    if len(set(beyond.values())) == 2:
                        turns["busy" if beyond[there] == max(beyond.values()) else "quiet"] += 1
        self.assertGreater(turns["busy"], 10 * turns["quiet"])

    def test_one_segments_forecast_leaves_the_starts_elsewhere_unchanged(self):
        before = self.roll()
        self.graph.get_segment(LONG_ROAD).traffic_per_km = 80.0
        after = self.roll()

        def starts(spawns, on_road):
            return [car.position for car in spawns.traffic if (car.position.segment_id == LONG_ROAD) == on_road]

        self.assertEqual(starts(before, False), starts(after, False))
        self.assertGreater(len(starts(after, True)), len(starts(before, True)))

    def test_a_longer_run_keeps_the_starts_and_extends_the_itineraries(self):
        short, long = self.roll(duration_s=60.0), self.roll(duration_s=240.0)
        self.assertEqual([car.position for car in short.traffic], [car.position for car in long.traffic])
        for a, b in zip(short.traffic, long.traffic):
            self.assertEqual((a.blueprint, a.speed_factor), (b.blueprint, b.speed_factor))
            self.assertEqual(b.itinerary[:len(a.itinerary)], a.itinerary)
            self.assertGreater(len(b.itinerary), len(a.itinerary))

    def test_no_traffic_forecast_rolls_no_cars(self):
        graph = forecast(WorldHazardProbability("lights", time_of_day_h=8.0, signals=True))
        spawns = self.roll(graph=graph)
        self.assertEqual(spawns.traffic, ())
        self.assertEqual(spawns.traffic_level, 1.0)
        self.assertNotIn("traffic", spawns.hazard_ids())

    def test_traffic_survives_a_save(self):
        spawns = self.roll()
        self.assertEqual(WorldHazardSpawns.from_dict(json.loads(json.dumps(spawns.to_dict()))), spawns)
        self.assertIn("traffic", spawns.hazard_ids())


class RedLightRunnerRoll(unittest.TestCase):
    def setUp(self):
        self.hazards = WorldHazardLibrary()
        self.graph = forecast(commute(red_light_runs_per_junction_s=0.02))
        self.spawns = World.roll_hazards(self.graph, self.hazards, 11, duration_s=200.0)
        self.runners = self.spawns.events_of("red_light_runner")

    def test_runners_enter_light_controlled_lanes_at_about_the_forecast_rate(self):
        expected = 200.0 * 0.02 * (4 + 4.0)  # four plain junctions and the hotspot at four times the rate
        self.assertTrue(0.5 * expected <= len(self.runners) <= 1.5 * expected)
        for event in self.runners:
            self.assertTrue(self.graph.has_signal(event.position.segment_id))
            self.assertEqual(event.position.offset_m, 0.0)
            self.assertIsNone(event.motion)

    def test_a_runner_carries_a_car_born_upstream_that_drives_through_the_lane(self):
        upstream_m = CONFIG.world.red_light_runners.upstream_m
        low, high = CONFIG.world.red_light_runners.speed_factor
        for event in self.runners:
            car = event.vehicle
            lane = event.position.segment_id
            self.assertEqual(car.itinerary[0], car.position.segment_id)
            self.assertIn(lane, car.itinerary)
            self.assertGreater(len(car.itinerary), car.itinerary.index(lane) + 1)
            for here, there in zip(car.itinerary, car.itinerary[1:]):
                self.assertIn(there, self.graph.get_segment(here).successors)
            before = car.itinerary[:car.itinerary.index(lane)]
            run_up_m = sum(self.graph.get_segment(sid).length_m for sid in before) - car.position.offset_m
            self.assertAlmostEqual(run_up_m, upstream_m, places=6)
            self.assertTrue(low <= car.speed_factor <= high)

    def test_pedestrians_carry_no_car_and_keep_their_times(self):
        with_people = commute(red_light_runs_per_junction_s=0.02, pedestrians_per_km_s=0.05)
        without_runners = commute(red_light_runs_per_junction_s=0.0, pedestrians_per_km_s=0.05)
        both = World.roll_hazards(forecast(with_people), self.hazards, 11, duration_s=60.0)
        alone = World.roll_hazards(forecast(without_runners), self.hazards, 11, duration_s=60.0)
        self.assertEqual(both.events_of("pedestrian"), alone.events_of("pedestrian"))
        self.assertTrue(all(event.vehicle is None for event in both.events_of("pedestrian")))
        self.assertTrue(both.events_of("red_light_runner"))

    def test_runners_survive_a_save(self):
        self.assertEqual(WorldHazardSpawns.from_dict(json.loads(json.dumps(self.spawns.to_dict()))), self.spawns)

    def test_no_runner_waits_for_the_car_unless_the_forecast_says_so(self):
        self.assertTrue(all(event.trigger_s is None and event.give_up_s is None for event in self.runners))
        saved = json.dumps(self.spawns.to_dict())
        self.assertNotIn("trigger_s", saved)
        self.assertNotIn("give_up_s", saved)
        self.assertNotIn("runners_ahead", commute().to_dict())

    def test_a_share_of_runners_waits_for_the_car_and_nothing_else_changes(self):
        recipe = commute(red_light_runs_per_junction_s=0.02, runners_ahead=0.5)
        self.assertEqual(WorldHazardProbability.from_dict(json.loads(json.dumps(recipe.to_dict()))), recipe)
        graph = forecast(recipe)
        self.assertNotEqual(graph.forecast_hash(), self.graph.forecast_hash())
        staged = World.roll_hazards(graph, self.hazards, 11, duration_s=200.0)
        runners = staged.events_of("red_light_runner")
        plain = lambda event: (event.position, event.start_s, event.vehicle)
        self.assertEqual([plain(event) for event in runners], [plain(event) for event in self.runners])
        waiting = [event for event in runners if event.trigger_s is not None]
        self.assertAlmostEqual(len(waiting) / len(runners), 0.5, delta=0.2)
        near_s, far_s = CONFIG.world.red_light_runners.ahead_s
        for event in waiting:
            self.assertTrue(near_s <= event.trigger_s <= far_s)
            self.assertEqual(event.give_up_s, CONFIG.world.red_light_runners.give_up_s)
            self.assertIsNone(event.motion)
        self.assertEqual(WorldHazardSpawns.from_dict(json.loads(json.dumps(staged.to_dict()))), staged)

    def test_the_share_of_waiting_runners_is_a_chance(self):
        with self.assertRaises(RoadGraphError):
            commute(runners_ahead=1.5)


class SignalLead(unittest.TestCase):
    def setUp(self):
        self.hazards = WorldHazardLibrary()

    def test_each_run_draws_how_long_each_junctions_lights_have_run_and_nothing_else_changes(self):
        plain, led = forecast(commute()), forecast(commute(signal_lead_s=180.0))
        self.assertNotEqual(plain.forecast_hash(), led.forecast_hash())
        rolls = [World.roll_hazards(led, self.hazards, seed, duration_s=30.0) for seed in (1, 2)]
        with_lights = sorted({led.get_segment(sid).junction_id for sid in led.signal_lanes})
        for roll in rolls:
            self.assertEqual([junction for junction, _ in roll.signal_leads], with_lights)
            leads = [lead for _, lead in roll.signal_leads]
            self.assertTrue(all(0.0 <= lead <= 180.0 for lead in leads))
            self.assertEqual(len(set(leads)), len(with_lights))
        self.assertNotEqual(rolls[0].signal_leads, rolls[1].signal_leads)
        again = World.roll_hazards(led, self.hazards, 1, duration_s=30.0)
        self.assertEqual(again.signal_leads, rolls[0].signal_leads)
        without = World.roll_hazards(plain, self.hazards, 1, duration_s=30.0)
        self.assertEqual((without.signal_leads, without.events, without.traffic), ((), again.events, again.traffic))
        self.assertEqual(WorldHazardSpawns.from_dict(json.loads(json.dumps(again.to_dict()))), again)

    def test_a_forecast_without_a_lead_stores_none(self):
        plain = forecast(commute())
        self.assertNotIn("signal_lead_s", commute().to_dict())
        self.assertNotIn("signal_lead_s", plain.to_dict())
        self.assertNotIn("signal_leads", World.roll_hazards(plain, self.hazards, 1, duration_s=30.0).to_dict())
        led = commute(signal_lead_s=90.0)
        self.assertEqual(WorldHazardProbability.from_dict(led.to_dict()), led)
        self.assertEqual(WorldRoadGraph.from_dict(forecast(led).to_dict()).signal_lead_s, 90.0)

    def test_a_forecast_with_a_lead_holds_the_cycle_of_every_signal_lane(self):
        plain, led = forecast(commute()), forecast(commute(signal_lead_s=90.0))
        self.assertEqual(plain.signal_cycles, ())
        self.assertNotIn("signal_cycles", plain.to_dict())
        self.assertIsNone(plain.signal_cycle(plain.signal_lanes[0]))
        self.assertEqual([lane for lane, _, _ in led.signal_cycles], sorted(led.signal_lanes))
        for sid in led.signal_lanes:
            green_s, cycle_s = led.signal_cycle(sid)
            self.assertTrue(0.0 < green_s < cycle_s)
        self.assertEqual(WorldRoadGraph.from_dict(json.loads(json.dumps(led.to_dict()))).signal_cycles, led.signal_cycles)
        led.signal_cycles = led.signal_cycles[1:]
        with self.assertRaises(RoadGraphError):
            led.validate()

    def test_a_lead_needs_signals_and_cannot_be_negative(self):
        with self.assertRaises(RoadGraphError):
            WorldHazardProbability("x", pedestrians_per_km_s=0.1, signal_lead_s=60.0)
        with self.assertRaises(RoadGraphError):
            commute(signal_lead_s=-1.0)
        graph = forecast(commute(signal_lead_s=60.0))
        graph.set_signals(False)
        with self.assertRaises(RoadGraphError):
            graph.validate()


if __name__ == "__main__":
    unittest.main()
