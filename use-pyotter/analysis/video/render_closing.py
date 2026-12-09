"""Render the closing animation for part 8: the lines the edited script adds after the team's challenges slide.

    uv run --no-project --python 3.12 --with skia-python python render_closing.py                # the whole closing
    uv run --no-project --python 3.12 --with skia-python python render_closing.py --lines        # one MP4 per spoken line too
    uv run --no-project --python 3.12 --with skia-python python render_closing.py --still 5 40   # single frames, in stills/

The spoken lines come from narration-edited.md and the study data from closing-data.json.gz and intro-data.json.gz.
Each line is timed as assemble.py estimates it, or from a recording with --times part8.times.json (see align.py).
"""
import argparse
import gzip
import json
import textwrap
from pathlib import Path

import reel
from closing.fleet import Fleet
from closing.repeat import Repeat
from closing.sight import Sight, Visibility
from closing.summary import Built, EndCard, Result
from closing.tradeoffs import Tradeoffs
from closing.weights import TURN, Weights
from intro import gfx
from intro.gfx import BG, FG, MUTED

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "feedback"
PART = "part8"
# The first lines of the part keep the team's slide. The closing starts with the line after them.
SKIPPED_LINES = 3
WORDS_PER_S, PAUSE_S, LEAD_S, TAIL_S = 2.5, 0.5, 0.4, 3.0
FADE_S = 0.5
LIBRARY = "otter-usc/otter-library"
# One scene per spoken line: (scene, section, title, line under the title, credit).
SCENES = [
    ("repeat", "Challenges", "Making every run repeatable", "The two drivers of a pair must meet the same world",
     f"Study data: town01-jaywalk-street seed 1, naive driver, driven twice ({LIBRARY})"),
    ("tradeoffs", "Limitations", "Deliberate trade-offs leave a sim-to-real gap", "", ""),
    ("sight", "Limitations", "No onboard perception: a sight zone instead", "",
     f"Study data: one recorded drive, town03-evening-sun seed 3, naive driver ({LIBRARY})"),
    ("visibility", "Limitations", "Visibility loss is an estimate", "A simple rule, not calibrated to real sensors",
     f"Study data: the driver's sight range in four drives of the study ({LIBRARY})"),
    ("weights", "Limitations", "Penalty weights were set by hand", "", "Study settings: the planner's risk scale and hazard weights"),
    ("fleet", "Limitations", "The forecasts were designed, not measured", "",
     "Study data: the town10-morning-sun forecast and three of its rolls. The fleet is an illustration."),
    ("built", "Conclusion", "What we built", "", f"Study data: the town10-morning-sun plan and the evaluations of all 312 runs ({LIBRARY})"),
    ("result", "Conclusion", "Knowing the hazards ahead buys a safer route", "Usually for a few extra seconds",
     f"Study data: the evaluations of the 132 paired runs ({LIBRARY})"),
    ("end", "Conclusion", "Our code and all 312 runs are public", "", ""),
]
# The weights scene turns to its second subject part of the way through its line.
SECOND_SUBJECT = ("Limitations", "Slowing down alone showed no clear benefit", "One scenario gave both drivers the same road, so only the speeds differed",
                  f"Study data: town03-market-crowd, 12 seeds, both drivers ({LIBRARY})")


def spoken_lines():
    script = (ROOT / "narration-edited.md").read_text().split(f"## {PART} ")[1]
    lines = [line.strip() for line in script.splitlines()[1:] if line.strip() and not line.startswith("##")]
    lines = lines[SKIPPED_LINES:]
    if len(lines) != len(SCENES):
        raise ValueError(f"{len(lines)} spoken lines after the first {SKIPPED_LINES}, but {len(SCENES)} scenes")
    return lines


def line_times(lines, recorded=None):
    """(start, end) of each line, from the start of the closing."""
    if recorded:
        times = json.loads(Path(recorded).read_text())["lines"][SKIPPED_LINES:]
        if len(times) != len(lines):
            raise ValueError(f"{recorded} times {len(times)} lines after the first {SKIPPED_LINES}, not {len(lines)}")
        shift = times[0][0] - LEAD_S
        return [(start - shift, end - shift) for start, end in times]
    times, t = [], LEAD_S
    for line in lines:
        spoken = len(line.split()) / WORDS_PER_S
        times.append((t, t + spoken))
        t += spoken + PAUSE_S
    return times


class Closing:
    def __init__(self, times):
        with gzip.open(ROOT / "closing-data.json.gz", "rt") as file:
            data = json.load(file)
        with gzip.open(ROOT / "intro-data.json.gz", "rt") as file:
            intro_data = json.load(file)
        self.scenes = {"repeat": Repeat(data), "tradeoffs": Tradeoffs(), "sight": Sight(data), "visibility": Visibility(data),
                       "weights": Weights(data), "fleet": Fleet(intro_data), "built": Built(data, intro_data), "result": Result(data),
                       "end": EndCard(data)}
        self.times = times
        self.duration_s = times[-1][1] + TAIL_S
        # Each scene runs from just before its line to just before the next one.
        self.cuts = [0.0] + [start - PAUSE_S / 2 for start, _ in times[1:]] + [self.duration_s + 1]
        self.titles, self.credits = [], []
        for index, (name, section, title, under, credit) in enumerate(SCENES):
            self.titles.append((self.cuts[index], section, title, under))
            self.credits.append((self.cuts[index], credit))
            if name == "weights":
                start, end = self.span(index)
                turn = start + TURN * (end - start)
                self.titles.append((turn, *SECOND_SUBJECT[:3]))
                self.credits.append((turn, SECOND_SUBJECT[3]))

    def span(self, index):
        """A scene's line: from its start to the start of the next line."""
        end = self.times[index + 1][0] if index + 1 < len(self.times) else self.duration_s
        return self.times[index][0], end

    def headings(self, canvas, t):
        (start, section, title, under), following = current(self.titles, t)
        leaving = 1 - gfx.ramp(t, following[0] - 0.3, following[0]) if following and following[2] != title else 1.0
        arriving = gfx.ease_out(gfx.ramp(t, start, start + 0.5))
        alpha = arriving * leaving
        slide = 14 * (1 - arriving)
        gfx.label(canvas, section, 96, 72, 18, MUTED, gfx.ramp(t, 0.0, 0.5))
        gfx.text(canvas, title, 96 + slide, 134, 54, FG, "demi", alpha=alpha)
        gfx.text(canvas, under, 96 + slide, 180, 28, MUTED, alpha=alpha)
        (begin, credit), after = current(self.credits, t)
        shown = gfx.ramp(t, begin, begin + 0.5) * (1 - gfx.ramp(t, after[0] - 0.3, after[0]) if after else 1.0)
        gfx.text(canvas, credit, 96, gfx.H - 30, 19, MUTED, alpha=0.85 * shown)

    def frame(self, canvas, t):
        canvas.clear(gfx.color(BG))
        for index, (name, *_) in enumerate(SCENES):
            cut, following = self.cuts[index], self.cuts[index + 1]
            if not cut - FADE_S / 2 <= t < following + FADE_S / 2:
                continue
            arriving = 1.0 if index == 0 else gfx.ramp(t, cut - FADE_S / 2, cut + FADE_S / 2)
            canvas.saveLayerAlpha(None, int(255 * arriving))
            canvas.drawColor(gfx.color(BG))
            self.scenes[name].draw(canvas, t, *self.span(index))
            canvas.restore()
        self.headings(canvas, t)
        opening = 1 - gfx.ramp(t, 0.0, 0.5)
        if opening > 0:
            canvas.drawColor(gfx.color(BG, opening))


def current(rows, t):
    """The row in force at `t` and the one after it."""
    index = max(i for i, row in enumerate(rows) if row[0] <= t)
    return rows[index], rows[index + 1] if index + 1 < len(rows) else None


def frames(times):
    return Closing(times).frame


def write_captions(path, lines, times):
    def stamp(seconds):
        whole = int(seconds)
        return f"00:{whole // 60:02}:{whole % 60:02},{int(round((seconds - whole) * 1000)):03}"

    cues = [f"{index + 1}\n{stamp(start)} --> {stamp(end)}\n" + "\n".join(textwrap.wrap(line, 76))
            for index, ((start, end), line) in enumerate(zip(times, lines))]
    path.write_text("\n\n".join(cues) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--times", type=Path, help="line times of a recording of the part, as align.py writes them")
    parser.add_argument("--still", type=float, nargs="+", metavar="SECONDS", help="write these frames as PNG files instead")
    parser.add_argument("--range", type=float, nargs=2, metavar=("FROM", "TO"), help="render part of the closing")
    parser.add_argument("--lines", action="store_true", help="also write one MP4 per spoken line")
    parser.add_argument("--workers", type=int, default=None)
    options = parser.parse_args()
    lines = spoken_lines()
    times = line_times(lines, options.times)
    closing = Closing(times)
    arguments = (times,)
    if options.still:
        reel.stills("render_closing", "frames", arguments, options.still, ROOT / "stills", "closing")
    elif options.range:
        reel.build("render_closing", "frames", arguments, options.range[0], options.range[1], OUT / "part8-closing-range.mp4", options.workers)
    else:
        captions = OUT / "part8-closing.srt"
        OUT.mkdir(exist_ok=True)
        write_captions(captions, lines, times)
        reel.build("render_closing", "frames", arguments, 0.0, closing.duration_s, OUT / "part8-closing.mp4", options.workers, captions)
        if options.lines:
            for index in range(len(lines)):
                number = SKIPPED_LINES + index + 1
                first = max(0.0, closing.cuts[index])
                last = min(closing.cuts[index + 1], closing.duration_s)
                reel.build("render_closing", "frames", arguments, first, last, OUT / f"part8-line{number:02}-{SCENES[index][0]}.mp4",
                           options.workers)
    for index, (start, end) in enumerate(times):
        print(f"  line {SKIPPED_LINES + index + 1:2}  {start:6.2f} to {end:6.2f} s  {SCENES[index][0]}")
