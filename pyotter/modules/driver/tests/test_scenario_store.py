from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from pyotter import Driver, Planner, World
from pyotter.core import DrivingSafetyReq, RoadGraphError, WorldHazardLibrary
from pyotter.core.utilities.config import CONFIG
from pyotter.core import WorldRoadGraph
from pyotter.core.utilities.json_file import file_fingerprint, read_json, write_json
from pyotter.modules.driver import DriverModel, DrivingScenarioTelemetry, ScenarioFile, ScenarioManifest, ScenarioStore, StoredKind
from pyotter.modules.driver import carla_runner
from pyotter.modules.driver.carla_runner import _ScenarioRun
from pyotter.modules.driver.traffic_actors import TrafficLights
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.world import WorldHazardProbability, WorldHazardSpawns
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

    def test_every_scenario_reader_checks_the_manifest_it_uses(self):
        path = self.store.save(self.scenario())
        data = read_json(path)
        data["name"] = "changed"
        write_json(path, data)
        for reader in (self.store.read_file, self.store.load, ScenarioManifest.load, ScenarioFile.read):
            with self.subTest(reader=reader), self.assertRaisesRegex(RoadGraphError, "fingerprint"):
                reader(path)

    def test_valid_bytes_in_another_partition_or_store_are_refused(self):
        path = self.store.save(self.scenario())
        with self.assertRaises(RoadGraphError):
            ScenarioStore(self.root / "elsewhere").read_file(path)
        misplaced = self.store.root / "v99" / "scenarios" / path.name
        misplaced.parent.mkdir(parents=True)
        path.rename(misplaced)
        with self.assertRaises(RoadGraphError):
            ScenarioStore.of(misplaced)

    def test_telemetry_names_the_manifest_and_each_input_the_runner_loaded(self):
        path = self.store.save(self.scenario())
        scenario = self.store.load(path)
        run = _ScenarioRun(MagicMock(), MagicMock(), MagicMock(), scenario, {}, print)
        output = self.root / "drive-telemetry.json.gz"
        run.telemetry.save(output)
        telemetry = DrivingScenarioTelemetry.load(output)
        manifest, forecast, spawns, route = self.store.files_of(path)
        self.assertEqual(telemetry.scenario_fingerprint, file_fingerprint(manifest))
        self.assertEqual(telemetry.scenario_inputs, {
            "forecast": file_fingerprint(forecast), "spawns": file_fingerprint(spawns), "route": file_fingerprint(route),
        })

    def test_the_lights_run_for_the_rolls_lead_before_anything_is_placed(self):
        graph = WorldRoadGraph.from_template("town10")
        World.forecast(graph, WorldHazardProbability("led", time_of_day_h=12.0, pedestrians_per_km_s=0.02, signals=True,
                                                     traffic_per_km=4.0, signal_lead_s=120.0))
        spawns = World.roll_hazards(graph, WorldHazardLibrary(), seed=4, duration_s=200.0)
        route = Planner.route(graph.spawn_points[18], graph.spawn_points[127], graph)
        scenario = Driver.scenario(graph, spawns, route, name="led")
        server = MagicMock()
        ticks_before_the_car = []
        server.try_spawn_actor.side_effect = lambda *args: ticks_before_the_car.append(server.tick.call_count) or MagicMock()
        run = _ScenarioRun(MagicMock(), MagicMock(), server, scenario, {}, print)
        ticks_before_traffic_manager = []
        lights = MagicMock()
        lights.by_lane = {sid: MagicMock() for sid in graph.signal_lanes}
        lights.run_leads = lambda *args: TrafficLights.run_leads(lights, *args)
        with patch.object(carla_runner, "TrafficLights", return_value=lights), patch.object(
                carla_runner, "TrafficActors",
                side_effect=lambda *args: ticks_before_traffic_manager.append(server.tick.call_count) or MagicMock()):
            run.set_up()
        leads = dict(spawns.signal_leads)
        self.assertEqual(set(leads), {graph.get_segment(sid).junction_id for sid in graph.signal_lanes})
        # Seeding Traffic Manager restarts the lights, so it must come before the leads.
        self.assertEqual(ticks_before_traffic_manager, [0])
        longest = max(round(lead / scenario.delta_s) for lead in leads.values())
        self.assertEqual(ticks_before_the_car[0], 1 + longest)
        for junction, lead in leads.items():
            light = lights.by_lane[graph.signal_lanes_in(junction)[0].id]
            light.reset_group.assert_called_once()

    def test_concurrent_saves_under_different_names_keep_one_copy(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            refs = list(pool.map(lambda name: self.store.save_route(self.route, name), ["a", "b", "c", "d"]))
        self.assertEqual(len(set(refs)), 1)
        self.assertEqual(len(self.store.files(StoredKind.ROUTE)), 1)

    def test_matching_hash_does_not_hide_a_wrong_version_in_a_referenced_part(self):
        path = self.store.save(self.scenario())
        manifest = read_json(path)
        (route,) = self.store.files(StoredKind.ROUTE)
        data = read_json(route)
        data["schema_version"] += 1
        write_json(route, data)
        fingerprint = file_fingerprint(route)
        name = manifest["route"]["name"]
        route.rename(route.with_name(f"{name}.{fingerprint[:12]}.json.gz"))
        manifest["route"]["fingerprint"] = fingerprint
        write_json(path, manifest)
        renamed = path.rename(path.with_name(f"demo.{file_fingerprint(path)[:12]}.json"))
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
