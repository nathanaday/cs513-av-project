"""Every kind of file goes through make, push, list, pull and show, and a bad file is refused both ways."""

import fnmatch
import io
import os
from pathlib import Path
from unittest import mock

from rich.console import Console

from pyotter.core import WorldRoadGraph
from pyotter.core.utilities.json_file import file_fingerprint, read_json, write_json
from pyotter.modules.driver import ScenarioManifest, ScenarioStore, StoredKind
from pyotter.modules.driver.tests.test_driver import telemetry
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.world import WorldHazardSpawns

from otterlab import build, library, otter, settings
from otterlab.console import LabError
from otterlab.library import Library, RunLibrary, check_file
from otterlab.tests.test_lab import FakeHub, Lab, download_from, scenario_file, stored_telemetry

ENTITIES = {
    StoredKind.FORECAST: WorldRoadGraph,
    StoredKind.SPAWNS: WorldHazardSpawns,
    StoredKind.ROUTE: PlannerComputedWaypoints,
    StoredKind.SCENARIO: ScenarioManifest,
}


def make(kind: StoredKind) -> Path:
    """One file of a kind, made the way `otter KIND make` makes it."""
    if kind == StoredKind.FORECAST:
        return build.make_forecast("drizzle")
    if kind == StoredKind.SPAWNS:
        return build.make_spawns("drizzle", 1)
    if kind == StoredKind.ROUTE:
        return build.make_route("drizzle", "naive")
    return build.build(["drizzle"], [1], modes=[build.RouteMode.NAIVE])[0].path


def snapshot_from(hub: FakeHub):
    """A stand-in for `snapshot_download` that copies the fake hub's files matching the patterns."""

    def snapshot(repo, repo_type, local_dir, allow_patterns):
        for path, data in hub.files.items():
            if any(fnmatch.fnmatch(path, pattern) for pattern in allow_patterns):
                target = Path(local_dir) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

    return snapshot


class Files(Lab):
    """`runs/` is a fresh folder, the library a fake hub, and downloads read from it."""

    def setUp(self):
        super().setUp()
        runs = self.folder / "runs"
        for patch in (mock.patch.object(settings, "RUNS", runs), mock.patch.object(otter, "RUNS", runs),
                      mock.patch.object(library, "hf_hub_download", side_effect=download_from(self.hub)),
                      mock.patch.object(library, "snapshot_download", side_effect=snapshot_from(self.hub))):
            patch.start()
            self.addCleanup(patch.stop)
        self.runs = RunLibrary("team/library", self.hub)

    def forget_local(self):
        for path in list((self.folder / "runs").rglob("*.json*")):
            path.unlink()

    def otter(self, *argv: str) -> str:
        """Run an `otter` command and return what it printed."""
        printed = Console(width=200, record=True, file=io.StringIO())
        with mock.patch.object(otter, "console", printed):
            status = otter.main(list(argv), library=self.library, runs=self.runs)
        self.assertEqual(status, 0)
        return printed.export_text()


class RoundTrip(Files):
    def test_every_kind_is_made_pushed_listed_pulled_and_read_back(self):
        for kind, entity in ENTITIES.items():
            with self.subTest(kind=kind):
                path = make(kind)
                entry, added = self.library.push(path, kind)
                self.assertTrue(added)
                self.assertEqual([listed.in_library for listed in self.library.listing(kind)], [True])
                self.forget_local()
                pulled = self.library.pull(self.library.resolve(kind, entry.short))
                self.assertEqual(file_fingerprint(pulled), entry.fingerprint)
                self.assertIsInstance(check_file(pulled, kind), entity)
                self.assertFalse(self.library.push(pulled, kind)[1])

    def test_a_scenario_brings_its_files_both_ways(self):
        self.library.push(make(StoredKind.SCENARIO), StoredKind.SCENARIO)
        self.assertEqual(self.hub.kinds(), ["forecasts", "routes", "scenarios", "spawns"])
        self.forget_local()
        self.library.pull(self.library.entries(StoredKind.SCENARIO)[0])
        for kind in StoredKind:
            self.assertEqual(len(self.library.local(kind)), 1)

    def test_only_new_files_are_waiting_to_be_pushed(self):
        first = make(StoredKind.SPAWNS)
        self.library.push(first, StoredKind.SPAWNS)
        build.make_spawns("drizzle", 2)
        self.assertEqual([entry.name for entry in self.library.unpushed(StoredKind.SPAWNS)], ["town10-drizzle-seed2"])


    def test_independent_stores_share_identical_parts_under_the_first_name(self):
        self.library.push(scenario_file(self.folder / "first", "alpha"))
        second, _ = self.library.push(scenario_file(self.folder / "second", "beta"))
        self.assertEqual(len(self.hub.data()), 5)
        self.hub.assert_every_file_has_its_card(self)
        self.forget_local()
        path = self.library.pull(second)
        self.assertEqual(ScenarioStore.of(path).load(path).name, "beta")

    def test_long_fingerprints_check_every_supplied_character(self):
        entry, _ = self.library.push(make(StoredKind.ROUTE))
        for cached in (True, False):
            if not cached:
                self.forget_local()
            self.assertEqual(self.library.resolve("route", entry.fingerprint).label, entry.label)
            wrong = entry.fingerprint[:-1] + ("0" if entry.fingerprint[-1] != "0" else "1")
            with self.assertRaisesRegex(LabError, "No route matches"):
                self.library.resolve("route", wrong)

    def test_run_filters_match_one_roll_offline_and_in_the_library(self):
        for driver in ("naive", "cautious"):
            path = self.runs.telemetry_path(f"town10-heavy-rain-seed1-{driver}.abc123abc123", "job")
            stored_telemetry().save(path)
            self.runs.upload([path], "one")
        with mock.patch.object(self.hub, "list_repo_tree", side_effect=AssertionError("offline")):
            shown = self.otter("run", "list", "heavy-rain-seed1", "--here")
        self.assertIn("cautious", shown)
        self.assertIn("naive", shown)
        self.forget_local()
        self.assertIn("2 runs", self.otter("run", "pull", "heavy-rain-seed1"))

    def test_a_second_import_cannot_overwrite_a_different_run_from_the_same_second(self):
        entry, _ = self.library.push(make(StoredKind.SCENARIO))
        source = self.folder / "drive-telemetry.json.gz"
        for samples in (3, 4):
            record = telemetry(samples=samples)
            record.scenario_fingerprint = entry.fingerprint
            record.scenario_inputs = ScenarioManifest.load(entry.local).inputs
            record.save(source)
            os.utime(source, (100, 100))
            if samples == 3:
                first, _, _, _ = self.runs.file_outside_run(source, [entry])
            else:
                with self.assertRaisesRegex(LabError, "another drive"):
                    self.runs.file_outside_run(source, [entry])
        self.assertEqual(len(library.read(first)), 3)


class Refused(Files):
    def test_a_file_of_another_schema_version_is_not_pushed(self):
        path = make(StoredKind.ROUTE)
        data = read_json(path)
        data["schema_version"] = 99
        write_json(path, data)
        renamed = path.with_name(f"town10-drizzle-naive.{file_fingerprint(path)[:12]}.json.gz")
        path.rename(renamed)
        with self.assertRaisesRegex(LabError, "schema version"):
            self.library.push(renamed, StoredKind.ROUTE)
        self.assertEqual(self.hub.files, {})

    def test_a_file_pushed_as_the_wrong_kind_is_refused(self):
        with self.assertRaisesRegex(LabError, "not a route file"):
            self.library.push(make(StoredKind.SPAWNS), StoredKind.ROUTE)

    def test_a_bad_copy_in_the_library_is_refused_on_pull(self):
        entry, _ = self.library.push(make(StoredKind.FORECAST), StoredKind.FORECAST)
        self.forget_local()
        self.hub.files[entry.path] = b"not a forecast"
        with self.assertRaises(LabError):
            self.library.pull(entry)
        self.assertFalse(entry.local.exists())

    def test_a_bad_telemetry_file_is_refused_both_ways(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "20261205T000000Z-1")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not telemetry")
        with self.assertRaises(LabError):
            self.runs.upload([path], "bad")
        self.assertEqual(self.hub.files, {})
        self.hub.files[path.relative_to(self.folder / "runs").as_posix()] = b"not telemetry"
        path.unlink()
        with self.assertRaises(LabError):
            self.runs.pull()
        self.assertFalse(path.exists())

    def test_a_library_run_must_identify_its_scenario_and_inputs(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "job")
        record = stored_telemetry()
        record.scenario_inputs = {}
        record.save(path)
        with self.assertRaisesRegex(LabError, "forecast, spawns and route"):
            self.runs.upload([path], "missing inputs")
        self.assertEqual(self.hub.files, {})

    def test_an_invalid_evaluation_cannot_replace_a_good_local_run(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "job")
        stored_telemetry().save(path)
        evaluation = self.runs.evaluate(path)
        self.runs.upload([path, evaluation], "good pair")
        saved = evaluation.read_bytes()
        remote = evaluation.relative_to(self.folder / "runs").as_posix()
        self.hub.files[remote] = b"{}"
        with self.assertRaisesRegex(LabError, "evaluation"):
            self.runs.pull()
        self.assertEqual(evaluation.read_bytes(), saved)
        evaluation.write_bytes(b"{}")
        with self.assertRaisesRegex(LabError, "evaluation"):
            self.runs.upload([evaluation], "bad sidecar")


class Commands(Files):
    def test_each_kind_answers_every_verb(self):
        for name in ("forecast", "spawns", "route", "scenario"):
            with self.subTest(kind=name):
                made = self.otter(name, "make", "drizzle", *self.options(name))
                self.assertIn("Made", made)
                self.assertIn("town10-drizzle", self.otter(name, "list"))
                self.assertIn("Added", self.otter(name, "push"))
                self.assertIn("already has every", self.otter(name, "push"))
                self.forget_local()
                self.assertIn("runs/", self.otter(name, "pull", "drizzle"))
                self.assertIn("file", self.otter(name, "show", "drizzle"))

    def test_runs_answer_every_verb(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "20261205T000000Z-1")
        stored_telemetry().save(path)
        self.assertIn("20261205T000000Z-1", self.otter("run", "list", "--here"))
        self.assertIn("Uploaded 2 files", self.otter("run", "push"))  # the telemetry and its card
        path.unlink()
        self.assertIn("1 run ", self.otter("run", "pull"))
        self.assertIn("arrived", self.otter("run", "show", "20261205"))

    def test_with_no_arguments_it_says_what_each_kind_is(self):
        printed = Console(width=200, record=True, file=io.StringIO())
        with mock.patch.object(otter, "console", printed):
            otter.main([])
        text = printed.export_text()
        for name in ("forecast", "spawns", "route", "scenario", "run"):
            self.assertIn(name, text)

    @staticmethod
    def options(name: str) -> list[str]:
        if name == "spawns":
            return ["--seed", "1"]
        if name == "route":
            return ["--mode", "naive"]
        if name == "scenario":
            return ["--seed", "1", "--mode", "naive"]
        return []
