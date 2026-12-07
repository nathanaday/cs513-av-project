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

from otterlab import build, cli, container, drive, jobs, library, otter, report, server, settings, shard, slurm, study
from otterlab import console as lab_console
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


def write_video(path: Path) -> Path:
    """Write a file that starts like an mp4."""
    path.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"\x00" * 24)
    return path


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
            mock.patch.object(shard, "BATCHES", self.folder / ".otter" / "batches"),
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

    def test_many_scenarios_go_up_in_one_commit_with_the_library_listed_once(self):
        paths = [scenario_file(self.folder / "store", f"town10-seed{seed}", seed=seed) for seed in (1, 2, 3)]
        with mock.patch.object(self.hub, "upload_folder", wraps=self.hub.upload_folder) as upload, \
                mock.patch.object(self.hub, "list_repo_tree", wraps=self.hub.list_repo_tree) as listed:
            pushed = self.library.push_many(paths)
        self.assertEqual(upload.call_count, 1)
        self.assertEqual(upload.call_args.kwargs["commit_message"], "Add 3 scenario files")
        self.assertLessEqual(listed.call_count, 4)  # once for each kind of file
        self.assertEqual([added for _, added in pushed], [True, True, True])
        self.assertEqual(self.hub.kinds(), ["forecasts", "routes", "scenarios", "scenarios", "scenarios",
                                            "spawns", "spawns", "spawns"])
        self.hub.assert_every_file_has_its_card(self)
        with mock.patch.object(self.hub, "upload_folder") as upload:
            again = self.library.push_many(paths)
        upload.assert_not_called()
        self.assertEqual([added for _, added in again], [False, False, False])

    def test_a_refused_file_keeps_the_whole_batch_from_the_library(self):
        good = scenario_file(self.folder / "store", "town10-naive")
        bad = good.with_name("notes.000000000000.json")
        bad.write_bytes(b"not a scenario")
        with self.assertRaises(LabError):
            self.library.push_many([good, bad])
        self.assertEqual(self.hub.files, {})

    def test_the_push_command_commits_in_batches(self):
        for seed in (1, 2, 3):
            scenario_file(self.folder / "runs", f"town10-seed{seed}", seed=seed)
        quiet = Console(file=io.StringIO(), width=300)
        with mock.patch.object(self.hub, "upload_folder", wraps=self.hub.upload_folder) as upload, \
                mock.patch.object(otter.SETTINGS, "push_batch", 2), \
                mock.patch.object(otter, "console", quiet), mock.patch.object(lab_console, "console", quiet):
            self.assertEqual(otter.main(["scenario", "push"], library=self.library, runs=object()), 0)
        self.assertEqual(upload.call_count, 2)
        self.assertEqual(len([path for path in self.hub.data() if "/scenarios/" in path]), 3)
        self.assertEqual(self.library.unpushed(SCENARIO), [])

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

    def test_a_recorded_runs_videos_are_uploaded_with_it_and_pending_until_then(self):
        results = RunLibrary("team/library", self.hub)
        run = results.telemetry_path("town10.abc123abc123", "20261122T000000Z-1")
        stored_telemetry().save(run)
        self.assertEqual(results.videos(run), [])
        video = write_video(run.with_name("20261122T000000Z-1-hood.mp4"))
        display = write_video(run.with_name("20261122T000000Z-1-hood-hud.mp4"))
        self.assertEqual(results.videos(run), [video, display])
        self.assertEqual(results.pending(), [run, video, display])
        results.upload([run, video, display], "one")
        self.assertIn(f"{library.PARTITION}/telemetry/town10.abc123abc123/{video.name}", self.hub.files)
        self.assertEqual(results.pending(), [])
        self.assertEqual([entry.run_id for entry in results.runs()], ["20261122T000000Z-1"])

    def test_a_video_that_is_not_an_mp4_is_refused(self):
        results = RunLibrary("team/library", self.hub)
        run = results.telemetry_path("town10.abc123abc123", "20261122T000000Z-1")
        stored_telemetry().save(run)
        video = run.with_name("20261122T000000Z-1-hood.mp4")
        video.write_bytes(b"an interrupted encoding")
        with self.assertRaises(LabError):
            results.upload([run, video], "one")
        self.assertEqual(self.hub.files, {})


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

    def test_the_lab_remembers_whether_the_server_renders(self):
        self.assertFalse(server.renders())
        server.remember("41")
        self.assertFalse(server.renders())
        server.remember("42", render=True)
        self.assertEqual(server.last_job_id(), "42")
        self.assertTrue(server.renders())
        server.POINTER.write_text('{"job_id": "40"}\n', encoding="utf-8")  # written before servers could render
        self.assertFalse(server.renders())

    def test_a_second_server_start_cannot_turn_rendering_on(self):
        running = slurm.Job("41", "RUNNING", "a01", "None", "0:30", "1:59:30")
        server.remember("41")
        with mock.patch.object(slurm, "require"), mock.patch.object(slurm, "find", return_value=running), \
                mock.patch.object(slurm, "submit") as submit:
            with self.assertRaises(LabError) as raised:
                cli.carla_server.__wrapped__(["--render"])
        self.assertIn("does not render", str(raised.exception))
        submit.assert_not_called()

    def test_a_rendering_server_is_queued_and_remembered_as_one(self):
        ready = server.ServerStatus(server.READY, "a01", 2370)
        running = slurm.Job("52", "RUNNING", "a01", "None", "0:30", "1:59:30")
        quiet = Console(file=io.StringIO())
        with mock.patch.object(slurm, "require"), mock.patch.object(container, "prepare_storage"), \
                mock.patch.object(slurm, "find", side_effect=[None, running]), \
                mock.patch.object(slurm, "submit", return_value="52") as submit, \
                mock.patch.object(server, "wait_until_ready", return_value=ready), \
                mock.patch.object(cli, "console", quiet), mock.patch.object(lab_console, "console", quiet):
            server.remember("41")
            self.assertEqual(cli.carla_server.__wrapped__(["--render", "--time", "1:00:00"]), 0)
        submit.assert_called_once_with("otter-carla", "server", ["serve", "--render"], time="1:00:00")
        self.assertEqual(server.last_job_id(), "52")
        self.assertTrue(server.renders())

    def test_a_recorded_drive_is_refused_on_a_server_that_does_not_render(self):
        running = slurm.Job("41", "RUNNING", "a01", "None", "0:30", "1:59:30")
        server.remember("41")
        with mock.patch.object(slurm, "require"), mock.patch.object(slurm, "find", return_value=running), \
                mock.patch.object(drive, "submit") as submit:
            with self.assertRaises(LabError) as raised:
                cli.otter_drive.__wrapped__(["town10-naive", "--record"])
        self.assertIn("does not render", str(raised.exception))
        self.assertIn("carla-server --render", raised.exception.hint)
        submit.assert_not_called()

    def test_a_failed_server_says_why(self):
        server.write_status("41", server.ServerStatus(server.FAILED, "a01", detail="CARLA exited with status 1."))
        running = slurm.Job("41", "RUNNING", "a01", "None", "0:30", "1:59:30")
        with mock.patch.object(slurm, "find", return_value=running):
            with self.assertRaises(LabError) as raised:
                server.wait_until_ready("41")
        self.assertIn("CARLA exited", str(raised.exception))


class PinnedStudy(Lab):
    """The study pinned to scenario files, and drives queued from the pin."""

    def setUp(self):
        super().setUp()
        self.quiet = Console(file=io.StringIO(), width=300)
        patches = [
            mock.patch.object(study, "LOCK", self.folder / "study.lock"),
            mock.patch.object(settings, "RUNS", self.folder / "made"),
            mock.patch.object(study, "names", return_value=["night-runners"]),
            mock.patch.object(study, "seeds", return_value=[1, 2]),
            mock.patch.object(library, "HfApi", return_value=self.hub),
            mock.patch.object(cli, "Library", return_value=self.library),
            mock.patch.object(cli, "console", self.quiet),
            mock.patch.object(otter, "console", self.quiet),
            mock.patch.object(lab_console, "console", self.quiet),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def lock(self) -> list[str]:
        """Pin the study, which here is one scenario on two seeds, and return the labels."""
        self.assertEqual(otter.main(["study", "lock"], library=self.library, runs=object()), 0)
        return study.locked()

    def queue(self, *arguments: str) -> list[str]:
        """Run `otter-drive` on a live server and return the labels it queued."""
        running = slurm.Job("41", "RUNNING", "a01", "None", "0:30", "1:59:30")
        server.remember("41")
        with mock.patch.object(slurm, "require"), mock.patch.object(slurm, "find", return_value=running), \
                mock.patch.object(drive, "submit", side_effect=range(100, 200)) as submit:
            cli.otter_drive.__wrapped__(list(arguments))
        return [call.args[1] for call in submit.call_args_list]

    def test_the_lock_names_each_scenario_file_the_study_makes(self):
        labels = self.lock()
        self.assertEqual(len(labels), 4)
        self.assertTrue(all(label.startswith("town01-night-runners-seed") for label in labels))
        made = sorted(path.name.removesuffix(".json") for path in (self.folder / "made").glob("v1/scenarios/*.json"))
        self.assertEqual(labels, made)
        self.assertTrue(study.LOCK.read_text().startswith("#"))

    def test_a_study_that_was_never_pinned_says_how_to_pin_it(self):
        with self.assertRaises(LabError) as raised:
            self.queue("--study")
        self.assertIn("study lock", raised.exception.hint)

    def test_the_study_is_not_driven_until_the_library_has_its_files(self):
        self.lock()
        with self.assertRaises(LabError) as raised:
            self.queue("--study")
        self.assertIn("lacks 4 of the 4", str(raised.exception))
        self.assertIn("scenario push", raised.exception.hint)

    def test_the_pinned_files_are_queued_and_those_with_a_run_can_be_left_out(self):
        labels = self.lock()
        for manifest in sorted((self.folder / "made").glob("v1/scenarios/*.json")):
            self.library.push(manifest)
        self.assertEqual(self.queue("--study"), labels)
        self.assertEqual(self.queue("--study", "night-runners", "--new"), labels)
        with self.assertRaises(LabError):
            self.queue("--study", "sunny-mars")
        results = RunLibrary("team/library", self.hub)
        here = results.telemetry_path(labels[0], "20261122T000000Z-1")
        there = results.telemetry_path(labels[1], "20261122T000000Z-2")
        for run in (here, there):
            run.parent.mkdir(parents=True, exist_ok=True)
            run.write_bytes(b"a run")
        self.hub.files[there.relative_to(self.folder / "runs").as_posix()] = b"a run"
        there.unlink()
        self.assertEqual(self.queue("--study", "--new"), labels[2:])


    def queue_shards(self, *arguments: str, image: bool = True) -> tuple[shard.Batch | None, mock.Mock]:
        """Run `otter-drive --shards` with no server, and return the batch it saved and the stand-in for sbatch."""
        fetched = self.folder / "toolchain.sif"
        if image:
            fetched.touch()
        with mock.patch.object(slurm, "require"), mock.patch.object(slurm, "find", return_value=None), \
                mock.patch.object(container, "prepare_storage"), \
                mock.patch.object(container, "image_path", return_value=fetched), \
                mock.patch.object(slurm, "submit", return_value="900") as submit:
            try:
                cli.otter_drive.__wrapped__(list(arguments) + ["--shards"])
            finally:
                fetched.unlink(missing_ok=True)
        saved = sorted(shard.BATCHES.glob("*.json"))
        return (shard.Batch.load(saved[-1].stem) if saved else None), submit

    def push_study(self) -> list[str]:
        labels = self.lock()
        for manifest in sorted((self.folder / "made").glob("v1/scenarios/*.json")):
            self.library.push(manifest)
        return labels

    def test_shards_are_queued_as_one_array_without_a_server(self):
        labels = self.push_study()
        batch, submit = self.queue_shards("--study", "--shard-size", "3", "--parallel", "5", "--time", "0:40:00")
        self.assertEqual([[label for label, _ in scenarios] for scenarios in batch.shards], [labels[:3], labels[3:]])
        self.assertTrue(all(Path(file).is_file() for scenarios in batch.shards for _, file in scenarios))
        submit.assert_called_once_with(f"otter-shards-{batch.name}", "shard", ["shard", batch.name],
                                       time="0:40:00", array="1-2%5")
        self.assertIn("2 shards as job 900, 2 at a time", self.quiet.file.getvalue())

    def test_a_trial_shard_takes_the_first_scenarios_and_may_fetch_the_image(self):
        labels = self.push_study()
        with self.assertRaises(LabError) as raised:
            self.queue_shards("--study", "--shard-size", "2", image=False)
        self.assertIn("--limit", raised.exception.hint)
        self.assertEqual(list(shard.BATCHES.glob("*.json")), [])
        batch, submit = self.queue_shards("--study", "--limit", "2", "--record", "--hud", image=False)
        self.assertEqual([[label for label, _ in scenarios] for scenarios in batch.shards], [labels[:2]])
        self.assertTrue(batch.record and batch.hud)
        self.assertEqual(submit.call_args.kwargs["array"], f"1-1%{SETTINGS.shards.parallel}")

    def test_shard_options_need_shards(self):
        with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            cli.otter_drive.__wrapped__(["--study", "--parallel", "4"])
        with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            cli.otter_drive.__wrapped__(["--study", "--shards", "--shard-size", "0"])


class ShardJob(Lab):
    """The body of a shard job, with stand-ins for CARLA, Apptainer and the hub."""

    def setUp(self):
        super().setUp()
        self.started = []
        self.commands = []
        self.fail = set()
        self.exited = False
        self.batch = shard.Batch("20261207T000000Z", [
            [(f"town10-seed{seed}.abc123abc123", f"/x/seed{seed}.json") for seed in (1, 2, 3, 4, 5)],
            [("town10-seed6.abc123abc123", "/x/seed6.json")],
        ])
        self.batch.save()

    def pyotter(self, command):
        self.commands.append(command)
        output = Path(command[command.index("--output") + 1])
        if any(name in command[command.index("drive") + 1] for name in self.fail):
            return SimpleNamespace(returncode=1)
        stored_telemetry().save(output)
        return SimpleNamespace(returncode=0)

    def carla(self, command, start_new_session):
        process = mock.Mock(pid=len(self.started) + 1, returncode=1 if self.exited else None)
        process.poll.return_value = process.returncode
        self.started.append((process, command))
        return process

    def run_shard(self, number: int | None = 1, upload_error: Exception | None = None) -> tuple[int, str]:
        """Run the job, and return its status and what it printed. Each drive's run id is its number."""
        printed = io.StringIO()
        runs = (f"20261207T0000{count:02d}Z-900" for count in range(1, 50))
        patches = [
            mock.patch.object(container, "image_path", return_value=Path(__file__)),
            mock.patch.object(container, "ensure_image", return_value=Path(__file__)),
            mock.patch.object(server, "free_port", side_effect=lambda first_attempt: 2370 + 10 * first_attempt),
            mock.patch.object(server, "await_answer"),
            mock.patch.object(server, "stop"),
            mock.patch.object(shard.subprocess, "Popen", side_effect=self.carla),
            mock.patch.object(shard.signal, "signal"),
            mock.patch.object(shard.time, "sleep"),
            mock.patch.object(drive, "run_id", side_effect=lambda: next(runs)),
            mock.patch.object(drive.subprocess, "run", side_effect=self.pyotter),
            mock.patch.object(drive, "drawn_cards", return_value=[]),
            mock.patch.object(library, "HfApi", return_value=self.hub),
            mock.patch("builtins.print", side_effect=lambda *words, **options: printed.write(" ".join(words) + "\n")),
        ]
        if upload_error is not None:
            patches.append(mock.patch.object(self.hub, "upload_folder", side_effect=upload_error))
        for patch in patches:
            patch.start()
        try:
            status = shard.run(self.batch.name, number)
        finally:
            for patch in reversed(patches):
                patch.stop()
        return status, printed.getvalue()

    def uploaded_runs(self) -> list[str]:
        return sorted(path.split("/")[2] for path in self.hub.files if path.endswith("-telemetry.json.gz"))

    def test_a_shard_drives_its_scenarios_on_its_own_server_and_uploads_them_in_few_commits(self):
        with mock.patch.object(self.hub, "upload_folder", wraps=self.hub.upload_folder) as upload:
            status, printed = self.run_shard()
        self.assertEqual(status, 0)
        self.assertEqual(len(self.started), 1)
        self.assertIn("-carla-rpc-port=2380", self.started[0][1])
        self.assertIn("-nullrhi", self.started[0][1])
        for command in self.commands:
            self.assertEqual(command[command.index("--port") + 1], "2380")
            self.assertEqual(command[command.index("--traffic-manager-port") + 1],
                             str(2380 + SETTINGS.carla.traffic_manager_offset))
        self.assertEqual(self.uploaded_runs(), [f"town10-seed{seed}.abc123abc123" for seed in (1, 2, 3, 4, 5)])
        self.assertEqual([len(call.kwargs["allow_patterns"]) for call in upload.call_args_list], [8, 2])
        self.assertIn("shard 1 done: 5 driven, 0 failed, 0 not tried, 0 runs not uploaded", printed)

    def test_the_array_task_says_which_shard(self):
        with mock.patch.dict(os.environ, {"SLURM_ARRAY_TASK_ID": "2"}):
            status, printed = self.run_shard(number=None)
        self.assertEqual(status, 0)
        self.assertEqual(self.uploaded_runs(), ["town10-seed6.abc123abc123"])
        self.assertIn("shard 2 of 2", printed)
        self.assertEqual(self.run_shard(number=3)[0], 1)

    def test_a_failed_drive_gets_the_next_scenario_a_fresh_server(self):
        self.fail = {"seed2"}
        status, printed = self.run_shard()
        self.assertEqual(status, 1)
        self.assertEqual(len(self.started), 2)
        self.assertEqual(self.uploaded_runs(), [f"town10-seed{seed}.abc123abc123" for seed in (1, 3, 4, 5)])
        self.assertIn("4 driven, 1 failed, 0 not tried", printed)
        self.assertIn("failed: town10-seed2.abc123abc123", printed)

    def test_a_shard_whose_server_is_gone_for_good_stops(self):
        self.fail = {"seed1", "seed2", "seed3", "seed4"}
        self.exited = True
        status, printed = self.run_shard()
        self.assertEqual(status, 1)
        self.assertEqual(len(self.started), 1 + SETTINGS.shards.restarts)
        self.assertIn(f"0 driven, {SETTINGS.shards.restarts + 1} failed, {4 - SETTINGS.shards.restarts} not tried", printed)
        self.assertEqual(self.uploaded_runs(), [])

    def test_runs_a_shard_cannot_upload_stay_for_a_later_push(self):
        status, printed = self.run_shard(upload_error=OSError("no route to host"))
        self.assertEqual(status, shard.UPLOAD_FAILED)
        self.assertEqual(self.hub.files, {})
        self.assertIn("5 driven, 0 failed, 0 not tried, 5 runs not uploaded", printed)
        self.assertIn("otter run push", printed)
        waiting = RunLibrary("team/library", self.hub).pending()
        self.assertEqual(len([path for path in waiting if path.name.endswith("-telemetry.json.gz")]), 5)


class DriveJob(Lab):
    """The body of a drive job, with stand-ins for the server, Apptainer and the hub."""

    def run_job(self, **options) -> tuple[int, list[str]]:
        """Run the job. The stand-in for pyotter writes telemetry, and a video when asked to record."""
        seen = []

        def pyotter(command):
            seen.extend(command)
            output = Path(command[command.index("--output") + 1])
            stored_telemetry().save(output)
            if "--record" in command:
                write_video(output.with_name(output.name.removesuffix("-telemetry.json.gz") + "-hood.mp4"))
            return SimpleNamespace(returncode=0)

        ready = server.ServerStatus(server.READY, "a01", 2370)
        with mock.patch.object(server, "wait_until_ready", return_value=ready), \
                mock.patch.object(drive.subprocess, "run", side_effect=pyotter), \
                mock.patch.object(drive, "drawn_cards", return_value=[]), \
                mock.patch.object(library, "HfApi", return_value=self.hub), \
                mock.patch("builtins.print"):
            status = drive.drive(Path("/x/scenario.json"), "town10.abc123abc123", "41", **options)
        return status, seen

    def test_a_recorded_drive_uploads_its_video_with_its_telemetry(self):
        status, command = self.run_job(record=True)
        self.assertEqual(status, 0)
        self.assertIn("--record", command)
        self.assertNotIn("--hud", command)
        self.assertEqual(sorted(path.rpartition("-")[2] for path in self.hub.files),
                         ["evaluation.json", "hood.mp4", "telemetry.json.gz"])

    def test_an_unrecorded_drive_asks_for_no_camera(self):
        status, command = self.run_job()
        self.assertEqual(status, 0)
        self.assertNotIn("--record", command)
        self.assertEqual(sorted(path.rpartition("-")[2] for path in self.hub.files),
                         ["evaluation.json", "telemetry.json.gz"])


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

    def test_a_recorded_drive_asks_for_its_own_resources_and_passes_the_flags_on(self):
        done = SimpleNamespace(returncode=0, stdout="78\n", stderr="")
        with mock.patch.object(slurm.subprocess, "run", return_value=done) as run, \
                mock.patch.object(slurm, "LOGS", Path(tempfile.gettempdir()) / "otter-test-logs"):
            drive.submit(Path("/x/scenario.json.gz"), "town10.abc123abc123", "41", record=True, hud=True)
        command = run.call_args.args[0]
        self.assertIn(f"--time={SETTINGS.slurm.record.time}", command)
        self.assertIn(f"--cpus-per-task={SETTINGS.slurm.record.cpus}", command)
        self.assertIn("--job-name=otter-drive-41", command)
        self.assertEqual(command[-6:], ["drive", "/x/scenario.json.gz", "town10.abc123abc123", "41", "--record", "--hud"])

    def test_a_shard_array_names_its_tasks_and_their_logs(self):
        done = SimpleNamespace(returncode=0, stdout="900\n", stderr="")
        batch = shard.Batch("20261207T000000Z", [[("a.abc123abc123", "/x/a.json")]] * 16)
        with mock.patch.object(slurm.subprocess, "run", return_value=done) as run, \
                mock.patch.object(slurm, "LOGS", Path(tempfile.gettempdir()) / "otter-test-logs"):
            self.assertEqual(shard.submit(batch, 10), "900")
        command = run.call_args.args[0]
        self.assertIn("--array=1-16%10", command)
        self.assertIn("--job-name=otter-shards-20261207T000000Z", command)
        self.assertIn(f"--partition={SETTINGS.slurm.shard.partition}", command)
        self.assertIn(f"--time={SETTINGS.slurm.shard.time}", command)
        self.assertIn("--gres=gpu:1", command)
        self.assertTrue(any(word.endswith("%A_%a.log") for word in command))
        self.assertEqual(command[-2:], ["shard", "20261207T000000Z"])

    def test_jobs_that_start_together_try_different_ports_first(self):
        settings = SETTINGS.carla
        with mock.patch.object(server, "_is_free", return_value=True):
            self.assertEqual(server.free_port(), settings.port)
            self.assertEqual(server.free_port(first_attempt=3), settings.port + 3 * settings.port_step)
            self.assertEqual(server.free_port(first_attempt=settings.port_attempts), settings.port)
        taken = {settings.port + settings.traffic_manager_offset}
        with mock.patch.object(server, "_is_free", side_effect=lambda port: port not in taken):
            self.assertEqual(server.free_port(), settings.port + settings.port_step)
        with mock.patch.object(server, "_is_free", return_value=False), self.assertRaises(LabError):
            server.free_port()

    def test_a_job_reads_what_it_was_submitted_with(self):
        with mock.patch.object(server, "serve", return_value=0) as serve:
            jobs.main(["serve"])
            jobs.main(["serve", "--render"])
        self.assertEqual([call.args for call in serve.call_args_list], [(False,), (True,)])
        with mock.patch.object(drive, "drive", return_value=0) as driven:
            jobs.main(["drive", "/x/scenario.json", "town10.abc123abc123", "41"])
            jobs.main(["drive", "/x/scenario.json", "town10.abc123abc123", "41", "--record", "--hud"])
        self.assertEqual([call.args for call in driven.call_args_list], [
            (Path("/x/scenario.json"), "town10.abc123abc123", "41", False, False),
            (Path("/x/scenario.json"), "town10.abc123abc123", "41", True, True),
        ])
        with mock.patch.object(shard, "run", return_value=0) as sharded:
            jobs.main(["shard", "20261207T000000Z"])
            jobs.main(["shard", "20261207T000000Z", "--number", "4"])
        self.assertEqual([call.args for call in sharded.call_args_list],
                         [("20261207T000000Z", None), ("20261207T000000Z", 4)])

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
        self.assertIn("-nullrhi", game)
        self.assertEqual(game[-1], "-carla-rpc-port=2010")
        rendering = container.server_command(image, 2010, render=True)
        self.assertIn("--nv", rendering)
        self.assertNotIn("-nullrhi", rendering)
        self.assertEqual(rendering[-1], "-carla-rpc-port=2010")
        with mock.patch.dict(os.environ, {"OTTER_HOME": "/somewhere"}):
            self.assertEqual(container.image_path(), Path("/somewhere/images/carla-toolchain-0.9.16-2.sif"))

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
