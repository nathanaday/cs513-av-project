"""The lab's commands.

    carla-server [start|status|stop]      the CARLA server job on the cluster
    otter-drive SCENARIO ...              queue drives on that server
    otter-drive SCENARIO ... --shards     queue drives in parallel shards, each with a server of its own
    otter TYPE VERB                       make, list, show, push and pull the library's files
    otter-check                           what is set up, and what is missing
"""

from __future__ import annotations

import argparse
import functools
import shutil
import sys
from pathlib import Path

from huggingface_hub import HfApi

from pyotter.modules.driver import StoredKind

from . import build, container, drive, server, shard, slurm, study
from . import otter as files_command
from .console import FAIL, NOTE, OK, LabError, console, next_steps, show_error, table
from .library import TELEMETRY, Entry, Library, RunLibrary, web_address
from .settings import SETTINGS, relative

INTERRUPTED = 130
RENDER_HINT = ("Stop it with `uv run carla-server stop`, which fails the drives still queued on it, "
               "then start one that renders with `uv run carla-server --render`.")


def command(run):
    """Make a command of a function: report a `LabError` in one line, and exit quietly on Ctrl-C."""

    @functools.wraps(run)
    def entry() -> None:
        try:
            sys.exit(run(sys.argv[1:]) or 0)
        except LabError as error:
            show_error(error)
            sys.exit(1)
        except KeyboardInterrupt:
            console.print()
            sys.exit(INTERRUPTED)

    return entry


def _parse(parser: argparse.ArgumentParser, argv: list[str], default: str) -> argparse.Namespace:
    """Parse, taking `default` as the action when none is named."""
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help"):
        argv = [default] + argv
    return parser.parse_args(argv)


# carla-server

@command
def carla_server(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="carla-server", description="Run a CARLA server as a job on the cluster.")
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="queue a server and wait until it answers (the default)")
    start.add_argument("--time", help=f"how long to keep it, as H:MM:SS (default {SETTINGS.slurm.server.time})")
    start.add_argument("--render", action="store_true",
                       help="render the world, so that drives can be recorded with `otter-drive --record`; "
                            "drives run slower on it")
    actions.add_parser("status", help="say where the server stands")
    actions.add_parser("stop", help="end the server")
    args = _parse(parser, argv, "start")
    slurm.require()
    if args.action == "status":
        return _server_status()
    if args.action == "stop":
        return _server_stop()
    return _server_start(args.time, args.render)


def _server_start(time: str | None, render: bool) -> int:
    job = server.live_job()
    if job is not None:
        if render and not server.renders():
            raise LabError(f"The CARLA server here (job {job.job_id}) does not render.", RENDER_HINT)
        console.print(f"{NOTE} A CARLA server is already here: job {job.job_id}.")
        job_id = job.job_id
    else:
        container.prepare_storage()
        job_id = slurm.submit("otter-carla", "server", ["serve", "--render"] if render else ["serve"], time=time)
        server.remember(job_id, render)
        console.print(f"{OK} Queued the CARLA server as job [bold]{job_id}[/bold].")
    log = relative(slurm.log_path(job_id))
    try:
        with console.status("waiting in the queue") as spinner:
            status = server.wait_until_ready(job_id, on_change=spinner.update)
    except KeyboardInterrupt:
        console.print(f"{NOTE} Stopped watching. Job {job_id} goes on without you.")
        next_steps([("Look again", "uv run carla-server status"), ("Log", f"tail -f {log}")])
        return INTERRUPTED
    left = slurm.find(job_id).left
    console.print(f"{OK} CARLA is ready on [bold]{status.host}:{status.port}[/bold]{_rendering()}, with {left} left.")
    next_steps([
        ("Drive", "uv run otter-drive SCENARIO --record" if server.renders() else "uv run otter-drive SCENARIO"),
        ("Scenarios", "uv run otter scenario list"),
        ("Stop", "uv run carla-server stop"),
        ("Log", f"tail -f {log}"),
    ])
    return 0


def _server_status() -> int:
    job = server.live_job()
    if job is None:
        console.print(f"{NOTE} No CARLA server is running.")
        last = server.last_job_id()
        if last and server.read_status(last).phase == server.FAILED:
            console.print(f"  [dim]The last one (job {last}) failed: {server.read_status(last).detail} "
                          f"Its log is {relative(slurm.log_path(last))}.[/dim]")
        next_steps([("Start one", "uv run carla-server")])
        return 1
    status = server.read_status(job.job_id)
    line = server.describe(job, status)
    mark = OK if status.phase == server.READY else NOTE
    console.print(f"{mark} Job {job.job_id}: {line}{_rendering()}, with {job.left} left.")
    return 0


def _rendering() -> str:
    """What to add to a line about the server when it renders."""
    return ", rendering" if server.renders() else ""


def _server_stop() -> int:
    job = server.live_job()
    if job is None:
        console.print(f"{NOTE} No CARLA server is running.")
        return 0
    slurm.cancel(job.job_id)
    console.print(f"{OK} Stopped the CARLA server (job {job.job_id}). Drives still queued on it will fail.")
    return 0


# otter-drive

@command
def otter_drive(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="otter-drive",
        description="Queue one drive per scenario on the running CARLA server, or with --shards in "
                    f"parallel jobs that each start their own. Telemetry goes to runs/{TELEMETRY}/ and to the library.",
    )
    parser.add_argument("scenarios", nargs="*", metavar="SCENARIO",
                        help="a name or fingerprint from the library, or a stored scenario's manifest "
                             "(added to the library first)")
    parser.add_argument("--study", nargs="*", metavar="NAME",
                        help="the scenario files study.lock names: all of them, or those of the study scenarios "
                             f"named ({', '.join(study.names())})")
    parser.add_argument("--new", action="store_true",
                        help="leave out the scenarios that already have a run, here or in the library")
    parser.add_argument("--limit", type=int, metavar="N", help="queue only the first N of them, as a trial")
    parser.add_argument("--shards", action="store_true",
                        help="split the scenarios into shards and queue a job for each, which starts a CARLA "
                             "server of its own and drives its scenarios one after another; needs no carla-server")
    parser.add_argument("--shard-size", type=int, metavar="N",
                        help=f"with --shards, the scenarios in one shard (default {SETTINGS.shards.size})")
    parser.add_argument("--parallel", type=int, metavar="N",
                        help=f"with --shards, the shards that run at once (default {SETTINGS.shards.parallel})")
    parser.add_argument("--time", help=f"time limit of each drive, as H:MM:SS (default {SETTINGS.slurm.drive.time}, "
                                       f"or {SETTINGS.slurm.record.time} with --record), or with --shards of "
                                       f"each shard (default {SETTINGS.slurm.shard.time})")
    parser.add_argument("--record", action="store_true",
                        help="also record the hood camera to RUN-hood.mp4 beside the telemetry; "
                             "needs a server started with `carla-server --render`, or --shards")
    parser.add_argument("--hud", action="store_true",
                        help="with --record, also write RUN-hood-hud.mp4, the video with the run's telemetry drawn over it")
    args = parser.parse_args(argv)
    if args.hud and not args.record:
        parser.error("--hud needs --record")
    if not args.scenarios and args.study is None:
        parser.error("name a SCENARIO, or give --study")
    for option, value in (("--shard-size", args.shard_size), ("--parallel", args.parallel), ("--limit", args.limit)):
        if value is not None and value < 1:
            parser.error(f"{option} must be 1 or more")
    if not args.shards and (args.shard_size or args.parallel):
        parser.error("--shard-size and --parallel need --shards")
    slurm.require()
    job = None
    if not args.shards:
        job = server.live_job()
        if job is None:
            start = "uv run carla-server --render" if args.record else "uv run carla-server"
            raise LabError("No CARLA server is running.",
                           f"Start one with `{start}`, or give --shards to drive without one.")
        if args.record and not server.renders():
            raise LabError(f"The CARLA server here (job {job.job_id}) does not render, and a camera would crash it.",
                           RENDER_HINT)
    library = Library()
    entries = [_entry_for(library, reference) for reference in args.scenarios]
    if args.study is not None:
        entries += _study_entries(library, args.study)
    if args.new:
        driven = _driven()
        asked = len(entries)
        entries = [entry for entry in entries if entry.label not in driven]
        console.print(f"{NOTE} {asked - len(entries)} of {asked} already have a run and are left out.")
        if not entries:
            return 0
    if args.limit is not None:
        entries = entries[:args.limit]
    if args.shards:
        return _queue_shards(library, entries, args)
    with console.status("fetching the scenario files"):
        files = [library.pull(entry) for entry in entries]

    queued = table("job", "scenario", "fingerprint")
    job_ids = []
    for entry, file in zip(entries, files):
        job_id = drive.submit(file, entry.label, job.job_id, time=args.time, record=args.record, hud=args.hud)
        job_ids.append(job_id)
        queued.add_row(f"[bold]{job_id}[/bold]", entry.name, entry.short)
    console.print(f"{OK} Queued {len(job_ids)} on the CARLA server (job {job.job_id}). They run one at a time.")
    console.print()
    console.print(queued)
    results = relative(RunLibrary.telemetry_path(entries[0].label, "RUN").parent)
    steps = [
        ("Watch", f"tail -f {relative(slurm.log_path(job_ids[0]))}"),
        ("Queue", "squeue --me"),
        ("Results", f"{results}/"),
    ]
    if args.record:
        steps.append(("Video", f"{results}/RUN-hood.mp4, and in the library"))
    steps.append(("Library", web_address(SETTINGS.repo)))
    next_steps(steps)
    return 0


def _queue_shards(library: Library, entries: list[Entry], args: argparse.Namespace) -> int:
    """Split the scenarios into shards and queue them as one array.

    Raises:
        LabError: If several shards would each fetch the toolchain image.
    """
    size = args.shard_size or SETTINGS.shards.size
    parallel = args.parallel or SETTINGS.shards.parallel
    count = -(-len(entries) // size)
    container.prepare_storage()
    if count > 1 and not container.image_path().exists():
        raise LabError(
            f"The toolchain image is not fetched yet, and {count} shards would each fetch it.",
            f"Queue one shard first, which fetches it: add `--limit {min(3, size)}` to this command.",
        )
    with console.status("fetching the scenario files"):
        files = [library.pull(entry) for entry in entries]
    batch = shard.Batch.of([(entry.label, file) for entry, file in zip(entries, files)], size, args.record, args.hud)
    batch.save()
    job_id = shard.submit(batch, parallel, time=args.time)
    at_once = f", {min(parallel, count)} at a time" if count > 1 else ""
    console.print(f"{OK} Queued {len(entries)} scenarios in {count} {'shards' if count > 1 else 'shard'} as job "
                  f"[bold]{job_id}[/bold]{at_once}. Each shard starts a CARLA server of its own.")
    console.print()
    queued = table("shard", "scenarios", "first", "last")
    by_label = {entry.label: entry for entry in entries}
    for number, scenarios in enumerate(batch.shards, start=1):
        first, last = by_label[scenarios[0][0]], by_label[scenarios[-1][0]]
        queued.add_row(f"[bold]{number}[/bold]", str(len(scenarios)), first.name, last.name)
    console.print(queued)
    logs = relative(slurm.log_path(f"{job_id}_1").parent)
    steps = [
        ("Watch", f"tail -f {logs}/{job_id}_1.log"),
        ("Queue", "squeue --me"),
        ("Outcome", f'grep -h "done:" {logs}/{job_id}_*.log'),
        ("Cancel", f"scancel {job_id}"),
        ("Results", f"{relative(RunLibrary.telemetry_path(entries[0].label, 'RUN').parent.parent)}/"),
        ("Library", web_address(SETTINGS.repo)),
    ]
    next_steps(steps)
    return 0


def _study_entries(library: Library, names: list[str]) -> list[Entry]:
    """The scenario files `study.lock` names, as the library keeps them: all, or those of the study scenarios named.

    Raises:
        LabError: If the study has no scenario of a name, or the library lacks a file the lock names.
    """
    unknown = [name for name in names if study.scenario(name) is None]
    if unknown:
        raise LabError(f"The study has no scenario named {', '.join(unknown)}.", f"Use any of {', '.join(study.names())}.")
    labels = study.locked()
    if names:
        starts = tuple(f"{build.forecast_name(name)}-seed" for name in names)
        labels = [label for label in labels if label.startswith(starts)]
    kept = {entry.label: entry for entry in library.entries(StoredKind.SCENARIO)}
    missing = [label for label in labels if label not in kept]
    if missing:
        raise LabError(
            f"The library lacks {len(missing)} of the {len(labels)} scenario files study.lock names, such as {missing[0]}.",
            "On the machine that made them, run `uv run otter scenario push`.",
        )
    return [kept[label] for label in labels]


def _driven() -> set[str]:
    """The labels of the scenarios that have a run, here or in the library."""
    runs = RunLibrary()
    return {run.scenario for run in runs.local() + runs.runs()}


def _entry_for(library: Library, reference: str) -> Entry:
    """The scenario in the library a reference means. A file, or a scenario only here, is added to the library first."""
    path = Path(reference)
    if not path.is_file():
        entry = library.resolve(StoredKind.SCENARIO, reference)
        if entry.local.is_file():
            path = entry.local
        else:
            return entry
    entry, added = library.push(path, StoredKind.SCENARIO)
    if added:
        console.print(f"{OK} Added {entry.label} to the scenario library.")
    return entry


# otter

@command
def otter(argv: list[str]) -> int:
    return files_command.main(argv)


# otter-check

@command
def otter_check(argv: list[str]) -> int:
    argparse.ArgumentParser(prog="otter-check", description="Check what the lab commands need.").parse_args(argv)
    checks = [_check_login(), _check_repo(SETTINGS.repo)]
    on_cluster = shutil.which("sbatch") is not None
    if on_cluster:
        checks += [_check_storage(), _check_image(), _check_server()]
    failed = 0
    for passed, line, hint in checks:
        console.print(f"{OK if passed else FAIL} {line}")
        if hint:
            console.print(f"  [dim]{hint}[/dim]")
        failed += not passed
    if not on_cluster:
        console.print(f"{NOTE} No Slurm here, so carla-server and otter-drive are for the cluster. "
                      "The library commands work.")
    return 1 if failed else 0


def _check_login() -> tuple[bool, str, str]:
    try:
        user = HfApi().whoami()["name"]
    except OSError:
        return False, "Hugging Face: not logged in", "Run `uv run hf auth login` with a token that can write."
    return True, f"Hugging Face: logged in as {user}", ""


def _check_repo(repo: str) -> tuple[bool, str, str]:
    try:
        HfApi().repo_info(repo, repo_type="dataset")
    except OSError:
        return False, f"{repo}: missing, or hidden from your login", \
            f"To create it: `uv run hf repos create {repo} --repo-type dataset`."
    return True, f"{repo}: reachable", ""


def _check_storage() -> tuple[bool, str, str]:
    try:
        folder = container.prepare_storage()
    except LabError as error:
        return False, str(error), error.hint
    return True, f"Image folder: {folder}", ""


def _check_image() -> tuple[bool, str, str]:
    image = container.image_path()
    if image.exists():
        return True, f"Toolchain image: {image.name}", ""
    return True, "Toolchain image: not fetched yet", \
        "The first `uv run carla-server` or the first shard fetches it, which takes a while."


def _check_server() -> tuple[bool, str, str]:
    job = server.live_job()
    if job is None:
        return True, "CARLA server: not running", "Start one with `uv run carla-server`."
    return True, f"CARLA server: job {job.job_id}, {server.describe(job, server.read_status(job.job_id))}", ""
