import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pyotter import Driver, Planner, World
from pyotter.core import WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver import ScenarioStore, StoredKind

from rich.console import Console

from otterlab import build, container, drive, library, report, server, slurm
from otterlab.console import LabError
from otterlab.library import Entry, Library, RunLibrary
from otterlab.settings import REPO, SETTINGS
from pyotter.modules.driver.tests.test_driver import telemetry

SCENARIO = StoredKind.SCENARIO


def stored_telemetry(samples=3):
    record = telemetry(samples=samples)
    record.scenario_fingerprint = "abc123abc123" + "0" * 52
    record.scenario_inputs = {"forecast": "1" * 64, "spawns": "2" * 64, "route": "3" * 64}
    return record


def scenario_file(folder: Path, name: str, seed: int = 5) -> Path:
    """Store a scenario in a store at `folder` and return its manifest."""
    hazards, graph = WorldHazardLibrary(), WorldRoadGraph.from_template("town10")
    graph.set_condition(hazards.wet_road, probability=1.0, severity=0.8)
    route = Planner.route(graph.spawn_points[18], graph.spawn_points[127], graph)
    spawns = World.roll_hazards(graph, hazards, seed=seed, duration_s=120)
    return ScenarioStore(folder).save(Driver.scenario(graph, spawns, route, name=name))


def download_from(hub):
    """A stand-in for `hf_hub_download` that reads the fake hub."""

    def download(repo, path_in_repo, repo_type, local_dir):
        target = Path(local_dir) / path_in_repo
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(hub.files[path_in_repo])

    return download


class FakeHub:
    """A dataset held in memory, answering the calls the libraries make."""

    def __init__(self):
        self.files: dict[str, bytes] = {}

    def data(self) -> list[str]:
        """The paths of the files that are not cards."""
        return sorted(path for path in self.files if not path.endswith(".png"))

    def cards(self) -> list[str]:
        """The paths of the cards."""
        return sorted(path for path in self.files if path.endswith(".png"))

    def kinds(self) -> list[str]:
        """The folder of each file that is not a card, as `forecasts`."""
        return sorted(path.split("/")[1] for path in self.data())

    def assert_every_file_has_its_card(self, test: unittest.TestCase) -> None:
        expected = sorted(path.removesuffix(".gz").removesuffix(".json") + ".png" for path in self.data())
        test.assertEqual(self.cards(), expected)

    def list_repo_tree(self, repo, path_in_repo=None, recursive=False, repo_type=None):
        files = []
        for path, data in sorted(self.files.items()):
            if not path.startswith(f"{path_in_repo}/"):
                continue
            if not recursive and "/" in path.removeprefix(f"{path_in_repo}/"):
                continue
            files.append(SimpleNamespace(path=path, size=len(data), lfs=None))
        return files

    def upload_file(self, path_or_fileobj, path_in_repo, repo_id, repo_type, commit_message):
        self.files[path_in_repo] = Path(path_or_fileobj).read_bytes()

    def upload_folder(self, repo_id, repo_type, folder_path, allow_patterns, commit_message):
        for pattern in allow_patterns:
            self.files[pattern] = (Path(folder_path) / pattern).read_bytes()
        return SimpleNamespace(commit_url=f"https://example.test/{repo_id}/commit/1")


class Lab(unittest.TestCase):
    """Each test gets an empty `runs/` and `.otter/` of its own."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.hub = FakeHub()
        patches = [
            mock.patch.object(library, "RUNS", self.folder / "runs"),
            mock.patch.object(server, "STATE", self.folder / ".otter"),
            mock.patch.object(server, "POINTER", self.folder / ".otter" / "server.json"),
            mock.patch.object(library, "hf_hub_download", side_effect=download_from(self.hub)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.library = Library("team/library", self.hub)

    def text(self, table):
        console = Console(width=300, record=True, file=io.StringIO())
        console.print(table)
        return console.export_text()


class Scenarios(Lab):
    def test_a_pushed_scenario_is_kept_with_the_files_it_names(self):
        path = scenario_file(self.folder / "store", "Town10 Naive")
        entry, added = self.library.push(path)
        fingerprint = ScenarioStore.of(path).load(path).fingerprint
        self.assertTrue(added)
        self.assertEqual((entry.name, entry.short), ("town10-naive", fingerprint[:12]))
        self.assertEqual(self.hub.kinds(), ["forecasts", "routes", "scenarios", "spawns"])
        self.hub.assert_every_file_has_its_card(self)
        self.assertIn(f"{library.PARTITION}/scenarios/town10-naive.{fingerprint[:12]}.json", self.hub.files)
        self.assertEqual(self.library.entries(SCENARIO), [Entry(SCENARIO, "town10-naive", fingerprint[:12], "", path.stat().st_size)])
        self.assertTrue(entry.local.is_file())

    def test_a_file_already_in_the_library_is_not_uploaded_again(self):
        self.library.push(scenario_file(self.folder / "store", "first"))
        before = dict(self.hub.files)
        entry, added = self.library.push(scenario_file(self.folder / "store", "first"))
        self.assertFalse(added)
        self.assertEqual(entry.name, "first")
        self.assertEqual(self.hub.files, before)

    def test_two_scenarios_of_one_roll_share_its_files_in_the_library(self):
        self.library.push(scenario_file(self.folder / "store", "first"))
        self.library.push(scenario_file(self.folder / "store", "second"))
        self.assertEqual(self.hub.kinds(), ["forecasts", "routes", "scenarios", "scenarios", "spawns"])
        self.hub.assert_every_file_has_its_card(self)

    def test_a_scenario_is_found_by_name_label_fingerprint_prefix_or_part_of_its_name(self):
        entry, _ = self.library.push(scenario_file(self.folder, "town10-naive"))
        for reference in ("town10-naive", entry.label, entry.short, entry.short[:4], entry.short.upper(), "naive"):
            self.assertEqual(self.library.resolve(SCENARIO, reference).label, entry.label)
        with self.assertRaises(LabError):
            self.library.resolve(SCENARIO, "cautious")
        self.library.push(scenario_file(self.folder, "town10-naive-again", seed=2))
        with self.assertRaises(LabError):
            self.library.resolve(SCENARIO, "naive")

    def test_a_name_shared_by_two_scenarios_must_be_told_apart_by_fingerprint(self):
        first, _ = self.library.push(scenario_file(self.folder / "a", "town10", seed=1))
        second, _ = self.library.push(scenario_file(self.folder / "b", "town10", seed=2))
        with self.assertRaises(LabError) as raised:
            self.library.resolve(SCENARIO, "town10")
        self.assertIn(first.label, str(raised.exception))
        self.assertEqual(self.library.resolve(SCENARIO, second.short).label, second.label)

    def test_a_file_that_is_not_a_stored_scenario_is_refused(self):
        path = self.folder / "notes.json"
        path.write_bytes(b"not a scenario")
        with self.assertRaises(LabError):
            self.library.push(path)
        self.assertEqual(self.hub.files, {})

    def test_a_scenario_of_another_schema_version_is_refused(self):
        path = scenario_file(self.folder, "town10-naive")
        with mock.patch.object(CONFIG, "schema_version", CONFIG.schema_version + 1):
            with self.assertRaises(LabError) as raised:
                self.library.push(path)
        self.assertIn("schema version", str(raised.exception))
        self.assertEqual(self.hub.files, {})

    def test_fetch_uses_the_local_copy_and_refuses_one_with_other_bytes(self):
        entry, _ = self.library.push(scenario_file(self.folder / "store", "town10-naive"))
        self.assertEqual(self.library.pull(entry), entry.local)
        entry.local.write_bytes(b"changed")
        with mock.patch.object(library, "hf_hub_download") as download:
            with self.assertRaises(LabError):
                self.library.pull(entry)
        download.assert_called_once()

    def test_fetch_downloads_the_files_a_scenario_names(self):
        entry, _ = self.library.push(scenario_file(self.folder / "store", "town10-naive"))
        for path in list((self.folder / "runs").rglob("*.json*")):
            path.unlink()
        with mock.patch.object(library, "hf_hub_download", side_effect=download_from(self.hub)) as download:
            manifest = self.library.pull(entry)
        self.assertEqual(download.call_count, 8)  # four files and their four cards
        self.assertEqual(ScenarioStore.of(manifest).load(manifest).name, "town10-naive")


class Catalog(Lab):
    def setUp(self):
        super().setUp()
        for built in build.build(["drizzle"], [1], self.folder / "set"):
            self.library.push(built.path)
        self.library.push(scenario_file(self.folder / "store", "town10-wet-seed5-risk-aware"))

    def test_the_catalog_downloads_every_file_and_groups_it_by_forecast(self):
        for path in list((self.folder / "runs").rglob("*.json*")):
            path.unlink()
        with mock.patch.object(library, "hf_hub_download", side_effect=download_from(self.hub)):
            catalog = self.library.catalog()
        self.assertEqual([forecast.name for forecast in catalog.forecasts], ["drizzle", "town10-wet"])
        self.assertEqual(len(list((self.folder / "runs").rglob("*.json*"))), len(self.hub.data()))
        self.assertEqual(len(list((self.folder / "runs").rglob("*.png"))), len(self.hub.cards()))
        self.assertEqual(catalog.named_files(), {"drizzle": 3})

    def test_the_tables_name_each_forecast_file_and_driver(self):
        catalog = self.library.catalog()
        recipes = self.text(report.recipe_table(catalog))
        drizzle_row = next(line for line in recipes.splitlines() if line.startswith("drizzle"))
        self.assertTrue(drizzle_row.rstrip().endswith("3"))
        self.assertIn("custom", self.text(report.forecast_table(catalog)))
        files = self.text(report.file_table(catalog))
        for scenario in catalog.files:
            self.assertIn(report.label(scenario), files)
        roll = catalog.forecast("drizzle").roll(1)
        drivers = self.text(report.roll_table(roll))
        self.assertEqual([line.split()[0] for line in drivers.splitlines()[1:4]], ["risk-aware", "naive", "cautious"])


class Build(Lab):
    def test_each_forecast_and_seed_gives_one_scenario_per_route_mode_sharing_its_hazards(self):
        built = build.build(["clear-noon", "foggy-night"], [1, 2], self.folder / "set")
        self.assertEqual(len(built), 12)
        self.assertTrue(built[0].path.name.startswith("town10-clear-noon-seed1-risk-aware."))
        store = ScenarioStore(self.folder / "set")
        first = [store.load(item.path) for item in built[:3]]
        self.assertEqual({scenario.inputs["spawns"] for scenario in first}, {first[0].inputs["spawns"]})
        self.assertEqual({scenario.route.mode for scenario in first}, {item.mode for item in built})
        spawns = self.folder / "set" / library.PARTITION / "spawns"
        self.assertEqual(len(list(spawns.glob("*.json.gz"))), 4)
        self.assertEqual(len(list(spawns.glob("*.png"))), 4)

    def test_the_same_forecast_and_seed_give_the_same_bytes(self):
        once = build.build(["drizzle"], [3], self.folder / "a")
        again = build.build(["drizzle"], [3], self.folder / "b")
        self.assertEqual([item.fingerprint for item in once], [item.fingerprint for item in again])

    def test_a_hazards_weight_reaches_the_planner_only_on_a_forecast_that_has_the_hazard(self):
        clear = build.plan(build.forecast_graph("clear-noon"), "risk-aware")
        self.assertEqual(clear.config.weights, {"pedestrian": 20.0})
        commute = build.plan(build.forecast_graph("morning-commute"), "risk-aware")
        self.assertEqual(set(commute.config.weights), {"pedestrian", "red_light_runner"})

    def test_a_forecast_with_traffic_lights_is_rolled_for_longer(self):
        self.assertEqual(build.roll(build.forecast_graph("clear-noon"), 1).duration_s, 150.0)
        spawns = build.roll(build.forecast_graph("morning-commute"), 1)
        self.assertEqual(spawns.duration_s, 300.0)
        self.assertGreater(len(spawns.traffic), 10)

    def test_a_traffic_forecast_makes_scenarios_whose_facts_name_the_traffic(self):
        built = build.build(["morning-commute"], [1], self.folder / "set")
        self.assertEqual(len(built), 3)
        scenario = ScenarioStore(self.folder / "set").load(built[0].path)
        forecast = self.text(report.forecast_facts(scenario.graph))
        self.assertIn("traffic lights in force", forecast)
        self.assertIn("red_light_runner on 56 of", forecast)
        rolled = self.text(report.spawns_facts(scenario.spawns, "morning-commute"))
        self.assertIn(f"{len(scenario.spawns.traffic)} cars", rolled)
        self.assertIn("pedestrians", rolled)
        self.assertIn("morning-commute", self.text(report.recipe_table()))

    def test_unknown_forecasts_and_repeated_seeds_are_refused(self):
        with self.assertRaises(LabError):
            build.build(["sunny-mars"], [1], self.folder)
        with self.assertRaises(LabError):
            build.build(["clear-noon"], [1, 1], self.folder)


class Results(Lab):
    def test_only_results_the_library_lacks_are_pending(self):
        results = RunLibrary("team/library", self.hub)
        first = results.telemetry_path("town10.abc123abc123", "20261122T000000Z-1")
        second = results.telemetry_path("town10.abc123abc123", "20261122T000000Z-2")
        for path in (first, second):
            stored_telemetry().save(path)
        address = results.upload([first], "one")
        self.assertIn("team/library", address)
        self.assertEqual(list(self.hub.files), [f"{library.PARTITION}/telemetry/town10.abc123abc123/{first.name}"])
        self.assertEqual(results.pending(), [second])
        runs = results.runs("town10")
        self.assertEqual([(run.scenario, run.run_id) for run in runs], [("town10.abc123abc123", "20261122T000000Z-1")])
        self.assertEqual(results.runs("other"), [])


class Server(Lab):
    def test_the_job_reports_its_phases_and_slurm_says_whether_it_lives(self):
        self.assertEqual(server.last_job_id(), "")
        server.remember("41")
        self.assertEqual(server.read_status("41"), server.ServerStatus())
        server.write_status("41", server.ServerStatus(server.READY, "a01", 2010))
        waiting = slurm.Job("41", "PENDING", "", "Priority", "0:00", "2:00:00")
        running = slurm.Job("41", "RUNNING", "a01", "None", "0:30", "1:59:30")
        self.assertIn("Priority", server.describe(waiting, server.ServerStatus()))
        self.assertIn("a01:2010", server.describe(running, server.read_status("41")))
        with mock.patch.object(slurm, "find", return_value=running):
            self.assertEqual(server.live_job(), running)
            self.assertEqual(server.wait_until_ready("41").port, 2010)
        with mock.patch.object(slurm, "find", return_value=None):
            self.assertIsNone(server.live_job())
            with self.assertRaises(LabError):
                server.wait_until_ready("41")

    def test_a_failed_server_says_why(self):
        server.write_status("41", server.ServerStatus(server.FAILED, "a01", detail="CARLA exited with status 1."))
        running = slurm.Job("41", "RUNNING", "a01", "None", "0:30", "1:59:30")
        with mock.patch.object(slurm, "find", return_value=running):
            with self.assertRaises(LabError) as raised:
                server.wait_until_ready("41")
        self.assertIn("CARLA exited", str(raised.exception))


class Jobs(unittest.TestCase):
    def test_a_drive_waits_for_the_server_and_for_the_drives_before_it(self):
        done = SimpleNamespace(returncode=0, stdout="77;discovery\n", stderr="")
        with mock.patch.object(slurm.subprocess, "run", return_value=done) as run, \
                mock.patch.object(slurm, "LOGS", Path(tempfile.gettempdir()) / "otter-test-logs"):
            job_id = drive.submit(Path("/x/scenario.json.gz"), "town10.abc123abc123", "41", time="0:10:00")
        command = run.call_args.args[0]
        self.assertEqual(job_id, "77")
        self.assertIn("--dependency=after:41,singleton", command)
        self.assertIn("--job-name=otter-drive-41", command)
        self.assertIn("--time=0:10:00", command)
        self.assertIn(f"--partition={SETTINGS.slurm.drive.partition}", command)
        self.assertEqual(command[-4:], ["drive", "/x/scenario.json.gz", "town10.abc123abc123", "41"])
        self.assertTrue(os.path.isabs(run.call_args.kwargs["env"]["OTTER_PYTHON"]))

    def test_a_refused_job_is_reported_with_slurms_words(self):
        done = SimpleNamespace(returncode=1, stdout="", stderr="sbatch: error: Invalid account\n")
        with mock.patch.object(slurm.subprocess, "run", return_value=done), \
                mock.patch.object(slurm, "LOGS", Path(tempfile.gettempdir()) / "otter-test-logs"):
            with self.assertRaises(LabError) as raised:
                slurm.submit("otter-carla", "server", ["serve"])
        self.assertIn("Invalid account", str(raised.exception))

    def test_commands_run_in_the_image_import_pyotter_from_this_checkout(self):
        image = Path("/images/toolchain.sif")
        client = container.pyotter_command(image, ["wait"])
        self.assertEqual(client[:3], ["apptainer", "exec", "--cleanenv"])
        self.assertIn(f"PYTHONPATH={REPO}", client)
        self.assertNotIn("--nv", client)
        self.assertEqual(client[-5:], [container.PYTHON, "-u", "-m", "pyotter", "wait"])
        game = container.server_command(image, 2010)
        self.assertIn("--nv", game)
        self.assertEqual(game[-1], "-carla-rpc-port=2010")
        with mock.patch.dict(os.environ, {"OTTER_HOME": "/somewhere"}):
            self.assertEqual(container.image_path(), Path("/somewhere/images/carla-toolchain-0.9.16-1.sif"))

    def test_the_image_is_unpacked_beside_it_and_the_build_folder_removed(self):
        seen = {}

        def pull(command, env):
            seen["build"] = Path(env["APPTAINER_TMPDIR"])
            seen["existed"] = seen["build"].is_dir()
            Path(command[3]).write_bytes(b"sif")
            return SimpleNamespace(returncode=0)

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"OTTER_HOME": folder}), \
                mock.patch.object(container.subprocess, "run", side_effect=pull):
            image = container.ensure_image()
            self.assertTrue(image.exists())
            self.assertTrue(seen["existed"])
            self.assertEqual(seen["build"].parent, image.parent)
            self.assertFalse(seen["build"].exists())

    def test_a_failed_pull_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"OTTER_HOME": folder}), \
                mock.patch.object(container.subprocess, "run", return_value=SimpleNamespace(returncode=255)):
            with self.assertRaises(LabError):
                container.ensure_image()
            self.assertEqual(list((Path(folder) / "images").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
