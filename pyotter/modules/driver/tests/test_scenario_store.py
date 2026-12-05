import tempfile
import unittest
from pathlib import Path

from pyotter import Driver, Planner, World
from pyotter.core import DrivingSafetyReq, RoadGraphError
from pyotter.core.utilities.config import CONFIG
from pyotter.core import WorldRoadGraph
from pyotter.core.utilities.json_file import file_fingerprint, read_json, write_json
from pyotter.modules.driver import DriverModel, ScenarioManifest, ScenarioStore, StoredKind
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.world import WorldHazardSpawns
from pyotter.modules.driver.tests.test_driver import world
from pyotter.modules.planner import RouteMode


class Store(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = ScenarioStore(self.root / "store")
        self.hazards, self.graph = world()
        self.a, self.b = self.graph.spawn_points[18], self.graph.spawn_points[127]
        self.route = Planner.route(self.a, self.b, self.graph, risk_scale=2)
        self.spawns = World.roll_hazards(self.graph, self.hazards, seed=5, duration_s=120)

    def scenario(self, name="demo", route=None, driver=None):
        return Driver.scenario(self.graph, self.spawns, route or self.route, driver=driver, name=name)

    def files(self, kind):
        return sorted((self.store.root / f"v{CONFIG.schema_version}" / kind.value).iterdir())

    def test_a_stored_scenario_loads_with_its_world_roll_route_and_driver(self):
        driver = DriverModel(safety=DrivingSafetyReq(min_gap_m=3.0), detection_range_m=40.0)
        scenario = self.scenario(driver=driver)
        path = self.store.save(scenario, forecast_name="town10-dusk", spawns_name="town10-dusk-seed5")
        loaded = self.store.load(path)
        self.assertEqual((loaded.spawns, loaded.route, loaded.driver, loaded.name), (self.spawns, self.route, driver, "demo"))
        self.assertEqual(loaded.graph, self.graph)
        self.assertEqual((loaded.fingerprint, loaded.inputs), (scenario.fingerprint, scenario.inputs))
        self.assertEqual(sorted(loaded.inputs), ["forecast", "route", "spawns"])
        self.assertEqual(path.relative_to(self.store.root).parts[:2], (f"v{CONFIG.schema_version}", "scenarios"))
        self.assertEqual(path.name, f"demo.{scenario.fingerprint[:12]}.json")
        self.assertTrue(self.files(StoredKind.SPAWNS)[0].name.startswith("town10-dusk-seed5."))

    def test_the_same_scenario_gives_the_same_files_wherever_it_is_stored(self):
        first = self.store.save(self.scenario())
        second = ScenarioStore(self.root / "other").save(self.scenario())
        self.assertEqual(first.relative_to(self.store.root), second.relative_to(self.root / "other"))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(len(self.store.load(first).fingerprint), 64)

    def test_scenarios_of_one_roll_share_its_forecast_and_spawns_files(self):
        for mode in (RouteMode.NAIVE, RouteMode.CAUTIOUS):
            route = Planner.route(self.a, self.b, self.graph, mode=mode, risk_scale=2)
            self.store.save(self.scenario(f"demo-{mode.value}", route))
        counts = [len(self.files(kind)) for kind in StoredKind]
        self.assertEqual(counts, [1, 1, 2, 2])
        self.assertEqual(len(self.store.scenarios()), 2)
        self.assertEqual(len(self.store.files_of(self.store.scenarios()[0])), 4)

    def test_a_missing_or_changed_part_is_refused(self):
        path = self.store.save(self.scenario())
        spawns = self.files(StoredKind.SPAWNS)[0]
        spawns.write_bytes(spawns.read_bytes() + b" ")
        with self.assertRaisesRegex(RoadGraphError, "fingerprint"):
            self.store.load(path)
        spawns.unlink()
        with self.assertRaisesRegex(RoadGraphError, "missing"):
            self.store.load(path)

    def test_the_store_of_a_manifest_is_found_from_its_path_and_a_loose_file_is_refused(self):
        path = self.store.save(self.scenario())
        self.assertEqual(ScenarioStore.of(path).root, self.store.root)
        with self.assertRaises(RoadGraphError):
            ScenarioStore.of(self.root / "scenario.json")


class ReadFile(Store):
    def test_each_kind_reads_back_as_its_entity(self):
        self.store.save(self.scenario())
        expected = {StoredKind.FORECAST: WorldRoadGraph, StoredKind.SPAWNS: WorldHazardSpawns,
                    StoredKind.ROUTE: PlannerComputedWaypoints, StoredKind.SCENARIO: ScenarioManifest}
        for kind, entity in expected.items():
            (path,) = self.store.files(kind)
            self.assertEqual(ScenarioStore.kind_of(path), kind)
            self.assertIsInstance(self.store.read_file(path), entity)

    def test_a_file_of_another_schema_version_or_with_changed_bytes_is_refused(self):
        self.store.save(self.scenario())
        (route,) = self.store.files(StoredKind.ROUTE)
        data = read_json(route)
        data["schema_version"] = CONFIG.schema_version + 1
        write_json(route, data)
        with self.assertRaisesRegex(RoadGraphError, "fingerprint"):
            self.store.read_file(route)
        renamed = route.with_name(f"other.{file_fingerprint(route)[:12]}.json.gz")
        route.rename(renamed)
        with self.assertRaisesRegex(RoadGraphError, "schema version"):
            self.store.read_file(renamed)

    def test_a_scenario_is_read_only_when_its_files_are_there(self):
        self.store.save(self.scenario())
        (manifest,) = self.store.scenarios()
        self.store.files(StoredKind.SPAWNS)[0].unlink()
        with self.assertRaisesRegex(RoadGraphError, "missing"):
            self.store.read_file(manifest)


if __name__ == "__main__":
    unittest.main()
