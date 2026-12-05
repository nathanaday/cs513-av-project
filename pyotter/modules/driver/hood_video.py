"""The hood camera's recording of a drive: one numbered PNG per tick, and its encoding to an mp4. Needs no simulator."""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from ...core.utilities.config import CONFIG

FRAME_DIGITS = 6
FRAME_SUFFIX = ".png"


def frame_path(folder: Path, index: int) -> Path:
    """The file of the frame at a 0-based position in the recording."""
    return folder / f"{index:0{FRAME_DIGITS}d}{FRAME_SUFFIX}"


def video_path(folder: Path) -> Path:
    """The mp4 of a frames folder, beside it: `run-hood/` gives `run-hood.mp4`."""
    return folder.with_name(f"{folder.name}.mp4")


def clear_frames(folder: Path) -> None:
    """Create the folder, or remove the frames an earlier recording left in it."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.glob(f"*{FRAME_SUFFIX}"):
        if path.stem.isdigit() and len(path.stem) == FRAME_DIGITS:
            path.unlink()


def remove_frames(folder: Path) -> None:
    """Remove a recording's frames, and the folder too once nothing else is in it."""
    clear_frames(folder)
    if not any(folder.iterdir()):
        folder.rmdir()


def count_frames(folder: Path) -> int:
    """How many consecutive frames, from the first, the folder holds."""
    count = 0
    while frame_path(folder, count).exists():
        count += 1
    return count


def ffmpeg_command(folder: Path, output: Path, fps: float, ffmpeg: str = "ffmpeg") -> list[str]:
    """The ffmpeg call that encodes a frames folder to an mp4 at `fps` frames per second."""
    settings = CONFIG.driver.video
    pattern = folder / f"%0{FRAME_DIGITS}d{FRAME_SUFFIX}"
    return [
        ffmpeg, "-y", "-loglevel", "error",
        "-framerate", f"{fps:g}",
        "-start_number", "0",
        "-i", str(pattern),
        "-c:v", settings.codec,
        "-crf", str(settings.crf),
        "-pix_fmt", settings.pixel_format,
        str(output),
    ]


def encode(folder: Path, output: Path, fps: float, log: Callable[[str], None] = print,
           keep_frames: bool = False) -> bool:
    """Encode a frames folder to an mp4 with ffmpeg, then remove the frames unless asked to keep them.

    One frame per tick at `fps = 1 / delta_s` plays the drive back in real time.
    Frames that could not be encoded are always kept.

    Returns:
        Whether the video was written. Without ffmpeg on the PATH it is not,
        and the command that would write it is logged instead.

    Raises:
        FileNotFoundError: If the folder holds no frames.
        subprocess.CalledProcessError: If ffmpeg fails.
    """
    frames = count_frames(folder)
    if frames == 0:
        raise FileNotFoundError(f"no frames in {folder}")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        command = shlex.join(ffmpeg_command(folder, output, fps))
        log(f"ffmpeg not found; the {frames} frames are kept in {folder}. Encode them with:\n  {command}")
        return False
    subprocess.run(ffmpeg_command(folder, output, fps, ffmpeg), check=True)
    log(f"video: {output} ({frames} frames at {fps:g} fps)")
    if not keep_frames:
        remove_frames(folder)
    return True
