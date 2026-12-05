"""The hood camera's recording of a drive: one numbered PNG per tick, its encoding to an mp4, and images laid over that mp4.

Needs no simulator.
"""

from __future__ import annotations

import contextlib
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Iterable

from ...core.utilities.config import CONFIG

FRAME_DIGITS = 6
FRAME_SUFFIX = ".png"


def frame_path(folder: Path, index: int) -> Path:
    """The file of the frame at a 0-based position in the recording."""
    return folder / f"{index:0{FRAME_DIGITS}d}{FRAME_SUFFIX}"


def video_path(folder: Path) -> Path:
    """The mp4 of a frames folder, beside it: `run-hood/` gives `run-hood.mp4`."""
    return folder.with_name(f"{folder.name}.mp4")


def overlay_video_path(video: Path) -> Path:
    """The mp4 with images laid over it, beside the plain one: `run-hood.mp4` gives `run-hood-hud.mp4`."""
    return video.with_name(f"{video.stem}-hud.mp4")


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
    pattern = folder / f"%0{FRAME_DIGITS}d{FRAME_SUFFIX}"
    return [
        ffmpeg, "-y", "-loglevel", "error",
        "-framerate", f"{fps:g}",
        "-start_number", "0",
        "-i", str(pattern),
        *_output_options(),
        str(output),
    ]


def overlay_command(video: Path, output: Path, fps: float, size: tuple[int, int], ffmpeg: str = "ffmpeg") -> list[str]:
    """The ffmpeg call that lays RGBA images, read raw from its input, over a video.

    Image k covers frame k, and the result ends with the shorter of the two.
    """
    width, height = size
    return [
        ffmpeg, "-y", "-loglevel", "error",
        "-i", str(video),
        "-f", "rawvideo", "-pix_fmt", "rgba", "-video_size", f"{width}x{height}", "-framerate", f"{fps:g}",
        "-i", "-",
        "-filter_complex", "[0:v][1:v]overlay=format=auto:shortest=1",
        *_output_options(),
        str(output),
    ]


def _output_options() -> list[str]:
    settings = CONFIG.driver.video
    return ["-c:v", settings.codec, "-crf", str(settings.crf), "-pix_fmt", settings.pixel_format]


def video_size(video: Path) -> tuple[int, int]:
    """The width and height of a video's frames, from ffprobe.

    Raises:
        FileNotFoundError: If ffprobe is not on the PATH.
        subprocess.CalledProcessError: If ffprobe cannot read the video.
    """
    width, height = _probe(video, "stream=width,height")
    return int(width), int(height)


def video_frames(video: Path) -> int:
    """How many frames a video holds, counted from its packets without decoding them.

    Raises:
        FileNotFoundError: If ffprobe is not on the PATH.
        subprocess.CalledProcessError: If ffprobe cannot read the video.
    """
    (count,) = _probe(video, "stream=nb_read_packets", "-count_packets")
    return int(count)


def _probe(video: Path, entries: str, *options: str) -> list[str]:
    command = [_required("ffprobe"), "-v", "error", *options, "-select_streams", "v:0",
               "-show_entries", entries, "-of", "csv=p=0:s=x", str(video)]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return result.stdout.strip().split("x")


def overlay(video: Path, output: Path, fps: float, size: tuple[int, int], images: Iterable[bytes]) -> Path:
    """Lay images over a video and encode the result.

    Args:
        video: The video to cover.
        output: Where to write the result.
        fps: The video's frame rate.
        size: The width and height of the video and of every image.
        images: Raw RGBA images, one per frame from the first. Images left
            once the video has ended are not read.

    Returns:
        The output path.

    Raises:
        FileNotFoundError: If ffmpeg is not on the PATH.
        subprocess.CalledProcessError: If ffmpeg fails.
    """
    command = overlay_command(video, output, fps, size, _required("ffmpeg"))
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    try:
        for image in images:
            process.stdin.write(image)
    except BrokenPipeError:
        pass
    finally:
        with contextlib.suppress(BrokenPipeError):
            process.stdin.close()
    status = process.wait()
    if status != 0:
        raise subprocess.CalledProcessError(status, command)
    return output


def _required(program: str) -> str:
    path = shutil.which(program)
    if path is None:
        raise FileNotFoundError(f"{program} is not on the PATH")
    return path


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
