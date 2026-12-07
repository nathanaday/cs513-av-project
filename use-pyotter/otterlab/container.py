"""The toolchain image under Apptainer: fetch it once, and build the commands that run in it."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from .console import LabError
from .settings import REPO, SETTINGS, storage

# Set by the image (carla/image/Dockerfile).
SERVER = "carla-server"
PYTHON = "/opt/otter/venv/bin/python"


def image_path() -> Path:
    """Where the converted image is, or will be. A new image name gives a new file."""
    name = re.sub(r"[^A-Za-z0-9.]+", "-", SETTINGS.image.split("/")[-1])
    return storage() / "images" / f"{name}.sif"


def prepare_storage() -> Path:
    """Create the image folder.

    Raises:
        LabError: If it cannot be created or written.
    """
    folder = image_path().parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise LabError(
            f"Cannot create {folder} for the toolchain image ({error.strerror}).",
            "Set OTTER_HOME to a folder of yours with about 40 GB free, or change `storage` in otter.yaml.",
        ) from error
    if not os.access(folder, os.W_OK):
        raise LabError(f"Cannot write to {folder}.", "Set OTTER_HOME to a folder of yours with about 40 GB free.")
    return folder


def ensure_image() -> Path:
    """Convert the toolchain image to a file Apptainer can run, unless that is already done.

    The image is written under a temporary name and renamed when complete, so
    an interrupted pull never leaves a file that looks finished. Apptainer
    unpacks the image in a build folder beside it rather than in /tmp, which
    is held in memory on CARC's compute nodes.

    Raises:
        LabError: If the pull fails.
    """
    image = image_path()
    if image.exists():
        return image
    prepare_storage()
    partial = image.with_name(f".{image.name}.{os.getpid()}.partial")
    build = image.with_name(f".build-{os.getpid()}")
    build.mkdir()
    environment = dict(os.environ)
    environment["APPTAINER_TMPDIR"] = str(build)
    command = ["apptainer", "pull", "--disable-cache", str(partial), f"docker://{SETTINGS.image}"]
    try:
        done = subprocess.run(command, env=environment)
    finally:
        shutil.rmtree(build, ignore_errors=True)
    if done.returncode != 0 or not partial.exists():
        partial.unlink(missing_ok=True)
        raise LabError(
            f"Could not pull {SETTINGS.image}.",
            "Apptainer's own error is above this line in the job log.",
        )
    partial.replace(image)
    return image


def run_in_image(image: Path, command: list[str], gpu: bool = False) -> list[str]:
    """The Apptainer command that runs `command` in the image.

    The repository is visible inside at its own path and pyotter is imported
    from it, so the code that drives is the code in this checkout.
    """
    start = ["apptainer", "exec", "--cleanenv"]
    if gpu:
        start.append("--nv")
    start.extend(["--bind", str(REPO), "--env", f"PYTHONPATH={REPO}", str(image)])
    return start + command


def server_command(image: Path, port: int, render: bool = False) -> list[str]:
    """The command that starts CARLA in the image, with or without rendering."""
    settings = SETTINGS.carla
    arguments = list(settings.render_arguments if render else settings.arguments)
    arguments.append(f"-carla-rpc-port={port}")
    return run_in_image(image, [SERVER] + arguments, gpu=True)


def pyotter_command(image: Path, arguments: list[str]) -> list[str]:
    return run_in_image(image, [PYTHON, "-u", "-m", "pyotter"] + arguments)
