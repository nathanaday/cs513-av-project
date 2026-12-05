"""The library on Hugging Face: one dataset holding every forecast, spawns, route, scenario and run.

The dataset is laid out as a pyotter `ScenarioStore`, with runs beside it:

    vN/forecasts/NAME.SHORT.json.gz        a road graph with its forecast
    vN/spawns/NAME.SHORT.json.gz           one roll of a forecast
    vN/routes/NAME.SHORT.json.gz           one route planned on a forecast
    vN/scenarios/NAME.SHORT.json           a manifest naming one of each, and the driver
    vN/telemetry/SCENARIO/RUN-telemetry.json.gz   one run, with RUN-evaluation.json beside it

N is pyotter's schema version and SHORT the first 12 characters of a file's
fingerprint. The lab's `runs/` folder mirrors the dataset. Every file is read
and checked with pyotter before it is uploaded and after it is downloaded.
"""

from __future__ import annotations

import shutil
import string
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from huggingface_hub import HfApi, hf_hub_download, snapshot_download
from huggingface_hub.errors import EntryNotFoundError, HfHubHTTPError, RepositoryNotFoundError

from pyotter import Driver
from pyotter.core import RoadGraphError
from pyotter.core.utilities.config import CONFIG
from pyotter.core.utilities.json_file import file_fingerprint
from pyotter.modules.driver import (
    DrivingScenarioTelemetry, ScenarioCatalog, ScenarioFile, ScenarioManifest, ScenarioStore, StoredKind,
)
from pyotter.modules.driver.scenario_store import PARTITION, stored_path, suffix_of

from .console import LabError
from .settings import RUNS, SETTINGS

DATASET = "dataset"
SCENARIOS = f"{PARTITION}/{StoredKind.SCENARIO.value}"
SCENARIO_SUFFIX = suffix_of(StoredKind.SCENARIO)
TELEMETRY = f"{PARTITION}/telemetry"
TELEMETRY_SUFFIX = "-telemetry.json.gz"
EVALUATION_SUFFIX = "-evaluation.json"
SHORT = 12
SHORTEST_PREFIX = 4

# The file types of the store, by the name the commands use.
TYPES = {
    "forecast": StoredKind.FORECAST,
    "spawns": StoredKind.SPAWNS,
    "route": StoredKind.ROUTE,
    "scenario": StoredKind.SCENARIO,
}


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
        if not name or len(short) != SHORT or not all(character in string.hexdigits for character in short):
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


def require_current_schema(schema_version: int, path: Path) -> None:
    """Refuse a file of another schema version, which belongs in another partition.

    Raises:
        LabError: If the file's schema version is not the one this checkout of pyotter writes.
    """
    if schema_version != CONFIG.schema_version:
        raise LabError(
            f"{path} has schema version {schema_version}, and this checkout of pyotter writes "
            f"version {CONFIG.schema_version}.",
            f"Make the file again with this checkout, or use a checkout at version {schema_version}.",
        )


def check_file(path: Path, kind: StoredKind):
    """Read and check a stored file with pyotter, and return what it holds.

    Raises:
        LabError: If the file is not a stored file of this kind, or pyotter refuses it.
    """
    try:
        if ScenarioStore.kind_of(path) != kind:
            raise LabError(f"{path} is not a {type_name(kind)} file.")
        return ScenarioStore.of(path).read_file(path)
    except RoadGraphError as error:
        raise LabError(f"{path} is not a valid {type_name(kind)} file: {error}.") from error


def read(path: str | Path):
    """Open any file the lab keeps, after checking it with pyotter.

    Returns:
        A `WorldRoadGraph` for a forecast, `WorldHazardSpawns` for spawns,
        `PlannerComputedWaypoints` for a route, a `ScenarioFile` for a scenario,
        and `DrivingScenarioTelemetry` for a run's telemetry.

    Raises:
        LabError: If pyotter refuses the file.
    """
    path = Path(path)
    if path.name.endswith(TELEMETRY_SUFFIX):
        return RunLibrary.check(path)
    try:
        kind = ScenarioStore.kind_of(path)
    except RoadGraphError as error:
        raise LabError(str(error)) from error
    content = check_file(path, kind)
    if kind == StoredKind.SCENARIO:
        return ScenarioFile.read(path)
    return content


class Library:
    """The forecasts, spawns, routes and scenarios in the library, and their copies under `runs/`."""

    def __init__(self, repo: str = SETTINGS.repo, api: HfApi | None = None):
        self.repo = repo
        self.api = api or HfApi()

    def entries(self, kind: StoredKind | str) -> list[Entry]:
        """Every file of a kind in the library, sorted by label."""
        kind = kind_of(kind)
        entries = []
        for file in self._tree(f"{PARTITION}/{kind.value}", recursive=False):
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
        matches = [entry for entry in candidates if _matches(entry, reference)]
        if not matches:
            matches = [entry for entry in candidates if reference in entry.name]
        if len(matches) == 1:
            return matches[0]
        name = type_name(kind)
        if not matches:
            raise LabError(f"No {name} matches '{reference}'.", f"See them all with `uv run otter {name} list`.")
        labels = ", ".join(entry.label for entry in matches)
        raise LabError(f"'{reference}' matches {len(matches)} {name} files: {labels}.",
                       "Use the fingerprint instead of the name.")

    def push(self, path: str | Path, kind: StoredKind | None = None) -> tuple[Entry, bool]:
        """Add a stored file to the library. A scenario brings the files it names that the library lacks.

        The file is read and checked with pyotter first, and a scenario's files with it.

        Args:
            path: A file kept in a scenario store, such as one under `runs/`.
            kind: The kind the file must be. Defaults to the kind of the folder it is in.

        Returns:
            The entry, and whether it was added now.

        Raises:
            LabError: If pyotter refuses the file, it is not of `kind`, or the upload fails.
        """
        path = Path(path)
        if kind is None:
            try:
                kind = ScenarioStore.kind_of(path)
            except RoadGraphError as error:
                raise LabError(str(error)) from error
        check_file(path, kind)
        entry = Entry.parse(kind, path.name, path.stat().st_size, file_fingerprint(path))
        store = ScenarioStore.of(path)
        files = [path]
        if kind == StoredKind.SCENARIO:
            files = store.files_of(path)
        relative = [file.relative_to(store.root).as_posix() for file in files]
        kept = {file.path for file in self._tree(PARTITION, recursive=True)}
        if entry.path in kept:
            return entry, False
        with _hub(self.repo):
            self.api.upload_folder(
                repo_id=self.repo, repo_type=DATASET, folder_path=str(store.root),
                allow_patterns=[file for file in relative if file not in kept],
                commit_message=f"Add {type_name(kind)} {entry.label}",
            )
        if store.root.resolve() != RUNS.resolve():
            for file in relative:
                target = RUNS / file
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(store.root / file, target)
        return entry, True

    def unpushed(self, kind: StoredKind | str) -> list[Entry]:
        """The files of a kind under `runs/` that the library does not have."""
        return [listed.entry for listed in self.listing(kind) if listed.here and not listed.in_library]

    def pull(self, what: Entry | str | StoredKind, reference: str = "") -> Path:
        """A file under `runs/`, downloaded unless a copy with its fingerprint is there, then checked.

        A scenario's forecast, spawns and route files come with it.

        Args:
            what: A library entry, or a type such as `forecast` with `reference`.
            reference: For a type, a name, part of a name, or a fingerprint in the library.

        Raises:
            LabError: If no file matches, a download fails, or pyotter refuses a downloaded file.
        """
        entry = what if isinstance(what, Entry) else self.resolve(kind_of(what), reference)
        self._fetch(entry.path, entry.fingerprint, entry.short)
        if entry.kind == StoredKind.SCENARIO:
            manifest = ScenarioManifest.load(entry.local)
            for kind, reference in manifest.references.items():
                self._fetch(stored_path(kind, reference), reference.fingerprint, reference.short)
        check_file(entry.local, entry.kind)
        return entry.local

    def catalog(self) -> ScenarioCatalog:
        """Every scenario in the library, pulled and grouped by forecast and roll."""
        paths = [self.pull(entry) for entry in self.entries(StoredKind.SCENARIO)]
        return Driver.catalog(paths)

    def _fetch(self, path_in_repo: str, fingerprint: str, short: str) -> None:
        local = RUNS / path_in_repo
        if _has_fingerprint(local, fingerprint, short):
            return
        with _hub(self.repo):
            hf_hub_download(self.repo, path_in_repo, repo_type=DATASET, local_dir=RUNS)
        if not _has_fingerprint(local, fingerprint, short):
            raise LabError(f"{path_in_repo} in {self.repo} does not have the fingerprint in its name.")

    def _tree(self, folder: str, recursive: bool) -> list:
        with _hub(self.repo):
            try:
                return list(self.api.list_repo_tree(self.repo, folder, recursive=recursive, repo_type=DATASET))
            except EntryNotFoundError:
                return []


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
    def check(path: Path) -> DrivingScenarioTelemetry:
        """Read and check a telemetry file with pyotter.

        Raises:
            LabError: If pyotter refuses it, or it was written for another schema version.
        """
        try:
            telemetry = DrivingScenarioTelemetry.load(path)
        except Exception as error:
            raise LabError(f"{path} is not a valid telemetry file ({error}).") from error
        require_current_schema(telemetry.schema_version, path)
        return telemetry

    @classmethod
    def evaluate(cls, telemetry_file: Path) -> Path:
        """Write a run's evaluation beside its telemetry and return its path."""
        evaluation = Driver.evaluate(cls.check(telemetry_file))
        target = cls.evaluation_path(telemetry_file)
        evaluation.save(target)
        return target

    def runs(self, scenario: str = "") -> list[RunEntry]:
        """Every run in the library, or those of the scenarios whose label starts with `scenario`."""
        return [run for run in self._remote() if run.scenario.startswith(scenario)]

    def local(self, scenario: str = "") -> list[RunEntry]:
        """The runs under `runs/`, or those of the scenarios whose label starts with `scenario`."""
        runs = []
        for path in sorted((RUNS / TELEMETRY).glob(f"{scenario}*/*{TELEMETRY_SUFFIX}")):
            run_id = path.name.removesuffix(TELEMETRY_SUFFIX)
            runs.append(RunEntry(path.parent.name, run_id, path.stat().st_size))
        return sorted(runs, key=lambda run: (run.scenario, run.run_id))

    def resolve(self, reference: str) -> RunEntry:
        """The one run here whose id, or scenario label and id, starts with `reference`.

        Raises:
            LabError: If no run matches, or more than one does.
        """
        matches = [run for run in self.local() if run.run_id.startswith(reference)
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
        return [path for path in local if path.relative_to(RUNS).as_posix() not in remote]

    def upload(self, files: list[Path], message: str) -> str:
        """Check result files and add them to the library in one commit. Returns the commit's address.

        Args:
            files: Files under the telemetry folder of `runs/`.

        Raises:
            LabError: If pyotter refuses a telemetry file, or the upload fails. The files stay where they are.
        """
        for path in files:
            if path.name.endswith(TELEMETRY_SUFFIX):
                self.check(path)
        patterns = [path.relative_to(RUNS).as_posix() for path in files]
        with _hub(self.repo):
            commit = self.api.upload_folder(
                repo_id=self.repo, repo_type=DATASET, folder_path=str(RUNS), allow_patterns=patterns,
                commit_message=message,
            )
        return commit.commit_url

    def file_outside_run(self, path: Path, scenarios: list[Entry]) -> list[Path]:
        """File telemetry driven outside the cluster under its scenario, and evaluate it.

        Returns:
            The telemetry and evaluation files under `runs/`, ready to upload.

        Raises:
            LabError: If pyotter refuses the file, or its scenario is not in the library.
        """
        telemetry = self.check(path)
        scenario = _scenario_of(telemetry, scenarios, path)
        driven = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = self.telemetry_path(scenario.label, f"{driven}-local")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        return [target, self.evaluate(target)]

    def pull(self, scenario: str = "") -> list[RunEntry]:
        """Download every run, or those of the scenarios whose label starts with `scenario`, and check each.

        Raises:
            LabError: If a download fails, or pyotter refuses a downloaded telemetry file.
        """
        with _hub(self.repo):
            snapshot_download(self.repo, repo_type=DATASET, local_dir=RUNS, allow_patterns=[f"{TELEMETRY}/{scenario}*/*"])
        runs = self.local(scenario)
        for run in runs:
            self.check(run.local)
        return runs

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


def _scenario_of(telemetry: DrivingScenarioTelemetry, scenarios: list[Entry], path: Path) -> Entry:
    fingerprint = telemetry.scenario_fingerprint
    if not fingerprint:
        raise LabError(f"{path} does not name the scenario it was driven from.",
                       "Drive a stored scenario: telemetry records the scenario's fingerprint.")
    for entry in scenarios:
        if fingerprint.startswith(entry.short):
            return entry
    raise LabError(f"The scenario of {path} ({fingerprint[:SHORT]}) is not in the library.",
                   "Add it first with `uv run otter scenario push SCENARIO`.")


def _is_fingerprint_prefix(text: str) -> bool:
    return len(text) >= SHORTEST_PREFIX and all(character in string.hexdigits for character in text)


def _matches(entry: Entry, reference: str) -> bool:
    if reference in (entry.name, entry.label):
        return True
    if not _is_fingerprint_prefix(reference):
        return False
    reference = reference.lower()
    if len(reference) > SHORT and entry.fingerprint:
        return entry.fingerprint.startswith(reference)
    return entry.short.startswith(reference[:SHORT])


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
