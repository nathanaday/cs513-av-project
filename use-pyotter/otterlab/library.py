"""The library on Hugging Face: one dataset holding every forecast, spawns, route, scenario and run.

The dataset is laid out as a pyotter `ScenarioStore`, with runs beside it:

    vN/forecasts/NAME.SHORT.json.gz        a road graph with its forecast
    vN/spawns/NAME.SHORT.json.gz           one roll of a forecast
    vN/routes/NAME.SHORT.json.gz           one route planned on a forecast
    vN/scenarios/NAME.SHORT.json           a manifest naming one of each, and the driver
    vN/telemetry/SCENARIO/RUN-telemetry.json.gz   one run, with RUN-evaluation.json beside it

N is pyotter's schema version and SHORT the first 12 characters of a file's
fingerprint. Each file has its card beside it: `NAME.SHORT.png`, and for a
run `RUN-telemetry.png` and `RUN-evaluation.png` (see `cards`). A recorded run
also has its hood camera video, `RUN-hood.mp4`, and `RUN-hood-hud.mp4` when the
display was drawn over it. The lab's `runs/` folder mirrors the dataset. Every
file is read and checked with pyotter before it is uploaded and after it is
downloaded, every card is checked to be a PNG, and every video to be an mp4.
"""

from __future__ import annotations

import re
import string
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from glob import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator

from huggingface_hub import HfApi, hf_hub_download, snapshot_download
from huggingface_hub.errors import EntryNotFoundError, HfHubHTTPError, RepositoryNotFoundError

from pyotter import Driver, World
from pyotter.core import RoadGraphError, WorldRoadGraph
from pyotter.core.utilities.json_file import bytes_fingerprint, file_fingerprint, write_bytes
from pyotter.modules.driver import (
    DrivingSafetyEvaluation, DrivingScenarioTelemetry, FileReference, ScenarioCatalog, ScenarioFile, ScenarioStore, StoredKind,
)
from pyotter.modules.driver.models.driving_scenario import validate_parts
from pyotter.modules.driver.models.scenario_manifest import SHORT
from pyotter.modules.driver.scenario_store import PARTITION, clean_name, stored_path, suffix_of
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.world import WorldHazardSpawns

from . import build, cards
from .console import LabError
from .settings import RUNS, SETTINGS

DATASET = "dataset"
TELEMETRY = f"{PARTITION}/telemetry"
TELEMETRY_SUFFIX = "-telemetry.json.gz"
EVALUATION_SUFFIX = "-evaluation.json"
# The hood camera's video of a recorded run, and that video with the display drawn over it.
VIDEO_SUFFIXES = ("-hood.mp4", "-hood-hud.mp4")
MP4_SIGNATURE = b"ftyp"
SHORTEST_PREFIX = 4

# The file types of the store, by the name the commands use.
TYPES = {
    "forecast": StoredKind.FORECAST,
    "spawns": StoredKind.SPAWNS,
    "route": StoredKind.ROUTE,
    "scenario": StoredKind.SCENARIO,
}


class NoMatch(LabError):
    """No stored file matches the requested name or fingerprint."""


def kind_of(what: str | StoredKind) -> StoredKind:
    """The kind a type name means, as `StoredKind.ROUTE` for `route`.

    Raises:
        LabError: If the name is not one of the store's types.
    """
    if isinstance(what, StoredKind):
        return what
    if what not in TYPES:
        raise LabError(f"There is no file type '{what}'.", f"Use one of {', '.join(TYPES)}.")
    return TYPES[what]


def type_name(kind: StoredKind) -> str:
    """The name the commands use for a kind of file, as `route` for `StoredKind.ROUTE`."""
    for name, candidate in TYPES.items():
        if candidate == kind:
            return name
    raise ValueError(kind)


@dataclass(frozen=True)
class Entry:
    """One stored file, in the library or in `runs/`.

    Attributes:
        kind: What the file holds.
        short: The first 12 characters of the fingerprint.
        fingerprint: The whole fingerprint when it is known, or else empty.
        size: The file's size in bytes.
    """

    kind: StoredKind
    name: str
    short: str
    fingerprint: str = ""
    size: int = 0

    @property
    def label(self) -> str:
        """The name with the short fingerprint, which no other file of its kind shares."""
        return f"{self.name}.{self.short}"

    @property
    def path(self) -> str:
        """Where the file is kept, in the dataset and under `runs/`."""
        return f"{PARTITION}/{self.kind.value}/{self.label}{suffix_of(self.kind)}"

    @property
    def local(self) -> Path:
        return RUNS / self.path

    @classmethod
    def parse(cls, kind: StoredKind, path: str, size: int = 0, fingerprint: str = "") -> Entry | None:
        """The entry of a file kept as `NAME.SHORT.SUFFIX`, or None for any other file."""
        filename = path.split("/")[-1]
        suffix = suffix_of(kind)
        if not filename.endswith(suffix):
            return None
        name, _, short = filename.removesuffix(suffix).rpartition(".")
        if name != clean_name(name) or not re.fullmatch(rf"[a-f0-9]{{{SHORT}}}", short):
            return None
        return cls(kind, name, short, fingerprint, size)


@dataclass(frozen=True)
class Listed:
    """One file in a listing, and where it is kept."""

    entry: Entry
    here: bool
    in_library: bool


@dataclass(frozen=True)
class RunEntry:
    """The telemetry of one run.

    Attributes:
        scenario: The label of the scenario the run drove, `NAME.SHORT`.
        run_id: The UTC time the drive started and the Slurm job that drove it.
    """

    scenario: str
    run_id: str
    size: int

    @property
    def local(self) -> Path:
        """Where the run's telemetry is kept under `runs/`."""
        return RunLibrary.telemetry_path(self.scenario, self.run_id)


@contextmanager
def _hub(repo: str) -> Iterator[None]:
    """Turn a failed Hugging Face request into an error that says what to do."""
    try:
        yield
    except RepositoryNotFoundError as error:
        raise LabError(
            f"The dataset {repo} does not exist, or your login cannot see it.",
            f"Log in with `uv run hf auth login`. To create it: "
            f"`uv run hf repos create {repo} --repo-type dataset`.",
        ) from error
    except HfHubHTTPError as error:
        status = error.response.status_code if error.response is not None else 0
        if status in (401, 403):
            raise LabError(
                f"Your Hugging Face login cannot write to {repo}.",
                "Log in with a token that has write access: `uv run hf auth login`.",
            ) from error
        raise LabError(f"Hugging Face refused the request for {repo}: {error}") from error
    except OSError as error:
        raise LabError(f"Cannot reach Hugging Face ({error}).", "Check the network, then try again.") from error


def check_file(path: Path, kind: StoredKind):
    """Read and check a stored file with pyotter, and return what it holds.

    Raises:
        LabError: If the file is not a stored file of this kind, or pyotter refuses it.
    """
    content = read(path, kind)
    return content.manifest if isinstance(content, ScenarioFile) else content


def read(path: str | Path, kind: StoredKind | None = None):
    """Open any file the lab keeps, after checking it with pyotter.

    Returns:
        A `WorldRoadGraph` for a forecast, `WorldHazardSpawns` for spawns,
        `PlannerComputedWaypoints` for a route, a `ScenarioFile` for a scenario,
        and `DrivingScenarioTelemetry` or `DrivingSafetyEvaluation` for run results.

    Raises:
        LabError: If pyotter refuses the file.
    """
    path = Path(path)
    if kind is None and path.name.endswith((TELEMETRY_SUFFIX, EVALUATION_SUFFIX)):
        return RunLibrary.read_result(path)
    try:
        store = ScenarioStore.of(path)
        actual = store.kind_of(path)
        if kind is not None and actual != kind:
            raise LabError(f"{path} is not a {type_name(kind)} file.")
        if actual == StoredKind.SCENARIO:
            return store.view(path)
        return store.read_file(path)
    except RoadGraphError as error:
        raise LabError(str(error)) from error


def card_for(path: str | Path, *, redraw: bool = False) -> Path | None:
    """The card of a file under `runs/`, drawn from the file when it has none or `redraw` is set.

    A spawns or route file is drawn on the forecast it came from: a forecast
    file in the same store, or else a named forecast in pyotter's `config.yaml`.

    Returns:
        The card's path, or None for a spawns or route file whose forecast is in neither place.

    Raises:
        LabError: If pyotter refuses the file.
    """
    path = Path(path)
    card = cards.card_path(path)
    if card.is_file() and not redraw:
        return card
    if path.name.endswith(TELEMETRY_SUFFIX):
        telemetry = RunLibrary.read_result(path)
        sidecar = RunLibrary.evaluation_path(path)
        evaluation = RunLibrary.read_result(sidecar) if sidecar.is_file() else None
        return cards.draw_telemetry(path, path.name.removesuffix(TELEMETRY_SUFFIX), telemetry, evaluation)
    if path.name.endswith(EVALUATION_SUFFIX):
        evaluation = RunLibrary.read_result(path)
        telemetry = RunLibrary.read_result(RunLibrary.telemetry_of(path))
        return cards.draw_evaluation(path, path.name.removesuffix(EVALUATION_SUFFIX), telemetry, evaluation)
    content = read(path)
    if isinstance(content, ScenarioFile):
        return cards.draw_scenario(path, content.graph, content.spawns, content.route)
    if isinstance(content, WorldRoadGraph):
        return cards.draw_forecast(path, content)
    if isinstance(content, WorldHazardSpawns):
        graph = forecast_for(path, content.probabilities_hash, content.graph_id)
        return cards.draw_spawns(path, graph, content) if graph else None
    if isinstance(content, PlannerComputedWaypoints):
        graph = forecast_for(path, content.forecast_hash, content.graph_id)
        return cards.draw_route(path, graph, content) if graph else None
    raise LabError(f"{path} is not a file that has a card.")


def forecast_for(path: Path, forecast_hash: str, graph_id: str) -> WorldRoadGraph | None:
    """The forecast with this hash on this map: from the store `path` is kept in, or else a named one."""
    store = ScenarioStore.of(path)
    for candidate in store.files(StoredKind.FORECAST):
        graph = check_file(candidate, StoredKind.FORECAST)
        if graph.forecast_hash() == forecast_hash and graph.graph_id == graph_id:
            return graph
    for name in build.known_forecasts():
        graph = build.forecast_graph(name)
        if graph.forecast_hash() == forecast_hash and graph.graph_id == graph_id:
            return graph
    return None


@dataclass(frozen=True)
class _PushPlan:
    """One file to add to the library, with the files it names.

    Attributes:
        root: The scenario store the files are kept in.
        files: The file, then the files it names.
        destinations: Each file as the library keeps it, which may be under an earlier name.
        missing: The dataset paths the library lacks: files and cards.
    """

    kind: StoredKind
    root: Path
    files: list[Path]
    destinations: list[Entry]
    missing: list[str]


class Library:
    """The forecasts, spawns, routes and scenarios in the library, and their copies under `runs/`."""

    def __init__(self, repo: str = SETTINGS.repo, api: HfApi | None = None):
        self.repo = repo
        self.api = api or HfApi()
        self._listed: dict[str, list] | None = None

    def entries(self, kind: StoredKind | str) -> list[Entry]:
        """Every file of a kind in the library, sorted by label."""
        kind = kind_of(kind)
        entries = []
        for file in self._tree(f"{PARTITION}/{kind.value}"):
            large_file = getattr(file, "lfs", None)
            fingerprint = large_file.sha256 if large_file is not None else ""
            entry = Entry.parse(kind, file.path, getattr(file, "size", 0) or 0, fingerprint)
            if entry is not None:
                entries.append(entry)
        return sorted(entries, key=lambda entry: entry.label)

    def local(self, kind: StoredKind | str) -> list[Entry]:
        """Every file of a kind under `runs/`, sorted by label."""
        kind = kind_of(kind)
        entries = []
        for path in ScenarioStore(RUNS).files(kind):
            entry = Entry.parse(kind, path.name, path.stat().st_size)
            if entry is not None:
                entries.append(entry)
        return sorted(entries, key=lambda entry: entry.label)

    def listing(self, kind: StoredKind | str, library: bool = True) -> list[Listed]:
        """Every file of a kind, here and in the library, marked with where it is kept."""
        here = {entry.label: entry for entry in self.local(kind)}
        remote = {entry.label: entry for entry in self.entries(kind)} if library else {}
        labels = sorted(set(here) | set(remote))
        return [Listed(remote.get(label) or here[label], label in here, label in remote) for label in labels]

    def resolve(self, kind: StoredKind | str, reference: str, library: bool = True) -> Entry:
        """The one file a reference means, among those here and, if asked, those in the library.

        Args:
            reference: A name, a name with its short fingerprint, at least the
                first four characters of a fingerprint, or failing those, a
                part of one name such as `heavy-rain-seed1`.

        Raises:
            LabError: If no file matches, or more than one does.
        """
        kind = kind_of(kind)
        candidates = [listed.entry for listed in self.listing(kind, library)]
        return self._resolve(kind, reference, candidates, library=library)

    def _resolve(self, kind: StoredKind, reference: str, candidates: list[Entry], library: bool = True) -> Entry:
        matches = [entry for entry in candidates if reference in (entry.name, entry.label)]
        if not matches and _is_fingerprint_prefix(reference):
            prefix = reference.lower()
            matches = [entry for entry in candidates if entry.short.startswith(prefix[:SHORT])]
            if len(prefix) > SHORT:
                matches = [entry for entry in matches if self._full_fingerprint(entry, library=library).startswith(prefix)]
        if not matches:
            matches = [entry for entry in candidates if reference in entry.name]
        if len(matches) == 1:
            return matches[0]
        name = type_name(kind)
        if not matches:
            raise NoMatch(f"No {name} matches '{reference}'.", f"See them all with `uv run otter {name} list`.")
        labels = ", ".join(entry.label for entry in matches)
        raise LabError(f"'{reference}' matches {len(matches)} {name} files: {labels}.",
                       "Use the fingerprint instead of the name.")

    def _full_fingerprint(self, entry: Entry, library: bool = True) -> str:
        if entry.fingerprint:
            return entry.fingerprint
        if entry.local.is_file():
            fingerprint = file_fingerprint(entry.local)
            if fingerprint.startswith(entry.short):
                return fingerprint
        if not library:
            return ""
        # Small Hub files have a Git object ID, so hash their actual bytes.
        with TemporaryDirectory() as folder, _hub(self.repo):
            hf_hub_download(self.repo, entry.path, repo_type=DATASET, local_dir=folder)
            return file_fingerprint(Path(folder) / entry.path)

    def push(self, path: str | Path, kind: StoredKind | None = None) -> tuple[Entry, bool]:
        """Add a stored file and its card to the library. A scenario brings the files it names that the library lacks.

        The file is read and checked with pyotter first, and a scenario's files
        with it. A file without a card has one drawn first. A card goes up when
        the library lacks it, beside a file kept under the same name.

        Args:
            path: A file kept in a scenario store, such as one under `runs/`.
            kind: The kind the file must be. Defaults to the kind of the folder it is in.

        Returns:
            The entry, and whether anything was uploaded now: a file or a card.

        Raises:
            LabError: If pyotter refuses the file, it is not of `kind`, or the upload fails.
        """
        return self.push_many([path], kind)[0]

    def push_many(self, paths: list[str | Path], kind: StoredKind | None = None) -> list[tuple[Entry, bool]]:
        """Add stored files to the library as `push` does, in one commit for all of them.

        Hugging Face allows a dataset 128 commits an hour, so many files go up
        together. The library is listed once for the whole call.

        Args:
            paths: Files kept in one scenario store.
            kind: The kind each file must be. Defaults to the kind of the folder each is in.

        Returns:
            For each path, its entry and whether anything of it was uploaded now.

        Raises:
            LabError: If pyotter refuses a file, one is not of `kind`, or the upload fails.
                Nothing is uploaded then.
        """
        with self._listed_once():
            plans = [self._plan(Path(path), kind) for path in paths]
        by_root: dict[Path, set[str]] = {}
        for plan in plans:
            by_root.setdefault(plan.root, set()).update(plan.missing)
        first = plans[0]
        message = f"Add {type_name(first.kind)} {first.destinations[0].label}"
        if len(plans) > 1:
            message = f"Add {len(plans)} {type_name(first.kind)} files"
        for root, missing in by_root.items():
            if missing:
                with _hub(self.repo):
                    self.api.upload_folder(
                        repo_id=self.repo, repo_type=DATASET, folder_path=str(root),
                        allow_patterns=sorted(missing), commit_message=message,
                    )
        for plan in plans:
            for source, destination in zip(plan.files, plan.destinations):
                if source.resolve() != destination.local.resolve() and not _has_fingerprint(
                    destination.local, destination.fingerprint, destination.short
                ):
                    write_bytes(destination.local, source.read_bytes())
        return [(plan.destinations[0], bool(plan.missing)) for plan in plans]

    def _plan(self, path: Path, kind: StoredKind | None) -> _PushPlan:
        """Check a file and work out what of it the library lacks."""
        if kind is None:
            try:
                kind = ScenarioStore.kind_of(path)
            except RoadGraphError as error:
                raise LabError(str(error)) from error
        check_file(path, kind)
        store = ScenarioStore.of(path)
        files = [path]
        if kind == StoredKind.SCENARIO:
            files = store.files_of(path)
        missing = []
        destinations = []
        for source in files:
            file_kind = store.kind_of(source)
            local = Entry.parse(file_kind, source.name, source.stat().st_size, file_fingerprint(source))
            existing = self._existing(local)
            if existing is None:
                missing.append(local.path)
            destinations.append(existing or local)
            if existing is None or existing.label == local.label:
                missing += self._missing_card(source, local)
        return _PushPlan(kind, store.root, files, destinations, missing)

    @contextmanager
    def _listed_once(self) -> Iterator[None]:
        """List each folder of the library at most once while the block runs."""
        self._listed = {}
        try:
            yield
        finally:
            self._listed = None

    def _missing_card(self, source: Path, local: Entry) -> list[str]:
        """The card of a file to upload, as a path in the dataset, when the library lacks it and one can be drawn."""
        card = card_for(source)
        remote = cards.card_path(Path(local.path)).as_posix()
        if card is None or remote in self._paths(local.kind):
            return []
        cards.check_card(card)
        return [remote]

    def _paths(self, kind: StoredKind) -> set[str]:
        """Every path in the library's folder of a kind: its files and their cards."""
        return {file.path for file in self._tree(f"{PARTITION}/{kind.value}")}

    def _existing(self, local: Entry) -> Entry | None:
        """Find these bytes in the dataset, including under an earlier name."""
        for remote in self.entries(local.kind):
            if remote.short == local.short:
                if self._full_fingerprint(remote) == local.fingerprint:
                    return remote
                if remote.label == local.label:
                    raise LabError(f"{local.path} in {self.repo} has different contents.")
        return None

    def unpushed(self, kind: StoredKind | str) -> list[Entry]:
        """The files of a kind under `runs/` that the library does not have, or whose card it does not have."""
        kind = kind_of(kind)
        remote = self._paths(kind)
        waiting = []
        for listed in self.listing(kind):
            card = cards.card_path(Path(listed.entry.path)).as_posix()
            if listed.here and (not listed.in_library or card not in remote):
                waiting.append(listed.entry)
        return waiting

    def pull(self, what: Entry | str | StoredKind, reference: str = "") -> Path:
        """A file under `runs/`, downloaded unless a copy with its fingerprint is there, then checked.

        A scenario's forecast, spawns and route files come with it. Each file's
        card comes with it too, or is drawn here when the library has none.

        Args:
            what: A library entry, or a type such as `forecast` with `reference`.
            reference: For a type, a name, part of a name, or a fingerprint in the library.

        Raises:
            LabError: If no file matches, a download fails, or pyotter refuses a downloaded file.
        """
        if isinstance(what, Entry):
            entry = what
        else:
            kind = kind_of(what)
            entry = self._resolve(kind, reference, self.entries(kind))
        if entry.name != clean_name(entry.name) or not re.fullmatch(rf"[a-f0-9]{{{SHORT}}}", entry.short):
            raise LabError(f"Invalid library entry: {entry.label}")
        RUNS.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=RUNS) as folder:
            stage = Path(folder)
            path = self._fetch(entry.path, entry.fingerprint, entry.short, stage)
            if entry.kind == StoredKind.SCENARIO:
                try:
                    manifest = ScenarioStore.of(path).read_manifest(path)
                except RoadGraphError as error:
                    raise LabError(str(error)) from error
                children = []
                parts = []
                for kind, part in manifest.references.items():
                    child = self._fetch_part(kind, part, stage)
                    children.append(child)
                    parts.append(check_file(child, kind))
                try:
                    validate_parts(*parts, manifest.delta_s)
                except (ValueError, TypeError) as error:
                    raise LabError(f"{entry.label} has incompatible parts: {error}") from error
                for child in children:
                    _install(child, stage)
            else:
                children = []
                check_file(path, entry.kind)
            _install(path, stage)
            listed: dict[StoredKind, set[str]] = {}
            for local in [_installed(child, stage) for child in children] + [entry.local]:
                self._pull_card(local, stage, listed)
        return entry.local

    def _pull_card(self, local: Path, stage: Path, listed: dict[StoredKind, set[str]]) -> None:
        """Give a file under `runs/` its card: the library's, checked, or else one drawn here.

        Args:
            listed: The library's paths by kind, filled in as kinds are first needed.
        """
        card = cards.card_path(local)
        if card.is_file():
            return
        kind = ScenarioStore.kind_of(local)
        if kind not in listed:
            listed[kind] = self._paths(kind)
        remote = card.relative_to(RUNS).as_posix()
        if remote not in listed[kind]:
            card_for(local)
            return
        with _hub(self.repo):
            hf_hub_download(self.repo, remote, repo_type=DATASET, local_dir=stage)
        cards.check_card(stage / remote)
        _install(stage / remote, stage)

    def catalog(self) -> ScenarioCatalog:
        """Every scenario in the library, pulled and grouped by forecast and roll."""
        paths = [self.pull(entry) for entry in self.entries(StoredKind.SCENARIO)]
        return Driver.catalog(paths)

    def _fetch_part(self, kind: StoredKind, part: FileReference, stage: Path) -> Path:
        local = ScenarioStore(RUNS).referenced_path(kind, part)
        if _has_fingerprint(local, part.fingerprint, part.short):
            return local
        # The same content may already have had a different name when it was shared.
        candidates = [entry for entry in self.entries(kind) if entry.short == part.short]
        for entry in sorted(candidates, key=lambda entry: entry.name != part.name):
            if entry.name == part.name or self._full_fingerprint(entry) == part.fingerprint:
                return self._fetch(entry.path, part.fingerprint, part.short, stage)
        raise LabError(f"{stored_path(kind, part)} is missing from {self.repo}.")

    def _fetch(self, path_in_repo: str, fingerprint: str, short: str, stage: Path) -> Path:
        local = RUNS / path_in_repo
        if _has_fingerprint(local, fingerprint, short):
            return local
        with _hub(self.repo):
            hf_hub_download(self.repo, path_in_repo, repo_type=DATASET, local_dir=stage)
        downloaded = stage / path_in_repo
        if not _has_fingerprint(downloaded, fingerprint, short):
            raise LabError(f"{path_in_repo} in {self.repo} does not match its fingerprint.")
        return downloaded

    def _tree(self, folder: str) -> list:
        if self._listed is not None and folder in self._listed:
            return self._listed[folder]
        with _hub(self.repo):
            try:
                files = list(self.api.list_repo_tree(self.repo, folder, repo_type=DATASET))
            except EntryNotFoundError:
                files = []
        if self._listed is not None:
            self._listed[folder] = files
        return files


class RunLibrary:
    """The telemetry and the evaluation of every run, in the library and under `runs/`."""

    def __init__(self, repo: str = SETTINGS.repo, api: HfApi | None = None):
        self.repo = repo
        self.api = api or HfApi()

    @staticmethod
    def telemetry_path(scenario: str, run_id: str) -> Path:
        """Where a run's telemetry is kept locally."""
        return RUNS / TELEMETRY / scenario / f"{run_id}{TELEMETRY_SUFFIX}"

    @staticmethod
    def evaluation_path(telemetry_file: Path) -> Path:
        """Where a run's evaluation is kept: beside its telemetry."""
        return telemetry_file.with_name(telemetry_file.name.removesuffix(TELEMETRY_SUFFIX) + EVALUATION_SUFFIX)

    @staticmethod
    def telemetry_of(evaluation_file: Path) -> Path:
        """The telemetry an evaluation was made from: beside it."""
        return evaluation_file.with_name(evaluation_file.name.removesuffix(EVALUATION_SUFFIX) + TELEMETRY_SUFFIX)

    @classmethod
    def run_files(cls, telemetry_file: Path) -> list[Path]:
        """A run's telemetry, and its evaluation when there is one: the files that have cards."""
        sidecar = cls.evaluation_path(telemetry_file)
        return [telemetry_file, sidecar] if sidecar.is_file() else [telemetry_file]

    @staticmethod
    def videos(telemetry_file: Path) -> list[Path]:
        """The hood camera videos a recorded run has beside its telemetry."""
        stem = telemetry_file.name.removesuffix(TELEMETRY_SUFFIX)
        videos = [telemetry_file.with_name(stem + suffix) for suffix in VIDEO_SUFFIXES]
        return [video for video in videos if video.is_file()]

    @staticmethod
    def check_video(path: Path) -> None:
        """Refuse a video that is not an mp4.

        Raises:
            LabError: If the file is missing or does not start like an mp4.
        """
        try:
            with open(path, "rb") as file:
                start = file.read(8)
        except OSError as error:
            raise LabError(f"Cannot read the video {path} ({error}).") from error
        if start[4:] != MP4_SIGNATURE:
            raise LabError(f"{path} is not an mp4 video.",
                           "Encode the drive's frames again with `python -m pyotter video`.")

    @staticmethod
    def check(path: Path) -> DrivingScenarioTelemetry:
        """Read and check a telemetry file with pyotter.

        Raises:
            LabError: If pyotter refuses it, or it was written for another schema version.
        """
        try:
            telemetry = DrivingScenarioTelemetry.load(path)
        except Exception as error:
            raise LabError(f"{path} is not a valid telemetry file ({error}).") from error
        return telemetry

    @classmethod
    def evaluate(cls, telemetry_file: Path) -> Path:
        """Write a run's evaluation beside its telemetry and return its path."""
        evaluation = Driver.evaluate(cls.check(telemetry_file))
        target = cls.evaluation_path(telemetry_file)
        evaluation.save(target)
        return target

    def runs(self, scenario: str = "") -> list[RunEntry]:
        """Every run in the library, or those of the scenarios whose label contains `scenario`."""
        return [run for run in self._remote() if scenario in run.scenario]

    def local(self, scenario: str = "") -> list[RunEntry]:
        """The runs under `runs/`, or those of the scenarios whose label contains `scenario`."""
        runs = []
        for path in (RUNS / TELEMETRY).glob(f"*/*{TELEMETRY_SUFFIX}"):
            run_id = path.name.removesuffix(TELEMETRY_SUFFIX)
            if scenario in path.parent.name:
                runs.append(RunEntry(path.parent.name, run_id, path.stat().st_size))
        return sorted(runs, key=lambda run: (run.scenario, run.run_id))

    def resolve(self, reference: str) -> RunEntry:
        """The one run here whose id, or scenario label and id, starts with `reference`.

        Raises:
            LabError: If no run matches, or more than one does.
        """
        runs = self.local()
        matches = [run for run in runs if reference in (run.run_id, f"{run.scenario}/{run.run_id}")]
        if not matches:
            matches = [run for run in runs if run.run_id.startswith(reference)
                       or f"{run.scenario}/{run.run_id}".startswith(reference)]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise LabError(f"No run here matches '{reference}'.",
                           "Download runs with `uv run otter run pull`, then see them with `uv run otter run list`.")
        raise LabError(f"'{reference}' matches {len(matches)} runs.", "Give more of the run id.")

    def pending(self) -> list[Path]:
        """Local result files that the library does not have."""
        remote = {file.path for file in self._tree()}
        local = sorted((RUNS / TELEMETRY).glob(f"*/*{TELEMETRY_SUFFIX}"))
        local += sorted((RUNS / TELEMETRY).glob(f"*/*{EVALUATION_SUFFIX}"))
        local += sorted((RUNS / TELEMETRY).glob(f"*/*{cards.CARD_SUFFIX}"))
        for suffix in VIDEO_SUFFIXES:
            local += sorted((RUNS / TELEMETRY).glob(f"*/*{suffix}"))
        return [path for path in local if path.relative_to(RUNS).as_posix() not in remote]

    def upload(self, files: list[Path], message: str) -> str:
        """Check result files and add them to the library in one commit. Returns the commit's address.

        Args:
            files: Files under the telemetry folder of `runs/`: telemetry, evaluations, their cards,
                and hood camera videos.

        Raises:
            LabError: If pyotter refuses a telemetry file, a card is not a PNG, a video is not an
                mp4, or the upload fails. The files stay where they are.
        """
        if not files:
            raise LabError("No run files to upload.")
        files = [Path(path).resolve() for path in files]
        for path in files:
            if path.parent.parent != (RUNS / TELEMETRY).resolve():
                raise LabError(f"{path} is outside {RUNS / TELEMETRY}")
            if path.name.endswith(cards.CARD_SUFFIX):
                cards.check_card(path)
            elif path.name.endswith(VIDEO_SUFFIXES):
                self.check_video(path)
            else:
                self.read_result(path)
        patterns = [escape(path.relative_to(RUNS.resolve()).as_posix()) for path in files]
        with _hub(self.repo):
            commit = self.api.upload_folder(
                repo_id=self.repo, repo_type=DATASET, folder_path=str(RUNS), allow_patterns=patterns,
                commit_message=message,
            )
        return commit.commit_url

    def file_outside_run(self, path: Path, scenarios: list[Entry]) -> list[Path]:
        """File telemetry driven outside the cluster under its scenario, and evaluate it.

        Returns:
            The telemetry, evaluation and card files under `runs/`, ready to upload.

        Raises:
            LabError: If pyotter refuses the file, or its scenario is not in the library.
        """
        telemetry = self.check(path)
        fingerprint = telemetry.scenario_fingerprint
        if not fingerprint:
            raise LabError(f"{path} does not name a stored scenario.")
        library = Library(self.repo, self.api)
        matches = [entry for entry in scenarios if entry.short == fingerprint[:SHORT]
                   and library._full_fingerprint(entry) == fingerprint]
        if len(matches) != 1:
            raise LabError(f"Expected one library scenario with fingerprint {fingerprint}, found {len(matches)}.")
        scenario = matches[0]
        manifest_path = library.pull(scenario)
        manifest = ScenarioStore.of(manifest_path).read_manifest(manifest_path)
        if telemetry.scenario_inputs != manifest.inputs:
            raise LabError(f"{path} does not name the inputs of {scenario.label}.")
        evaluation = Driver.evaluate(telemetry)
        driven = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = self.telemetry_path(scenario.label, f"{driven}-local")
        content = path.read_bytes()
        try:
            write_bytes(target, content, replace=False)
        except FileExistsError:
            if file_fingerprint(target) != bytes_fingerprint(content):
                raise LabError(f"{target} already holds another drive from the same second.",
                               "Give the second run a distinct run ID in the scenario's telemetry folder.") from None
        sidecar = self.evaluation_path(target)
        evaluation.save(sidecar)
        return [target, sidecar, card_for(target), card_for(sidecar)]

    def pull(self, scenario: str = "") -> list[RunEntry]:
        """Download every run, or those of the scenarios whose label contains `scenario`, and check each.

        Each run's two cards come with it, or are drawn here when the library has none.

        Raises:
            LabError: If a download fails, or pyotter refuses a downloaded telemetry file.
        """
        runs = self.runs(scenario)
        if not runs:
            return []
        patterns = []
        for run in runs:
            evaluation = self.evaluation_path(run.local)
            for path in (run.local, evaluation, cards.card_path(run.local), cards.card_path(evaluation)):
                patterns.append(escape(path.relative_to(RUNS).as_posix()))
        RUNS.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=RUNS) as folder:
            stage = Path(folder)
            with _hub(self.repo):
                snapshot_download(self.repo, repo_type=DATASET, local_dir=stage, allow_patterns=patterns)
            files = []
            pictures = []
            for run in runs:
                path = stage / run.local.relative_to(RUNS)
                files.append(path)
                evaluation = self.evaluation_path(path)
                if evaluation.exists():
                    files.append(evaluation)
                for card in (cards.card_path(path), cards.card_path(evaluation)):
                    if card.exists():
                        pictures.append(card)
            for path in files:
                self.read_result(path)
            for path in pictures:
                cards.check_card(path)
            for path in files + pictures:
                _install(path, stage)
        for run in runs:
            for path in self.run_files(run.local):
                card_for(path)
        return runs

    @staticmethod
    def check_evaluation(path: Path) -> DrivingSafetyEvaluation:
        try:
            return DrivingSafetyEvaluation.load(path)
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise LabError(f"{path} is not a valid evaluation ({error}).") from error

    @classmethod
    def read_result(cls, path: Path) -> DrivingScenarioTelemetry | DrivingSafetyEvaluation:
        stored = path.parent.parent.name == "telemetry"
        if stored and path.parent.parent.parent.name != PARTITION:
            raise LabError(f"{path} is outside the current {PARTITION} partition.")
        if path.name.endswith(TELEMETRY_SUFFIX):
            record = cls.check(path)
        elif path.name.endswith(EVALUATION_SUFFIX):
            record = cls.check_evaluation(path)
        else:
            raise LabError(f"Unknown run file: {path}")
        if stored:
            fingerprint = record.scenario_fingerprint
            if not isinstance(fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
                raise LabError(f"{path} must name the stored scenario it was driven from.")
            if not path.parent.name.endswith("." + fingerprint[:SHORT]):
                raise LabError(f"{path} belongs to a different scenario")
            if isinstance(record, DrivingScenarioTelemetry) and not record.scenario_inputs:
                raise LabError(f"{path} must name its forecast, spawns and route fingerprints.")
        return record

    def _tree(self) -> list:
        with _hub(self.repo):
            try:
                return list(self.api.list_repo_tree(self.repo, TELEMETRY, recursive=True, repo_type=DATASET))
            except EntryNotFoundError:
                return []

    def _remote(self) -> list[RunEntry]:
        runs = []
        for file in self._tree():
            parts = file.path.removeprefix(f"{TELEMETRY}/").split("/")
            if len(parts) == 2 and parts[1].endswith(TELEMETRY_SUFFIX):
                runs.append(RunEntry(parts[0], parts[1].removesuffix(TELEMETRY_SUFFIX), getattr(file, "size", 0) or 0))
        return sorted(runs, key=lambda run: (run.scenario, run.run_id))


def _is_fingerprint_prefix(text: str) -> bool:
    return SHORTEST_PREFIX <= len(text) <= 64 and all(character in string.hexdigits for character in text)


def _install(path: Path, stage: Path) -> None:
    """Move a checked download into the mirror. A verified cache hit is already there."""
    if path.is_relative_to(stage):
        target = RUNS / path.relative_to(stage)
        target.parent.mkdir(parents=True, exist_ok=True)
        path.replace(target)


def _installed(path: Path, stage: Path) -> Path:
    """Where a file is under `runs/` once installed: moved out of the stage, or there already."""
    if path.is_relative_to(stage):
        return RUNS / path.relative_to(stage)
    return path


def _has_fingerprint(path: Path, fingerprint: str, short: str) -> bool:
    """Whether a file has the whole fingerprint when it is known, or else starts with the short one."""
    if not path.is_file():
        return False
    actual = file_fingerprint(path)
    if fingerprint:
        return actual == fingerprint
    return actual.startswith(short)


def web_address(repo: str) -> str:
    return f"https://huggingface.co/datasets/{repo}"
