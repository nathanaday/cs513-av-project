"""Command line for pyotter: drive a scenario on a CARLA server, and evaluate its telemetry.

    python -m pyotter drive runs/v1/scenarios/NAME.SHORT.json
    python -m pyotter drive runs/v1/scenarios/NAME.SHORT.json --record
    python -m pyotter video runs/v1/scenarios/NAME.SHORT.json --hud
    python -m pyotter evaluate runs/*-telemetry.json.gz
    python -m pyotter export-map Town05_Opt town05
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .core.models.world_road_graph import TEMPLATES
from .core.utilities.config import CONFIG
from .modules.driver.driver import Driver
from .modules.driver.models.driving_safety_evaluation import DrivingSafetyEvaluation
from .modules.driver.models.driving_scenario_telemetry import DrivingScenarioTelemetry
from .modules.driver.models.scenario_manifest import SHORT
from .modules.driver.scenario_store import ScenarioStore


def main(argv: list[str] | None = None) -> int:
    """Run one command.

    Returns:
        The exit status: 0, or 1 when `evaluate` finds a breached requirement
        or `video` finds no ffmpeg.
    """
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "wait":
        return _wait(args)
    if args.command == "export-map":
        return _export_map(args)
    if args.command in ("drive", "video"):
        if args.output and len(args.scenarios) > 1 and args.output.suffix and not args.output.is_dir():
            parser.error("with several scenarios, --output must be a folder")
        targets = [_telemetry_path(path, args.output) for path in args.scenarios]
        if len(set(targets)) != len(targets):
            parser.error("these scenarios share an output filename; drive each with its own --output")
    if args.command == "drive":
        return _drive(args)
    if args.command == "video":
        return _video(args)
    return _evaluate(args)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pyotter", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"pyotter {CONFIG.version}")
    commands = parser.add_subparsers(dest="command", required=True)

    drive = commands.add_parser("drive", help="drive stored scenarios on a running CARLA server and save their telemetry")
    _add_scenario_options(drive)
    drive.add_argument("--record", action="store_true",
                       help="also record the hood camera to NAME-hood/ and NAME-hood.mp4 beside the telemetry; "
                            "needs a server that renders")
    _add_keep_frames_option(drive)
    _add_hud_option(drive)
    _add_server_options(drive, CONFIG.carla.drive_timeout_s)
    drive.add_argument("--traffic-manager-port", type=int, default=CONFIG.carla.traffic_manager_port,
                       help="the port Traffic Manager listens on, on this machine "
                            f"(default {CONFIG.carla.traffic_manager_port}); "
                            "two drives at once on one machine need different ports")

    video = commands.add_parser("video", help="encode the hood camera frames of recorded drives to mp4; "
                                              "takes the scenarios and --output the drive was given")
    _add_scenario_options(video)
    _add_keep_frames_option(video)
    _add_hud_option(video)

    evaluate = commands.add_parser("evaluate", help="check telemetry files against the safety requirements")
    evaluate.add_argument("telemetry", nargs="+", type=Path)
    evaluate.add_argument("--save", action="store_true", help="also write each evaluation beside its telemetry as JSON")

    wait = commands.add_parser("wait", help="wait until a CARLA server answers")
    _add_server_options(wait, CONFIG.carla.wait_timeout_s)

    export = commands.add_parser("export-map", help="read a map's road graph from a running CARLA server, "
                                                    "as a template that forecasts are made on")
    export.add_argument("map", help='the map as CARLA names it, such as "Town05_Opt"; the server loads it')
    export.add_argument("name", help='the template name, such as "town05"')
    export.add_argument("-o", "--output", type=Path, default=TEMPLATES,
                        help="folder for NAME.json.gz and NAME.signals.json (default: pyotter's templates)")
    _add_server_options(export, CONFIG.carla.load_timeout_s)
    return parser


def _add_keep_frames_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--keep-frames", action="store_true",
                        help="keep the hood camera's frames once the video is written")


def _add_hud_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--hud", action="store_true",
                        help="also write NAME-hood-hud.mp4, the video with the run's telemetry drawn over it; "
                             "needs matplotlib, and works on a video whose frames are gone")


def _add_scenario_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("scenarios", nargs="+", type=Path)
    parser.add_argument("-o", "--output", type=Path,
                        help="telemetry file for one scenario, or a folder (default: beside each scenario)")


def _add_server_options(parser: argparse.ArgumentParser, timeout_s: float) -> None:
    parser.add_argument("--host", default=CONFIG.carla.host)
    parser.add_argument("--port", type=int, default=CONFIG.carla.port)
    parser.add_argument("--timeout", type=float, default=timeout_s, help=f"seconds (default {timeout_s:g})")


def _export_map(args: argparse.Namespace) -> int:
    graph, cycles = Driver.export_map(args.map, host=args.host, port=args.port, timeout_s=args.timeout)
    signal_lanes = list(cycles)
    args.output.mkdir(parents=True, exist_ok=True)
    graph.save(args.output / f"{args.name}.json.gz")
    signals = {"map_name": graph.map_name, "map_hash": graph.map_hash, "signal_lanes": signal_lanes,
               "signal_cycles": {lane: list(cycle) for lane, cycle in cycles.items()}}
    (args.output / f"{args.name}.signals.json").write_bytes((json.dumps(signals, indent=1) + "\n").encode())
    in_junctions = sum(1 for segment in graph.get_segments() if segment.in_junction)
    print(f"{graph.map_name}: {len(graph.segments)} segments, {in_junctions} of them in {len(graph.junctions)} junctions, "
          f"{len(graph.spawn_points)} spawn points, {len(signal_lanes)} lanes under traffic lights")
    print(f"template: {args.output / args.name}.json.gz")
    return 0


def _beside(path: Path, suffix: str) -> Path:
    """A file beside another, named after it: `run.json.gz` gives `run-telemetry.json.gz`."""
    stem = path.name.removesuffix(".gz").removesuffix(".json").removesuffix("-telemetry")
    return path.with_name(f"{stem}{suffix}")


def _telemetry_path(scenario: Path, output: Path | None) -> Path:
    """Where a scenario's telemetry goes: beside it, or at or in `--output`."""
    stem = scenario.name.removesuffix(".gz").removesuffix(".json")
    name, _, short = stem.rpartition(".")
    if name and len(short) == SHORT and all(c in "0123456789abcdef" for c in short):
        stem = name
    path = scenario.with_name(f"{stem}-telemetry.json.gz")
    if output and output.suffix and not output.is_dir():
        return output
    if output:
        return output / path.name
    return path


def _recording_folder(telemetry: Path) -> Path:
    """The hood camera's frames folder beside a telemetry file: `run-telemetry.json.gz` gives `run-hood/`."""
    return _beside(telemetry, "-hood")


def _wait(args: argparse.Namespace) -> int:
    from .modules.driver.carla_runner import wait_for_server

    version = wait_for_server(args.host, args.port, args.timeout)
    print("CARLA server", version, "is ready")
    return 0


def _drive(args: argparse.Namespace) -> int:
    for path in args.scenarios:
        scenario = ScenarioStore.of(path).load(path)
        output = _telemetry_path(path, args.output)
        frames = _recording_folder(output) if args.record else None
        print(f"=== {path}")
        telemetry = Driver.run(scenario, host=args.host, port=args.port, timeout_s=args.timeout, record=frames,
                               traffic_manager_port=args.traffic_manager_port)
        telemetry.save(output)
        print(f"telemetry: {output}")
        print(Driver.evaluate(telemetry).summary())
        if not frames:
            continue
        if Driver.video(frames, telemetry.delta_s, args.keep_frames):
            _hud(telemetry, frames, args.hud)
        else:
            hud = " --hud" if args.hud else ""
            print(f"or, where ffmpeg is installed: python -m pyotter video {_video_arguments(path, args.output)}{hud}")
    return 0


def _video_arguments(scenario: Path, output: Path | None) -> str:
    if output:
        return f"{scenario} -o {output}"
    return str(scenario)


def _video(args: argparse.Namespace) -> int:
    """Encode each recording's frames, then draw the display over its video if asked.

    A recording whose frames were already encoded and removed is skipped,
    unless `--hud` asks for its display, which is drawn over the video it left.
    """
    status = 0
    for path in args.scenarios:
        output = _telemetry_path(path, args.output)
        telemetry = DrivingScenarioTelemetry.load(output)
        frames = _recording_folder(output)
        encoded_before = args.hud and Driver.video_of(frames).exists() and not Driver.has_frames(frames)
        if not encoded_before and not Driver.video(frames, telemetry.delta_s, args.keep_frames):
            status = 1
            continue
        if not _hud(telemetry, frames, args.hud):
            status = 1
    return status


def _hud(telemetry: DrivingScenarioTelemetry, frames: Path, asked: bool) -> bool:
    """Draw the run's display over the video of a frames folder, if asked.

    Returns:
        False if the display was asked for and could not be drawn.
    """
    if not asked:
        return True
    from .modules.visualize.visualize import Visualize

    try:
        output = Visualize.hud(telemetry, Driver.video_of(frames))
    except (ImportError, FileNotFoundError, subprocess.CalledProcessError) as error:
        print(f"no display drawn: {error}")
        return False
    print(f"video with display: {output}")
    return True


def _evaluate(args: argparse.Namespace) -> int:
    evaluations = []
    for path in args.telemetry:
        evaluation = Driver.evaluate(DrivingScenarioTelemetry.load(path))
        evaluations.append(evaluation)
        print(f"=== {path}")
        print(evaluation.summary())
        if args.save:
            evaluation.save(_beside(path, "-evaluation.json"))
    if len(evaluations) > 1:
        _print_totals(evaluations)
    if all(evaluation.satisfied for evaluation in evaluations):
        return 0
    return 1


def _print_totals(evaluations: list[DrivingSafetyEvaluation]) -> None:
    """Print, for each requirement, the share of runs that kept it and the least margin seen."""
    print(f"=== {len(evaluations)} runs: share that kept each requirement, and the least margin seen")
    for index, first in enumerate(evaluations[0].requirements):
        results = [evaluation.requirements[index] for evaluation in evaluations]
        kept = sum(result.satisfied for result in results) / len(results)
        least = min(result.robustness for result in results)
        print(f"  {first.name:15} {kept:6.0%}   least margin {least:+8.2f} {first.unit}")


if __name__ == "__main__":
    sys.exit(main())
