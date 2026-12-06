import tempfile
import unittest
from pathlib import Path

from pyotter import Driver, Planner, World
from pyotter.core import RoadGraphError, WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.json_file import file_fingerprint, read_json, write_json
from pyotter.modules.driver import ScenarioFile, ScenarioStore
from pyotter.modules.planner import RouteMode


def write_rolls(folder, graph, stem, seeds, duration_s=120.0):
    """One scenario per route mode for each seed, named like the lab names them."""
    hazards = WorldHazardLibrary()
    store = ScenarioStore(folder)
    a, b = graph.spawn_points[18], graph.spawn_points[127]
    paths = []
    for seed in seeds:
        spawns = World.roll_hazards(graph, hazards, seed=seed, duration_s=duration_s)
        for mode in RouteMode:
            route = Planner.route(a, b, graph, mode=mode, risk_scale=2)
            name = f"{stem}-seed{seed}-{mode.value}"
            scenario = Driver.scenario(graph, spawns, route, name=name)
            paths.append(store.save(scenario, forecast_name=stem, spawns_name=f"{stem}-seed{seed}"))
    return paths


def hand_made_graph():
    graph = WorldRoadGraph.from_template("town10")
    for segment in graph.segments_in_junction(189):
        segment.assign_hazard_probability([("pedestrian", 0.03)])
    graph.set_time_of_day(17.5)
    return graph


class Catalog(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        named = write_rolls(self.folder.name, World.forecast_template("town10", "drizzle"), "town10-drizzle", [1, 2])
        custom = write_rolls(self.folder.name, hand_made_graph(), "town10-hotspot", [7])
        custom += write_rolls(self.folder.name, hand_made_graph(), "town10-hotspot-long", [7], duration_s=240.0)
        self.paths = named + custom
        self.catalog = Driver.catalog(self.paths)

    def tearDown(self):
        self.folder.cleanup()

    def test_files_are_grouped_by_forecast_then_by_roll(self):
        self.assertEqual([forecast.name for forecast in self.catalog.forecasts],
                         ["drizzle", "town10-hotspot / town10-hotspot-long"])
        drizzle = self.catalog.forecast("drizzle")
        self.assertEqual(drizzle.seeds, [1, 2])
        self.assertEqual([(roll.seed, roll.duration_s) for roll in drizzle.rolls], [(1, 120.0), (2, 120.0)])
        for roll in drizzle.rolls:
            self.assertEqual([route.mode for route in roll.routes], list(RouteMode))
        self.assertEqual(len(self.catalog.files), len(self.paths))
        self.assertEqual(self.catalog.named_files(), {"drizzle": 6})

    def test_a_seed_gives_its_longest_roll_unless_a_duration_is_asked_for(self):
        hotspot = self.catalog.forecast("town10-hotspot / town10-hotspot-long")
        self.assertEqual(hotspot.roll(7).duration_s, 240.0)
        self.assertEqual(hotspot.roll(7, duration_s=120.0).duration_s, 120.0)
        with self.assertRaises(ValueError):
            hotspot.roll(8)
        with self.assertRaises(ValueError):
            self.catalog.forecast("heavy-rain")

    def test_a_forecast_without_a_name_is_summarized_all_the_same(self):
        summary = self.catalog.forecast("town10-hotspot / town10-hotspot-long").summary
        self.assertIsNone(summary.name)
        self.assertEqual(summary.events[0].junction_ids, (189,))


class UnknownDriver(unittest.TestCase):
    def test_a_driver_from_another_version_is_kept_and_named_but_cannot_be_driven(self):
        with tempfile.TemporaryDirectory() as folder:
            (path, *_) = write_rolls(folder, hand_made_graph(), "town10-hotspot", [7])
            data = read_json(path)
            data["driver"]["reaction_time_s"] = 3.0
            write_json(path, data)
            path = path.rename(path.with_name(f"{data['name']}.{file_fingerprint(path)[:12]}.json"))
            scenario = ScenarioFile.read(path)
            self.assertEqual(scenario.unknown_driver_fields, ("reaction_time_s",))
            self.assertEqual((scenario.name, scenario.stem), ("town10-hotspot-seed7-risk-aware", "town10-hotspot"))
            self.assertEqual(len(Driver.catalog([path]).files), 1)
            with self.assertRaisesRegex(RoadGraphError, "reaction_time_s"):
                scenario.load()
            with self.assertRaises(RoadGraphError):
                ScenarioStore.of(path).load(path)

    def test_events_on_route_are_those_on_its_segments(self):
        with tempfile.TemporaryDirectory() as folder:
            (path, *_) = write_rolls(folder, hand_made_graph(), "town10-hotspot", [7])
            scenario = ScenarioFile.read(path)
            on_route = set(scenario.route.segment_ids)
            expected = [event for event in scenario.spawns.events if event.position.segment_id in on_route]
            self.assertEqual(scenario.events_on_route(), expected)
            self.assertEqual(scenario.load().name, scenario.name)


if __name__ == "__main__":
    unittest.main()
