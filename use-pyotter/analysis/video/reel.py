"""Turn a frame function into an H.264 file: Skia draws the frames in worker processes and FFmpeg encodes them.

A clip is named by the module and function that make its frame function, so that each worker can build its own.
"""
import importlib
import multiprocessing
import os
import subprocess
import tempfile
from pathlib import Path

import skia

from intro import gfx


def surface():
    info = skia.ImageInfo.Make(gfx.W, gfx.H, skia.kRGBA_8888_ColorType, skia.kPremul_AlphaType)
    return skia.Surface.MakeRaster(info)


def composer(module, maker, arguments):
    return getattr(importlib.import_module(module), maker)(*arguments)


def stills(module, maker, arguments, times, folder, prefix):
    """Write single frames as PNG files, to check a clip without rendering it."""
    frame = composer(module, maker, arguments)
    folder.mkdir(parents=True, exist_ok=True)
    made = surface()
    for t in times:
        frame(made.getCanvas(), t)
        path = folder / f"{prefix}-{t:07.2f}.png"
        made.makeImageSnapshot().save(str(path), skia.kPNG)
        print("wrote", path)


def encode(job):
    module, maker, arguments, first, last, path = job
    frame = composer(module, maker, arguments)
    made = surface()
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{gfx.W}x{gfx.H}", "-r", str(gfx.FPS),
               "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", str(path)]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for number in range(first, last):
            frame(made.getCanvas(), number / gfx.FPS)
            encoder.stdin.write(made.makeImageSnapshot().tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("the video encode failed")
    return path


def build(module, maker, arguments, first_s, last_s, output, workers=None, captions=None):
    """Render the seconds from `first_s` to `last_s` to `output`, with an SRT file embedded if one is given."""
    workers = workers or max(1, (os.cpu_count() or 2) // 2)
    first, last = int(round(first_s * gfx.FPS)), int(round(last_s * gfx.FPS))
    size = -(-(last - first) // workers)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        jobs = [(module, maker, arguments, begin, min(begin + size, last), Path(folder) / f"part-{index:02}.mp4")
                for index, begin in enumerate(range(first, last, size))]
        with multiprocessing.Pool(len(jobs)) as pool:
            parts = pool.map(encode, jobs)
        listing = Path(folder) / "parts.txt"
        listing.write_text("".join(f"file '{part}'\n" for part in parts))
        picture = Path(folder) / "picture.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(picture)],
                       check=True)
        command = ["ffmpeg", "-v", "error", "-y", "-i", str(picture)]
        if captions:
            command += ["-i", str(captions), "-map", "0:v", "-map", "1", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
                        "-disposition:s:0", "default"]
        subprocess.run(command + ["-c:v", "copy", "-movflags", "+faststart", str(output)], check=True)
    print("wrote", output)
