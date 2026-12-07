"""The `otter` command: make, list, show, push and pull every kind of file in the library.

    otter                                  what each kind of file is
    otter forecast|spawns|route|scenario   make, list, show, card, push, pull
    otter run                              list, show, card, push, pull
    otter study check                      whether each study scenario's routes show its story

Every file has a card beside it: a PNG of what it holds, NAME.SHORT.png.
"""

from __future__ import annotations

import argparse
import string
from pathlib import Path

from pyotter import Driver, World
from pyotter.modules.driver import StoredKind
from pyotter.modules.driver.scenario_store import PARTITION
from pyotter.modules.planner import RouteMode

from . import admission, build, cards, report, study
from .console import NOTE, OK, LabError, console, next_steps, plural, size_text, table
from .library import (
    SHORT, TELEMETRY, TELEMETRY_SUFFIX, TYPES, Entry, Library, NoMatch, RunLibrary, card_for, check_file, read, type_name,
    web_address,
)
from .settings import RUNS, SETTINGS, relative

# What each kind of file holds, in the order the data flows.
ABOUT = {
    "forecast": "What could happen, and the time of day",
    "spawns": "What does happen in one run of a forecast",
    "route": "Where to drive and how fast",
    "scenario": "One drive: forecast, spawns, route, driver",
    "run": "What happened: telemetry and its evaluation",
}
VERBS = {
    "make": "make files from the named forecasts",
    "list": "every file, here and in the library",
    "show": "what one file holds",
    "card": "draw the cards files here lack, or draw again the ones named",
    "push": "add files to the library (all new ones by default)",
    "pull": "download files from the library",
}


def parser() -> argparse.ArgumentParser:
    """The `otter` command's parser. Each subcommand stores the function that runs it as `run`."""
    top = argparse.ArgumentParser(prog="otter", description="Make, list, show, push and pull the library's files.")
    types = top.add_subparsers(dest="type", required=True, metavar="TYPE")
    for name in TYPES:
        _add_store_type(types, name)
    _add_run_type(types)
    _add_study_type(types)
    return top


def _add_store_type(types, name: str) -> None:
    kind = TYPES[name]
    verbs = types.add_parser(name, help=ABOUT[name]).add_subparsers(dest="verb", required=True, metavar="VERB")
    make = verbs.add_parser("make", help=VERBS["make"])
    make.add_argument("forecasts", nargs="*", metavar="FORECAST",
                      help=f"named forecasts (default all of pyotter's: {', '.join(World.forecast_names())}) "
                           f"or study scenarios ({', '.join(study.names())})")
    make.add_argument("--study", action="store_true", help="every scenario of the study in study.yaml")
    if kind in (StoredKind.SPAWNS, StoredKind.SCENARIO):
        make.add_argument("--seed", dest="seeds", nargs="+", type=int, metavar="N",
                          help=f"seeds to roll with (default {_span(SETTINGS.build.seeds)}, "
                               f"and {_span(study.seeds())} for a study scenario)")
    if kind in (StoredKind.ROUTE, StoredKind.SCENARIO):
        make.add_argument("--mode", dest="modes", nargs="+", choices=[mode.value for mode in RouteMode],
                          help="how to choose the route (default all three, and "
                               f"{' and '.join(mode.value for mode in study.modes())} for a study scenario)")
    make.set_defaults(run=_make, kind=kind)
    listing = verbs.add_parser("list", help=VERBS["list"])
    listing.add_argument("--here", action="store_true", help="only the files in runs/, without asking the library")
    listing.set_defaults(run=_list, kind=kind)
    show = verbs.add_parser("show", help=VERBS["show"])
    show.add_argument("reference", metavar=name.upper(), help="a name, a fingerprint, or a file")
    show.set_defaults(run=_show, kind=kind)
    card = verbs.add_parser("card", help=VERBS["card"])
    card.add_argument("references", nargs="*", metavar=name.upper(), help="names, fingerprints or files here")
    card.set_defaults(run=_card, kind=kind)
    push = verbs.add_parser("push", help=VERBS["push"])
    push.add_argument("references", nargs="*", metavar=name.upper(), help="names, fingerprints or files here")
    push.set_defaults(run=_push, kind=kind)
    pull = verbs.add_parser("pull", help=VERBS["pull"])
    pull.add_argument("references", nargs="+", metavar=name.upper(), help="names or fingerprints in the library")
    pull.set_defaults(run=_pull, kind=kind)


def _add_run_type(types) -> None:
    verbs = types.add_parser("run", help=ABOUT["run"]).add_subparsers(dest="verb", required=True, metavar="VERB")
    listing = verbs.add_parser("list", help=VERBS["list"])
    listing.add_argument("scenario", nargs="?", default="", metavar="SCENARIO", help="only the runs of this scenario")
    listing.add_argument("--here", action="store_true", help="only the runs in runs/, without asking the library")
    listing.set_defaults(run=_run_list)
    show = verbs.add_parser("show", help=VERBS["show"])
    show.add_argument("reference", metavar="RUN", help="the start of a run id")
    show.set_defaults(run=_run_show)
    card = verbs.add_parser("card", help=VERBS["card"])
    card.add_argument("references", nargs="*", metavar="RUN", help="the starts of run ids here")
    card.set_defaults(run=_run_card)
    push = verbs.add_parser("push", help="add runs to the library: every new local run, or telemetry files driven elsewhere")
    push.add_argument("files", nargs="*", type=Path, metavar="TELEMETRY")
    push.set_defaults(run=_run_push)
    pull = verbs.add_parser("pull", help=VERBS["pull"])
    pull.add_argument("scenario", nargs="?", default="", metavar="SCENARIO", help="only the runs of this scenario")
    pull.set_defaults(run=_run_pull)


def _add_study_type(types) -> None:
    verbs = types.add_parser("study", help="The study's scenarios").add_subparsers(dest="verb", required=True,
                                                                                  metavar="VERB")
    check = verbs.add_parser("check", help="plan each scenario and say whether its routes show its story")
    check.add_argument("scenarios", nargs="*", metavar="SCENARIO", help=f"default all: {', '.join(study.names())}")
    check.set_defaults(run=_study_check)
    lock = verbs.add_parser("lock", help="make every scenario of the study and pin the study to those files, "
                                         "in study.lock")
    lock.set_defaults(run=_study_lock)


def _span(seeds) -> str:
    """Seeds as `1 to 5` when they are consecutive, or else listed."""
    seeds = list(seeds)
    if len(seeds) > 2 and seeds == list(range(seeds[0], seeds[0] + len(seeds))):
        return f"{seeds[0]} to {seeds[-1]}"
    return " ".join(str(seed) for seed in seeds)


def main(argv: list[str], library: Library | None = None, runs: RunLibrary | None = None) -> int:
    """Run one `otter` command. With no arguments, say what each kind of file is."""
    if not argv:
        overview()
        return 0
    args = parser().parse_args(argv)
    args.library = library or Library()
    args.runs = runs or RunLibrary()
    return args.run(args)


def overview() -> None:
    kinds = table("type", "what it holds", "kept in")
    for name, about in ABOUT.items():
        folder = TELEMETRY if name == "run" else f"{PARTITION}/{TYPES[name].value}"
        kinds.add_row(f"[bold]{name}[/bold]", about, f"runs/{folder}/")
    console.print(kinds)
    console.print()
    verbs = table("verb", "does")
    for verb, does in VERBS.items():
        verbs.add_row(f"[bold]{verb}[/bold]", does)
    console.print(verbs)
    next_steps([
        ("Make", "uv run otter scenario make heavy-rain --seed 1"),
        ("Look", "uv run otter scenario list"),
        ("Share", "uv run otter scenario push"),
        ("Help", "uv run otter TYPE VERB --help"),
        ("Guides", "guides/README.md"),
    ])


# forecast, spawns, route, scenario

def _make(args) -> int:
    kind = args.kind
    forecasts = args.forecasts + (study.names() if args.study else []) or World.forecast_names()
    build.require_forecasts(forecasts)
    seeds = getattr(args, "seeds", None)
    modes = [RouteMode(mode) for mode in getattr(args, "modes", None) or []] or None
    with console.status("making"):
        paths = _made(kind, forecasts, seeds, modes)
    listing = table(type_name(kind), "fingerprint", "size")
    for path in paths:
        entry = Entry.parse(kind, path.name, path.stat().st_size)
        listing.add_row(entry.name, entry.short, size_text(entry.size))
    console.print(listing)
    console.print(f"{OK} Made {plural(len(paths), type_name(kind) + ' file')}, each with its card, "
                  f"in {relative(RUNS / PARTITION / kind.value)}/")
    next_steps([("Look", f"uv run otter {type_name(kind)} show {Entry.parse(kind, paths[0].name).name}"),
                ("Card", relative(cards.card_path(paths[0]))),
                ("Share", f"uv run otter {type_name(kind)} push")])
    return 0


def _made(kind: StoredKind, forecasts: list[str], seeds: list[int] | None,
          modes: list[RouteMode] | None) -> list[Path]:
    """Make the files of one kind. Seeds and modes not given are each forecast's defaults."""
    if kind == StoredKind.FORECAST:
        return [build.make_forecast(forecast) for forecast in forecasts]
    if kind == StoredKind.SPAWNS:
        return [build.make_spawns(forecast, seed)
                for forecast in forecasts for seed in seeds or build.default_seeds(forecast)]
    if kind == StoredKind.ROUTE:
        return [build.make_route(forecast, mode)
                for forecast in forecasts for mode in modes or build.default_modes(forecast)]
    return [item.path for item in build.build(forecasts, seeds, modes=modes)]


def _list(args) -> int:
    kind, name = args.kind, type_name(args.kind)
    listed = args.library.listing(kind, library=not args.here)
    if not listed:
        console.print(f"{NOTE} No {name} files {'here' if args.here else 'here or in the library'} yet.")
        next_steps([("Make some", f"uv run otter {name} make")])
        return 0
    columns = ["here"] if args.here else ["here", "library"]
    listing = table(name, "fingerprint", "size", *columns)
    for item in listed:
        marks = [_mark(item.here)] if args.here else [_mark(item.here), _mark(item.in_library)]
        listing.add_row(item.entry.name, item.entry.short, size_text(item.entry.size), *marks)
    console.print(listing)
    steps = [("Look", f"uv run otter {name} show {name.upper()}")]
    if any(item.here and not item.in_library for item in listed) and not args.here:
        steps.append(("Share the new ones", f"uv run otter {name} push"))
    next_steps(steps)
    return 0


def _show(args) -> int:
    kind = args.kind
    path = _path_of(args.library, kind, args.reference)
    content = read(path, kind)
    if kind == StoredKind.FORECAST:
        console.print(report.forecast_facts(content))
    elif kind == StoredKind.SPAWNS:
        console.print(report.spawns_facts(content, _forecast_named(args.library, content.probabilities_hash)))
    elif kind == StoredKind.ROUTE:
        console.print(report.route_facts(content, _forecast_named(args.library, content.forecast_hash)))
    else:
        console.print(report.scenario_facts(content))
    console.print(f"  [dim]file[/dim]  {relative(path)}")
    _print_card(path)
    return 0


def _card(args) -> int:
    kind, library = args.kind, args.library
    if args.references:
        paths = [_local_path(library, kind, reference) for reference in args.references]
    else:
        paths = [entry.local for entry in library.local(kind) if not cards.card_path(entry.local).is_file()]
        if not paths:
            console.print(f"{OK} Every {type_name(kind)} file here has its card.")
            return 0
    return _draw_cards(paths, redraw=bool(args.references))


def _draw_cards(paths: list[Path], redraw: bool) -> int:
    """Draw the cards of files, and say where each went or why it could not be drawn.

    A file whose card cannot be drawn, such as one pyotter refuses, is noted and skipped.
    """
    with console.status("drawing"):
        drawn = [(path, *_drawn(path, redraw)) for path in paths]
    for path, card, problem in drawn:
        if card is None:
            console.print(f"{NOTE} No card for {relative(path)}: {problem}")
        else:
            console.print(f"{OK} {relative(card)}")
    return 0


def _drawn(path: Path, redraw: bool) -> tuple[Path | None, str]:
    """A file's card, or None and the reason it could not be drawn."""
    try:
        card = card_for(path, redraw=redraw)
    except LabError as error:
        return None, str(error)
    if card is None:
        return None, "its forecast is not here."
    return card, ""


def _print_card(path: Path) -> None:
    card = cards.card_path(path)
    if card.is_file():
        console.print(f"  [dim]card[/dim]  {relative(card)}")


def _push(args) -> int:
    kind, name, library = args.kind, type_name(args.kind), args.library
    if args.references:
        paths = [_local_path(library, kind, reference) for reference in args.references]
    else:
        paths = [entry.local for entry in library.unpushed(kind)]
        if not paths:
            console.print(f"{OK} The library already has every {name} file here.")
            return 0
    size = SETTINGS.push_batch
    for start in range(0, len(paths), size):
        for entry, added in library.push_many(paths[start:start + size], kind):
            if added:
                console.print(f"{OK} Added [bold]{entry.name}[/bold]  {entry.short}")
            else:
                console.print(f"{NOTE} Already in the library: [bold]{entry.name}[/bold]  {entry.short}")
    next_steps([("Library", web_address(library.repo))])
    return 0


def _pull(args) -> int:
    for reference in args.references:
        console.print(f"{OK} {relative(args.library.pull(args.kind, reference))}")
    return 0


def _forecast_named(library: Library, forecast_hash: str) -> str:
    """The forecast file here with this forecast hash, or the start of the hash when there is none."""
    for entry in library.local(StoredKind.FORECAST):
        if check_file(entry.local, StoredKind.FORECAST).forecast_hash() == forecast_hash:
            return entry.label
    return f"a forecast not here (hash {forecast_hash[:12]})"


def _path_of(library: Library, kind: StoredKind, reference: str) -> Path:
    """The file a reference means: a path, or a file here, or one pulled from the library."""
    path = Path(reference)
    if path.is_file():
        return path
    try:
        return library.resolve(kind, reference, library=False).local
    except NoMatch:
        return library.pull(kind, reference)


def _local_path(library: Library, kind: StoredKind, reference: str) -> Path:
    """The file here that a reference means: a path, or a name or fingerprint of a file in runs/."""
    path = Path(reference)
    if path.is_file():
        return path
    return library.resolve(kind, reference, library=False).local


def _mark(present: bool) -> str:
    return OK if present else "[dim]-[/dim]"


# study

def _study_check(args) -> int:
    names = args.scenarios or study.names()
    unknown = [name for name in names if study.scenario(name) is None]
    if unknown:
        raise LabError(f"The study has no scenario named {', '.join(unknown)}.", f"Use any of {', '.join(study.names())}.")
    listing = table("scenario", "map", "condition", "story", "naive", "risk-aware", "shows its story")
    failed = 0
    with console.status("planning"):
        for name in names:
            found = admission.check(study.scenario(name), build.planner_of(name))
            failed += bool(found.problems)
            listing.add_row(f"[bold]{name}[/bold]", found.scenario.trip.template, found.scenario.condition,
                            found.scenario.story.value, report.planned_text(found.naive, found.roads[0]),
                            report.planned_text(found.aware, found.roads[1], found.slowed),
                            OK if not found.problems else "\n".join(found.problems))
    console.print(listing)
    if failed:
        console.print(f"{NOTE} {plural(failed, 'scenario')} would be refused. Change the forecast in study.yaml.")
        return 1
    console.print(f"{OK} Every scenario shows its story.")
    next_steps([("Make", "uv run otter scenario make --study")])
    return 0


def _study_lock(args) -> int:
    before = set(study.locked()) if study.LOCK.is_file() else set()
    with console.status("making"):
        labels = [Entry.parse(StoredKind.SCENARIO, item.path.name).label for item in build.build(study.names())]
    study.write_lock(labels)
    changed = len(set(labels) - before)
    console.print(f"{OK} Pinned the study to {plural(len(labels), 'scenario')} in {relative(study.LOCK)}: "
                  f"{changed} new, {len(labels) - changed} as before.")
    next_steps([("Share the files", "uv run otter scenario push"),
                ("Share the list", f"git add {relative(study.LOCK)} && git commit && git push"),
                ("Drive, on CARC", "uv run otter-drive --study --new")])
    return 0


# run

def _run_list(args) -> int:
    scenario = _run_filter(args)
    here = {(run.scenario, run.run_id): run for run in args.runs.local(scenario)}
    remote = {} if args.here else {(run.scenario, run.run_id): run for run in args.runs.runs(scenario)}
    keys = sorted(set(here) | set(remote))
    if not keys:
        console.print(f"{NOTE} No runs{' of ' + scenario if scenario else ''} yet.")
        next_steps([("Drive one", "uv run otter-drive SCENARIO")])
        return 0
    columns = ["here"] if args.here else ["here", "library"]
    listing = table("scenario", "run", "size", *columns)
    for key in keys:
        run = here.get(key) or remote[key]
        marks = [_mark(key in here)] if args.here else [_mark(key in here), _mark(key in remote)]
        listing.add_row(run.scenario, run.run_id, size_text(run.size), *marks)
    console.print(listing)
    next_steps([("Download", "uv run otter run pull [SCENARIO]"), ("Look", "uv run otter run show RUN")])
    return 0


def _run_show(args) -> int:
    run = args.runs.resolve(args.reference)
    telemetry = args.runs.read_result(run.local)
    console.print(report.run_facts(telemetry, Driver.evaluate(telemetry)))
    console.print(f"  [dim]file[/dim]  {relative(run.local)}")
    for path in RunLibrary.run_files(run.local):
        _print_card(path)
    for video in RunLibrary.videos(run.local):
        console.print(f"  [dim]video[/dim] {relative(video)}")
    return 0


def _run_card(args) -> int:
    runs = args.runs
    if args.references:
        paths = []
        for reference in args.references:
            paths += RunLibrary.run_files(runs.resolve(reference).local)
    else:
        paths = _without_cards(runs)
        if not paths:
            console.print(f"{OK} Every run here has its card.")
            return 0
    return _draw_cards(paths, redraw=bool(args.references))


def _run_push(args) -> int:
    runs = args.runs
    if args.files:
        scenarios = args.library.entries(StoredKind.SCENARIO)
        filed = []
        for path in args.files:
            if not path.is_file():
                raise LabError(f"There is no file {path}.")
            filed += runs.file_outside_run(path, scenarios)
        address = runs.upload(filed, f"Add {len(args.files)} runs driven outside the cluster")
        console.print(f"{OK} Added {plural(len(args.files), 'run')}: {address}")
        return 0
    missing = _without_cards(runs)
    if missing:
        _draw_cards(missing, redraw=False)
    pending = runs.pending()
    if not pending:
        console.print(f"{OK} The library already has every run here.")
        return 0
    address = runs.upload(pending, f"Add {len(pending)} result files")
    console.print(f"{OK} Uploaded {plural(len(pending), 'file')}: {address}")
    return 0


def _run_pull(args) -> int:
    scenario = _run_filter(args)
    pulled = args.runs.pull(scenario)
    console.print(f"{OK} {plural(len(pulled), 'run')} in {relative(RUNS / TELEMETRY)}/")
    next_steps([("Look", "uv run otter run list --here"),
                ("Evaluate", f"uv run python -m pyotter evaluate {relative(RUNS / TELEMETRY)}/*/*{TELEMETRY_SUFFIX}")])
    return 0


def _without_cards(runs: RunLibrary) -> list[Path]:
    """The telemetry and evaluation files here that have no card yet."""
    files = [path for run in runs.local() for path in RunLibrary.run_files(run.local)]
    return [path for path in files if not cards.card_path(path).is_file()]


def _run_filter(args) -> str:
    """Run folders carry only the short fingerprint. Resolve a longer digest against the manifests."""
    reference = args.scenario
    if SHORT < len(reference) <= 64 and all(c in string.hexdigits for c in reference):
        return args.library.resolve(StoredKind.SCENARIO, reference, library=not getattr(args, "here", False)).label
    return reference
