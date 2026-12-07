"""The drive job: drive one scenario on the running server, evaluate it, draw its cards, and publish the result.

A shard (`shard.py`) drives its scenarios with `drive_once` too.
"""

from __future__ import annotations

import os
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import container, server, slurm
from .console import LabError
from .library import RunLibrary, card_for
from .settings import SETTINGS

UPLOAD_FAILED = 3


def job_name(server_job_id: str) -> str:
    """The name shared by every drive on one server, so that Slurm runs them one at a time."""
    return f"otter-drive-{server_job_id}"


def submit(scenario_file: Path, scenario_label: str, server_job_id: str, time: str | None = None,
           record: bool = False, hud: bool = False) -> str:
    """Queue one drive behind the server job and behind the drives already queued on it.

    Args:
        record: Record the hood camera, with the resources the settings give a recorded drive.
        hud: Also write the video with the telemetry drawn over it.

    Returns:
        The drive's job id.
    """
    arguments = ["drive", str(scenario_file), scenario_label, server_job_id]
    if record:
        arguments.append("--record")
    if hud:
        arguments.append("--hud")
    dependency = f"after:{server_job_id},singleton"
    kind = "record" if record else "drive"
    return slurm.submit(job_name(server_job_id), kind, arguments, time=time, dependency=dependency)


def run_id() -> str:
    """A name for this run: when it started, and the job or machine that drove it."""
    moment = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    origin = os.environ.get("SLURM_JOB_ID") or socket.gethostname().split(".")[0]
    return f"{moment}-{origin}"


def drive(scenario_file: Path, scenario_label: str, server_job_id: str,
          record: bool = False, hud: bool = False) -> int:
    """Drive a scenario. This is the body of the drive job.

    Args:
        record: Record the hood camera to a video beside the telemetry. The server must render.
        hud: Also write the video with the telemetry drawn over it.

    Returns:
        The job's exit status: 0, 1 if the drive failed, or 3 if only the upload failed.
    """
    try:
        print(f"==> waiting for the CARLA server (job {server_job_id})", flush=True)
        status = server.wait_until_ready(server_job_id, on_change=lambda line: print(f"    {line}", flush=True))
        run, files = drive_once(scenario_file, scenario_label, status.host, status.port, record, hud)
    except LabError as error:
        print(f"==> failed: {error} {error.hint}", flush=True)
        return 1
    try:
        address = RunLibrary().upload(files, f"Add run {run} of {scenario_label}")
    except LabError as error:
        print(f"==> not uploaded: {error}", flush=True)
        print("    The files above are safe. Upload them with `uv run otter run push`.", flush=True)
        return UPLOAD_FAILED
    print(f"==> uploaded to {SETTINGS.repo}: {address}", flush=True)
    return 0


def drive_once(scenario_file: Path, scenario_label: str, host: str, port: int, record: bool = False,
               hud: bool = False, traffic_manager_port: int | None = None) -> tuple[str, list[Path]]:
    """Drive a scenario on a server that answers, evaluate the run, and draw its cards.

    Args:
        traffic_manager_port: The port Traffic Manager listens on where the drive runs.
            Defaults to pyotter's own.

    Returns:
        The run's id, and its files ready to upload: telemetry, evaluation, cards and videos.

    Raises:
        LabError: If the drive fails.
    """
    run = run_id()
    telemetry = RunLibrary.telemetry_path(scenario_label, run)
    telemetry.parent.mkdir(parents=True, exist_ok=True)
    print(f"==> driving {scenario_label} on {host}:{port}", flush=True)
    arguments = ["drive", str(scenario_file), "--output", str(telemetry), "--host", host, "--port", str(port)]
    if traffic_manager_port is not None:
        arguments += ["--traffic-manager-port", str(traffic_manager_port)]
    if record:
        arguments.append("--record")
    if hud:
        arguments.append("--hud")
    done = subprocess.run(container.pyotter_command(container.image_path(), arguments))
    if done.returncode != 0 or not telemetry.exists():
        raise LabError(f"The drive failed with status {done.returncode}.")
    evaluation = RunLibrary.evaluate(telemetry)
    print(f"==> saved {telemetry}", flush=True)
    videos = RunLibrary.videos(telemetry)
    for video in videos:
        print(f"==> saved {video}", flush=True)
    if record and not videos:
        print("==> no video was written; the drive's own lines above say why", flush=True)
    return run, [telemetry, evaluation] + drawn_cards([telemetry, evaluation]) + videos


def drawn_cards(files: list[Path]) -> list[Path]:
    """The cards of a run's files, leaving out any that cannot be drawn.

    A run without its cards still goes to the library, and `otter run push`
    draws and uploads them later.
    """
    drawn = []
    for path in files:
        try:
            drawn.append(card_for(path))
        except Exception as error:
            print(f"==> no card for {path.name}: {error}", flush=True)
    return drawn
