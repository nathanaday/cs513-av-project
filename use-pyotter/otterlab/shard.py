"""A batch of drives in shards: each shard is one job that starts a CARLA server of its own and drives a share of the scenarios on it.

`otter-drive --shards` writes the batch to `.otter/batches/NAME.json` and queues
one Slurm array for it. Task N of the array drives shard N.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import container, drive, server, slurm
from .console import LabError
from .library import RunLibrary
from .settings import SETTINGS, STATE

BATCHES = STATE / "batches"

UPLOAD_FAILED = drive.UPLOAD_FAILED
FINAL_UPLOAD_ATTEMPTS = 3
UPLOAD_RETRY_S = 20.0


@dataclass(frozen=True)
class Batch:
    """Scenarios to drive, split into shards.

    Attributes:
        name: When the batch was made, in UTC.
        shards: For each shard, the label and the file of each of its scenarios.
        record: Record the hood camera on every drive, which makes each shard's server render.
        hud: Also write the video with the telemetry drawn over it.
    """

    name: str
    shards: list[list[tuple[str, str]]]
    record: bool = False
    hud: bool = False

    @classmethod
    def of(cls, scenarios: list[tuple[str, Path]], size: int, record: bool = False, hud: bool = False) -> Batch:
        """Split scenarios, each a label and a file, into shards of `size` in the order given."""
        name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        named = [(label, str(file)) for label, file in scenarios]
        return cls(name, [named[start:start + size] for start in range(0, len(named), size)], record, hud)

    @classmethod
    def load(cls, name: str) -> Batch:
        """Read a saved batch.

        Raises:
            LabError: If there is no batch of this name.
        """
        path = BATCHES / f"{name}.json"
        if not path.exists():
            raise LabError(f"There is no batch {name} in {BATCHES}.")
        content = json.loads(path.read_text(encoding="utf-8"))
        content["shards"] = [[tuple(scenario) for scenario in shard] for shard in content["shards"]]
        return cls(**content)

    def save(self) -> Path:
        BATCHES.mkdir(parents=True, exist_ok=True)
        path = BATCHES / f"{self.name}.json"
        path.write_text(json.dumps(asdict(self), indent=1) + "\n", encoding="utf-8")
        return path


def job_name(batch: Batch) -> str:
    return f"otter-shards-{batch.name}"


def submit(batch: Batch, parallel: int, time: str | None = None) -> str:
    """Queue a saved batch as one array, a task for each shard, and return the array's job id.

    Args:
        parallel: How many shards may run at once.
        time: A time limit for each shard, in place of the configured one.
    """
    array = f"1-{len(batch.shards)}%{parallel}"
    return slurm.submit(job_name(batch), "shard", ["shard", batch.name], time=time, array=array)


def run(name: str, number: int | None = None) -> int:
    """Drive one shard of a batch. This is the body of a shard job.

    Args:
        number: Which shard, counted from 1. Defaults to the Slurm array task.

    Returns:
        The job's exit status: 0, 1 if a scenario was not driven, or 3 if only an upload failed.
    """
    try:
        batch = Batch.load(name)
        if number is None:
            number = int(os.environ["SLURM_ARRAY_TASK_ID"])
        if not 1 <= number <= len(batch.shards):
            raise LabError(f"Batch {name} has no shard {number}; it has {len(batch.shards)}.")
    except LabError as error:
        print(f"==> failed: {error} {error.hint}", flush=True)
        return 1
    asked_to_stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda signum, frame: asked_to_stop.set())
    return _ShardRun(batch, number, asked_to_stop).run()


class _ShardRun:
    """One shard as it runs: its server, and what became of each scenario."""

    def __init__(self, batch: Batch, number: int, asked_to_stop: threading.Event):
        self.batch = batch
        self.number = number
        self.scenarios = batch.shards[number - 1]
        self.asked_to_stop = asked_to_stop
        self.host = socket.gethostname()
        self.carla: subprocess.Popen | None = None
        self.port = 0
        self.restarts_left = SETTINGS.shards.restarts
        self.driven = 0
        self.failed: list[str] = []
        self.to_upload: list[list[Path]] = []

    def run(self) -> int:
        print(f"==> shard {self.number} of {len(self.batch.shards)} in batch {self.batch.name}: "
              f"{len(self.scenarios)} scenarios on {self.host}", flush=True)
        tried = 0
        try:
            self._start()
            for label, file in self.scenarios:
                if self.asked_to_stop.is_set():
                    break
                tried += 1
                if not self._drive(label, Path(file)) and not self._recover():
                    break
        except LabError as error:
            print(f"==> failed: {error} {error.hint}", flush=True)
        finally:
            if self.carla is not None:
                server.stop(self.carla)
        self._upload(final=True)
        left = len(self.scenarios) - tried
        print(f"==> shard {self.number} done: {self.driven} driven, {len(self.failed)} failed, {left} not tried, "
              f"{len(self.to_upload)} runs not uploaded", flush=True)
        for label in self.failed:
            print(f"    failed: {label}", flush=True)
        if self.to_upload:
            print("    The runs not uploaded are safe. Upload them with `uv run otter run push`.", flush=True)
        if self.failed or left:
            return 1
        return UPLOAD_FAILED if self.to_upload else 0

    def _start(self) -> None:
        """Start CARLA and wait until it answers.

        Raises:
            LabError: If the image cannot be fetched, no port is free, or CARLA does not answer.
        """
        if not container.image_path().exists():
            print(f"==> fetching {SETTINGS.image}", flush=True)
        image = container.ensure_image()
        self.port = server.free_port(first_attempt=self.number)
        rendering = " with rendering" if self.batch.record else ""
        print(f"==> starting CARLA on {self.host}:{self.port}{rendering}", flush=True)
        self.carla = subprocess.Popen(container.server_command(image, self.port, self.batch.record),
                                      start_new_session=True)
        server.await_answer(self.carla, image, self.port, self.asked_to_stop)
        print(f"==> ready on {self.host}:{self.port}", flush=True)

    def _drive(self, label: str, file: Path) -> bool:
        """Drive one scenario and say whether it gave a run."""
        try:
            _, files = drive.drive_once(file, label, self.host, self.port, self.batch.record, self.batch.hud,
                                        traffic_manager_port=server.traffic_manager_port(self.port))
        except LabError as error:
            print(f"==> failed: {error} {error.hint}", flush=True)
            self.failed.append(label)
            return False
        self.driven += 1
        self.to_upload.append(files)
        self._upload()
        return True

    def _recover(self) -> bool:
        """After a failed drive, give the next scenario a fresh server while restarts are left.

        Returns:
            Whether the shard can go on.
        """
        if self.asked_to_stop.is_set():
            return False
        if self.restarts_left == 0:
            if self.carla.poll() is None:
                return True
            print(f"==> CARLA exited with status {self.carla.returncode}, and the shard has no restart left", flush=True)
            return False
        self.restarts_left -= 1
        print(f"==> starting CARLA again ({self.restarts_left} more restarts left)", flush=True)
        server.stop(self.carla)
        self._start()
        return True

    def _upload(self, final: bool = False) -> None:
        """Add the runs that wait to the library in one commit, once enough wait or the shard ends.

        A failed upload leaves the runs waiting for the next one.
        """
        if not self.to_upload or not final and len(self.to_upload) < SETTINGS.shards.upload_every:
            return
        files = [file for run in self.to_upload for file in run]
        message = f"Add {len(self.to_upload)} runs of shard {self.number} in batch {self.batch.name}"
        attempts = FINAL_UPLOAD_ATTEMPTS if final and not self.asked_to_stop.is_set() else 1
        for attempt in range(attempts):
            if attempt:
                time.sleep(UPLOAD_RETRY_S)
            try:
                address = RunLibrary().upload(files, message)
            except LabError as error:
                print(f"==> not uploaded yet: {error}", flush=True)
                continue
            print(f"==> uploaded {len(self.to_upload)} runs to {SETTINGS.repo}: {address}", flush=True)
            self.to_upload = []
            return
