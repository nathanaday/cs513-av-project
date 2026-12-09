"""Render the three-minute intro: the picture, the caption file, and an MP4 with the captions embedded.

    uv run --with skia-python python render_intro.py                 # the whole intro
    uv run --with skia-python python render_intro.py --still 12 118  # single frames, as PNG files in stills/

Needs FFmpeg with libx264 on the path. The spoken lines come from intro-narration.md and the study
data from intro-data.json.gz (see export_intro_data.py).
"""
import argparse
import gzip
import json
import multiprocessing
import os
import subprocess
import tempfile
import textwrap
from pathlib import Path

import skia

from intro import gfx
from intro.citymap import CityMap
from intro.evaluation import Evaluation
from intro.gfx import BG, FG, MUTED
from intro.town import Town
from intro.vignettes import Crowd, Glare, Reactive, RedLight

ROOT = Path(__file__).resolve().parent
DURATION_S = 180
# Start of each spoken line of intro-narration.md, in seconds, and the end of the last.
START = [0, 11, 15, 27, 39, 50, 60, 62, 68, 76, 92, 98, 108, 119, 130, 148, 163, 174, 180]
# Each scene from its start time. A scene that fills the frame gets a shaded top for the title.
SCENES = [(0, "map", True), (8, "reactive", True), (15, "glare", True), (27, "red_light", True), (39, "crowd", True),
          (50, "map", True), (60, "town", False), (98, "evaluation", False)]
# (start, section, title, line under the title)
TITLES = [
    (0, "Motivation", "A simple planner takes the quickest route", ""),
    (8, "Motivation", "The car reacts to what it perceives", ""),
    (15, "Motivation", "Environmental conditions impact visibility", ""),
    (27, "Motivation", "Intersections where other drivers can't be trusted", ""),
    (39, "Motivation", "A fast road beside a crowded event", ""),
    (50, "Motivation", "The quickest route can carry more risk", ""),
    (60, "Problem definition", "What the planner knows before the drive", ""),
    (76, "Problem definition", "What the planner decides", ""),
    (92, "Problem definition", "What the planner does not see", ""),
    (98, "Problem definition", "Evaluating drive safety", "Seven requirements in signal temporal logic"),
    (163, "Problem definition", "Robustness: the margin to the limit", "Each requirement also says by how much it held"),
    (174, "Problem definition", "Can we optimize the predicted safety of the route based on forecasted hazards "
          "without a major impact on time of arrival?", ""),
]
# (start, credit shown at the bottom of the frame)
SOURCES = [
    (0, "Illustration. Routes that trade time for safety: Krumm & Horvitz (2017)"),
    (15, "Illustration. Detection under glare: Karvat & Givigi (2025)"),
    (27, "Illustration. Pre-crash scenarios: Najm, Smith & Yanagisawa, NHTSA (2007)"),
    (50, "Illustration. Routes that trade time for safety: Krumm & Horvitz (2017)"),
    (60, "Study data: the town10-morning-sun forecast, its routes and three of its rolls (otter-usc/otter-library)"),
    (98, "Study data: one recorded drive, town03-bad-junctions seed 4 (otter-usc/otter-library)"),
    (163, "Study data: the same drive. Robustness of temporal logic: Donzé & Maler (2010)"),
    (174, ""),
]
FADE_S = 0.5


def load_scenes():
    with gzip.open(ROOT / "intro-data.json.gz", "rt") as file:
        data = json.load(file)
    return {"map": CityMap(), "reactive": Reactive(), "glare": Glare(), "red_light": RedLight(), "crowd": Crowd(),
            "town": Town(data), "evaluation": Evaluation(data)}


def current(rows, t):
    """The row in force at `t` and the one after it."""
    index = max(i for i, row in enumerate(rows) if row[0] <= t)
    return rows[index], rows[index + 1] if index + 1 < len(rows) else None


def shade(canvas):
    """Darken the top of a frame-filling scene for the title, and its edges a little."""
    top = gfx.linear((0, 0), (0, 300), [(BG, 0.94), (BG, 0.80), (BG, 0.0)], [0.0, 0.5, 1.0])
    canvas.drawRect(skia.Rect.MakeWH(gfx.W, 300), top)
    bottom = gfx.linear((0, gfx.H - 200), (0, gfx.H), [(BG, 0.0), (BG, 0.7)])
    canvas.drawRect(skia.Rect.MakeLTRB(0, gfx.H - 200, gfx.W, gfx.H), bottom)
    edge = gfx.radial((gfx.W / 2, gfx.H / 2), 1250, [(BG, 0.0), (BG, 0.0), (BG, 0.5)])
    canvas.drawRect(skia.Rect.MakeWH(gfx.W, gfx.H), edge)


def titles(canvas, t):
    (start, section, title, under), following = current(TITLES, t)
    leaving = 1 - gfx.ramp(t, following[0] - 0.3, following[0]) if following and following[2] != title else 1.0
    arriving = gfx.ease_out(gfx.ramp(t, start, start + 0.5))
    alpha = arriving * leaving
    slide = 14 * (1 - arriving)
    gfx.label(canvas, section, 96, 72, 18, MUTED, 1.0 if start not in (0, 60) else gfx.ramp(t, start, start + 0.5))
    lines = gfx.wrap(title, 54, gfx.W - 240, "demi")
    for row, line in enumerate(lines):
        gfx.text(canvas, line, 96 + slide, 134 + row * 66, 54, FG, "demi", alpha=alpha)
    gfx.text(canvas, under, 96 + slide, 114 + len(lines) * 66, 28, MUTED, alpha=alpha)
    (begin, credit), after = current(SOURCES, t)
    shown = gfx.ramp(t, begin, begin + 0.5) * (1 - gfx.ramp(t, after[0] - 0.3, after[0]) if after else 1.0)
    gfx.text(canvas, credit, 96, gfx.H - 30, 19, MUTED, alpha=0.85 * shown)


def frame(canvas, scenes, t):
    canvas.clear(gfx.color(BG))
    for index, (start, name, fills) in enumerate(SCENES):
        end = SCENES[index + 1][0] if index + 1 < len(SCENES) else DURATION_S + 1
        if not start - FADE_S / 2 <= t < end + FADE_S / 2:
            continue
        alpha = 1.0 if start == 0 else gfx.ramp(t, start - FADE_S / 2, start + FADE_S / 2)
        canvas.saveLayerAlpha(None, int(255 * alpha))
        canvas.drawColor(gfx.color(BG))
        scenes[name].draw(canvas, t)
        if fills:
            shade(canvas)
        canvas.restore()
    titles(canvas, t)
    opening = 1 - gfx.ramp(t, 0.0, 0.6)
    if opening > 0:
        canvas.drawColor(gfx.color(BG, opening))


def surface(scale=1.0):
    info = skia.ImageInfo.Make(int(gfx.W * scale), int(gfx.H * scale), skia.kRGBA_8888_ColorType, skia.kPremul_AlphaType)
    made = skia.Surface.MakeRaster(info)
    made.getCanvas().scale(scale, scale)
    return made


def write_stills(times, folder):
    scenes = load_scenes()
    folder.mkdir(exist_ok=True)
    made = surface()
    for t in times:
        frame(made.getCanvas(), scenes, t)
        made.makeImageSnapshot().save(str(folder / f"intro-{t:07.2f}.png"), skia.kPNG)
        print("wrote", folder / f"intro-{t:07.2f}.png")


def encode(job):
    """Render the frames `first` to `last` and encode them as one H.264 file."""
    first, last, path = job
    scenes = load_scenes()
    made = surface()
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{gfx.W}x{gfx.H}", "-r", str(gfx.FPS),
               "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", str(path)]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for number in range(first, last):
            frame(made.getCanvas(), scenes, number / gfx.FPS)
            encoder.stdin.write(made.makeImageSnapshot().tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("the video encode failed")
    return path


def write_captions(path):
    script = (ROOT / "intro-narration.md").read_text().split("## part1 ")[1]
    lines = [line for line in script.splitlines()[1:] if line and not line.startswith("##")]
    if len(lines) != len(START) - 1:
        raise ValueError(f"{len(lines)} spoken lines, but {len(START) - 1} start times")

    def stamp(seconds):
        return f"00:{seconds // 60:02}:{seconds % 60:02},000"

    cues = [f"{index + 1}\n{stamp(begin)} --> {stamp(end)}\n" + "\n".join(textwrap.wrap(line, 76))
            for index, (begin, end, line) in enumerate(zip(START, START[1:], lines))]
    path.write_text("\n\n".join(cues) + "\n")


def build(first_s, last_s, workers, output):
    captions = ROOT / "intro-review.srt"
    write_captions(captions)
    first, last = int(first_s * gfx.FPS), int(last_s * gfx.FPS)
    size = -(-(last - first) // workers)
    with tempfile.TemporaryDirectory() as folder:
        jobs = [(begin, min(begin + size, last), Path(folder) / f"part-{index:02}.mp4")
                for index, begin in enumerate(range(first, last, size))]
        with multiprocessing.Pool(len(jobs)) as pool:
            parts = pool.map(encode, jobs)
        listing = Path(folder) / "parts.txt"
        listing.write_text("".join(f"file '{part}'\n" for part in parts))
        picture = Path(folder) / "picture.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(picture)], check=True)
        command = ["ffmpeg", "-v", "error", "-y", "-i", str(picture)]
        whole = first == 0 and last == DURATION_S * gfx.FPS
        if whole:
            command += ["-i", str(captions), "-map", "0:v", "-map", "1", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
                        "-disposition:s:0", "default"]
        subprocess.run(command + ["-c:v", "copy", "-movflags", "+faststart", str(output)], check=True)
    print("wrote", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--still", type=float, nargs="+", metavar="SECONDS", help="write these frames as PNG files instead")
    parser.add_argument("--range", type=float, nargs=2, default=(0, DURATION_S), metavar=("FROM", "TO"), help="render part of the intro")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--output", type=Path, default=ROOT / "intro-review.mp4")
    options = parser.parse_args()
    if options.still:
        write_stills(options.still, ROOT / "stills")
    else:
        build(options.range[0], options.range[1], options.workers, options.output)
