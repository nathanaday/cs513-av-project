"""Every file gets a card where it is made, and the card goes with it to the library and back."""

import subprocess
from pathlib import Path
from unittest import mock

from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver import ScenarioStore, StoredKind

from otterlab import cards, drive
from otterlab.console import LabError
from otterlab.library import card_for
from otterlab.tests.test_files import Files, make
from otterlab.tests.test_lab import scenario_file, stored_telemetry

PNG = b"\x89PNG\r\n\x1a\n"


class CardFiles(Files):
    def forget_cards(self):
        for path in list((self.folder / "runs").rglob("*.png")):
            path.unlink()

    def assert_card(self, path: Path):
        card = cards.card_path(path)
        self.assertTrue(card.is_file(), f"{card} is missing")
        self.assertEqual(card.read_bytes()[:8], PNG)


class Naming(CardFiles):
    def test_a_card_sits_beside_its_file(self):
        self.assertEqual(cards.card_path(Path("v1/forecasts/town10-drizzle.0123456789ab.json.gz")),
                         Path("v1/forecasts/town10-drizzle.0123456789ab.png"))
        self.assertEqual(cards.card_path(Path("v1/scenarios/a.0123456789ab.json")),
                         Path("v1/scenarios/a.0123456789ab.png"))
        self.assertEqual(cards.card_path(Path("v1/telemetry/a.0123456789ab/RUN-telemetry.json.gz")),
                         Path("v1/telemetry/a.0123456789ab/RUN-telemetry.png"))
        self.assertEqual(cards.card_path(Path("v1/telemetry/a.0123456789ab/RUN-evaluation.json")),
                         Path("v1/telemetry/a.0123456789ab/RUN-evaluation.png"))
        with self.assertRaises(LabError):
            cards.card_path(Path("notes.txt"))

    def test_the_caption_names_the_file_the_pyotter_version_and_the_commit(self):
        text = cards.caption("town10-drizzle.0123456789ab")
        self.assertTrue(text.startswith("town10-drizzle.0123456789ab · drawn by pyotter "))
        self.assertIn(CONFIG.version, text)
        self.assertIn("commit ", text)

    def test_the_commit_is_marked_when_the_tree_has_changes_or_git_is_missing(self):
        answers = {"rev-parse": "abc1234\n", "status": " M pyotter/config.yaml\n"}

        def git(command, **_):
            return subprocess.CompletedProcess(command, 0, stdout=answers[command[3]])

        cards.commit.cache_clear()
        self.addCleanup(cards.commit.cache_clear)
        with mock.patch.object(cards.subprocess, "run", side_effect=git):
            self.assertEqual(cards.commit(), "commit abc1234 with local changes")
        cards.commit.cache_clear()
        with mock.patch.object(cards.subprocess, "run", side_effect=FileNotFoundError("git")):
            self.assertEqual(cards.commit(), "commit unknown")


class Made(CardFiles):
    def test_every_kind_is_made_with_its_card(self):
        for kind in StoredKind:
            with self.subTest(kind=kind):
                self.assert_card(make(kind))

    def test_a_scenario_brings_the_cards_of_its_files(self):
        manifest = make(StoredKind.SCENARIO)
        for path in ScenarioStore.of(manifest).files_of(manifest):
            self.assert_card(path)

    def test_making_a_file_again_keeps_its_card(self):
        card = cards.card_path(make(StoredKind.ROUTE))
        card.write_bytes(PNG + b"kept")
        make(StoredKind.ROUTE)
        self.assertEqual(card.read_bytes(), PNG + b"kept")

    def test_a_run_filed_from_outside_the_cluster_gets_both_cards(self):
        entry, _ = self.library.push(make(StoredKind.SCENARIO))
        source = self.folder / "drive-telemetry.json.gz"
        record = stored_telemetry()
        record.scenario_fingerprint = entry.fingerprint
        record.scenario_inputs = ScenarioStore.of(entry.local).read_manifest(entry.local).inputs
        record.save(source)
        telemetry, evaluation, *drawn = self.runs.file_outside_run(source, [entry])
        self.assertEqual(drawn, [cards.card_path(telemetry), cards.card_path(evaluation)])
        self.assert_card(telemetry)
        self.assert_card(evaluation)

    def test_a_drive_without_a_card_still_uploads_its_run(self):
        telemetry = self.folder / "RUN-telemetry.json.gz"
        evaluation = self.folder / "RUN-evaluation.json"
        drawn = cards.card_path(evaluation)

        def card_for(path):
            if path == telemetry:
                raise RuntimeError("no fonts")
            return drawn

        with mock.patch.object(drive, "card_for", side_effect=card_for):
            self.assertEqual(drive.drawn_cards([telemetry, evaluation]), [drawn])


class Shared(CardFiles):
    def test_a_pushed_file_brings_its_card_and_a_pull_brings_it_back(self):
        path = make(StoredKind.SPAWNS)
        entry, _ = self.library.push(path)
        remote = cards.card_path(Path(entry.path)).as_posix()
        drawn = cards.card_path(path).read_bytes()
        self.assertEqual(self.hub.files[remote], drawn)
        self.forget_local()
        self.forget_cards()
        self.library.pull(entry)
        self.assertEqual(cards.card_path(entry.local).read_bytes(), drawn)

    def test_a_card_the_library_lacks_is_pushed_for_a_file_it_has(self):
        entry, _ = self.library.push(make(StoredKind.FORECAST))
        remote = cards.card_path(Path(entry.path)).as_posix()
        del self.hub.files[remote]
        self.assertEqual([waiting.label for waiting in self.library.unpushed(StoredKind.FORECAST)], [entry.label])
        self.assertTrue(self.library.push(entry.local)[1])
        self.assertIn(remote, self.hub.files)
        self.assertEqual(self.library.unpushed(StoredKind.FORECAST), [])

    def test_a_pull_draws_the_card_the_library_lacks(self):
        entry, _ = self.library.push(make(StoredKind.ROUTE))
        del self.hub.files[cards.card_path(Path(entry.path)).as_posix()]
        self.forget_local()
        self.forget_cards()
        self.library.pull(entry)
        self.assert_card(entry.local)

    def test_a_bad_card_is_refused_both_ways(self):
        path = make(StoredKind.FORECAST)
        cards.card_path(path).write_bytes(b"not a picture")
        with self.assertRaisesRegex(LabError, "not a PNG"):
            self.library.push(path)
        self.assertEqual(self.hub.files, {})
        self.forget_cards()
        entry, _ = self.library.push(path)
        self.hub.files[cards.card_path(Path(entry.path)).as_posix()] = b"not a picture"
        self.forget_local()
        self.forget_cards()
        with self.assertRaisesRegex(LabError, "not a PNG"):
            self.library.pull(entry)
        self.assertFalse(cards.card_path(entry.local).exists())

    def test_runs_bring_both_cards_both_ways(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "20261205T000000Z-1")
        stored_telemetry().save(path)
        evaluation = self.runs.evaluate(path)
        self.assertIn("Uploaded 4 files", self.otter("run", "push"))
        for card in (cards.card_path(path), cards.card_path(evaluation)):
            remote = card.relative_to(self.folder / "runs").as_posix()
            self.assertEqual(self.hub.files[remote][:8], PNG)
            card.unlink()
        path.unlink()
        self.otter("run", "pull")
        for card in (cards.card_path(path), cards.card_path(evaluation)):
            self.assertEqual(card.read_bytes(), self.hub.files[card.relative_to(self.folder / "runs").as_posix()])

    def test_a_pull_draws_the_run_cards_the_library_lacks(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "20261205T000000Z-1")
        stored_telemetry().save(path)
        evaluation = self.runs.evaluate(path)
        self.runs.upload([path, evaluation], "no cards")
        path.unlink()
        self.otter("run", "pull")
        self.assert_card(path)
        self.assert_card(evaluation)

    def test_a_bad_run_card_is_not_uploaded(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "job")
        stored_telemetry().save(path)
        cards.card_path(path).write_bytes(b"not a picture")
        with self.assertRaisesRegex(LabError, "not a PNG"):
            self.runs.upload([path, cards.card_path(path)], "bad card")
        self.assertEqual(self.hub.files, {})


class Drawn(CardFiles):
    def test_spawns_whose_forecast_is_nowhere_get_no_card(self):
        manifest = scenario_file(self.folder / "store", "custom")
        store = ScenarioStore.of(manifest)
        _, forecast, spawns, _ = store.files_of(manifest)
        forecast.unlink()
        self.assertFalse(cards.card_path(spawns).exists())
        self.assertIsNone(card_for(spawns))

    def test_the_card_verb_draws_missing_cards_and_draws_named_ones_again(self):
        path = make(StoredKind.ROUTE)
        card = cards.card_path(path)
        card.unlink()
        self.assertIn(card.name, self.otter("route", "card"))
        self.assertIn("has its card", self.otter("route", "card"))
        card.write_bytes(PNG + b"old")
        self.otter("route", "card", "drizzle")
        self.assertNotEqual(card.read_bytes(), PNG + b"old")
        card_line = [line for line in self.otter("route", "show", "drizzle").splitlines() if "card" in line]
        self.assertEqual(len(card_line), 1)
        self.assertTrue(card_line[0].endswith(card.name))

    def test_a_run_pyotter_refuses_is_noted_and_the_others_still_get_cards(self):
        broken = self.runs.telemetry_path("town10.abc123abc123", "20261101T000000Z-1")
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_bytes(b"not telemetry")
        good = self.runs.telemetry_path("town10.abc123abc123", "20261205T000000Z-1")
        stored_telemetry().save(good)
        shown = self.otter("run", "card")
        self.assertIn("No card for", shown)
        self.assert_card(good)
        self.assertFalse(cards.card_path(broken).exists())

    def test_the_run_card_verb_draws_both_run_cards(self):
        path = self.runs.telemetry_path("town10.abc123abc123", "20261205T000000Z-1")
        stored_telemetry().save(path)
        evaluation = self.runs.evaluate(path)
        drawn = self.otter("run", "card")
        self.assertIn(cards.card_path(path).name, drawn)
        self.assertIn(cards.card_path(evaluation).name, drawn)
        shown = [line for line in self.otter("run", "show", "20261205").splitlines() if "card" in line]
        self.assertEqual(len(shown), 2)
