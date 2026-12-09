"""The conclusion: what was built, the main result on the paired runs, and where the code and the runs are."""
import math

import skia

from intro import gfx
from intro.gfx import BLUE, FG, GREEN, GRID, MUTED, ORANGE, RED, TEAL, WARN, fill, stroke
from intro.town import Town

from .tradeoffs import PLATE

CARD_WIDTH, CARD_HEIGHT, CARD_GAP, CARD_TOP = 544.0, 640.0, 48.0, 270.0
MODULES = (("World generator", "a hazard forecast for a map"), ("Scenario generator", "one seeded roll of it"),
           ("Planner", "a route and its speeds"), ("Driver", "the drive, as telemetry"), ("Safety evaluation", "seven requirements"))
MODES = ("naive", "risk-aware")
CODE = "github.com/nathanaday/cs513-av-project"
RUNS = "huggingface.co/datasets/otter-usc/otter-library"


class Built:
    def __init__(self, data, intro_data):
        self.town = Town(intro_data)
        self.scenarios = data["runs"]["scenarios"]
        self.summary = data["runs"]["summary"]

    def card(self, canvas, index, name, shown):
        x = 96 + index * (CARD_WIDTH + CARD_GAP)
        y = CARD_TOP + 22 * (1 - shown)
        gfx.rounded_rect(canvas, x, y, CARD_WIDTH, CARD_HEIGHT, 22, fill(PLATE, shown))
        gfx.rounded_rect(canvas, x, y, CARD_WIDTH, CARD_HEIGHT, 22, stroke(GRID, 1.5, shown))
        for row, line in enumerate(gfx.wrap(name, 35, CARD_WIDTH - 72, "demi")):
            gfx.text(canvas, line, x + 36, y + CARD_HEIGHT - 112 + row * 44, 35, FG, "demi", alpha=shown)
        return x, y

    def pipeline(self, canvas, x, y, t, start, shown):
        """The five modules in a column, with a pulse running down the chain."""
        top, pitch = y + 70, 86
        pulse = ((t - start) * 0.9) % (len(MODULES) + 1)
        canvas.drawLine(x + 92, top, x + 92, top + pitch * (len(MODULES) - 1), stroke(GRID, 3, shown))
        for row, (name, what) in enumerate(MODULES):
            arrived = gfx.ease_out(gfx.ramp(t, start + 0.2 + row * 0.12, start + 0.6 + row * 0.12)) * shown
            lit = max(0.0, 1 - abs(pulse - row))
            canvas.drawCircle(x + 92, top + row * pitch, 22 + 4 * lit, fill(gfx.mix((40, 45, 56), TEAL, lit), arrived))
            canvas.drawCircle(x + 92, top + row * pitch, 22 + 4 * lit, stroke(TEAL, 2, arrived))
            gfx.text(canvas, name, x + 140, top + row * pitch + 2, 30, gfx.mix(MUTED, FG, 0.5 + 0.5 * lit), "demi", alpha=arrived)
            gfx.text(canvas, what, x + 140, top + row * pitch + 31, 22, MUTED, alpha=arrived)

    def planner(self, canvas, x, y, t, start, shown):
        """The plan the intro showed, on its town: lanes chosen and a speed on each."""
        town = self.town
        scale = 0.56
        canvas.save()
        canvas.translate(x + (CARD_WIDTH - town.size[0] * scale) / 2 - 112 * scale, y + 46 - 244 * scale)
        canvas.scale(scale, scale)
        canvas.saveLayerAlpha(None, int(255 * shown))
        town.draw_roads(canvas, 1.0)
        town.draw_plan(canvas, town.plan, gfx.ease(gfx.ramp(t, start + 0.3, start + 2.0)))
        canvas.restore()
        canvas.restore()

    def benchmark(self, canvas, x, y, t, start, shown):
        """One dot per run: green where all seven requirements held."""
        cell, pair = 17.0, 5.0
        seeds = len(self.scenarios[0]["seeds"])
        width = seeds * (2 * cell + pair) - pair
        left, top = x + (CARD_WIDTH - width) / 2, y + 58
        for row, scenario in enumerate(self.scenarios):
            for column, seed in enumerate(scenario["seeds"]):
                for side, mode in enumerate(MODES):
                    order = (row * seeds + column) / (len(self.scenarios) * seeds)
                    arrived = gfx.ramp(t, start + 0.2 + 1.2 * order, start + 0.5 + 1.2 * order) * shown
                    held = seed[mode]["satisfied"]
                    cx = left + column * (2 * cell + pair) + side * cell + cell / 2 - 1
                    canvas.drawCircle(cx, top + row * 30, 6.2 * gfx.pop(arrived / max(shown, 1e-6)) if arrived > 0 else 0, fill(GREEN if held else RED, arrived * (1.0 if held else 0.75)))
        legend = top + len(self.scenarios) * 30 + 8
        for rgb, name, at in ((GREEN, "all seven held", left), (RED, "one or more breached", left + 190)):
            canvas.drawCircle(at + 7, legend, 6.2, fill(rgb, shown))
            gfx.text(canvas, name, at + 22, legend + 7, 20, MUTED, alpha=shown)

    def draw(self, canvas, t, begin, end):
        def at(share):
            return begin + share * (end - begin)

        names = ("A planning pipeline driven by hazard forecasts", "A planner that picks lanes and speeds together",
                 f"A paired, formally evaluated benchmark of {self.summary['runs']} runs")
        pictures = (self.pipeline, self.planner, self.benchmark)
        for index, (name, picture, share) in enumerate(zip(names, pictures, (0.08, 0.36, 0.62))):
            start = at(share)
            shown = gfx.ease_out(gfx.ramp(t, start, start + 0.6))
            if shown <= 0:
                continue
            x, y = self.card(canvas, index, name, shown)
            picture(canvas, x, y, t, start, shown)


class Result:
    def __init__(self, data):
        self.summary = data["runs"]["summary"]

    def pair(self, canvas, x, top, name, values, labels, most, t, start):
        shown = gfx.ease_out(gfx.ramp(t, start, start + 0.5))
        if shown <= 0:
            return
        gfx.text(canvas, name, x, top, 31, MUTED, "medium", alpha=shown)
        grown = gfx.ease(gfx.ramp(t, start + 0.2, start + 1.3))
        for row, (value, label, mode, rgb) in enumerate(zip(values, labels, MODES, (ORANGE, BLUE))):
            y = top + 66 + row * 150
            gfx.text(canvas, mode, x, y, 25, rgb, "demi", alpha=shown)
            reach = 380 * value / most * grown
            canvas.drawRect(skia.Rect.MakeXYWH(x, y + 18, max(reach, 2.0), 26), fill(rgb, 0.9 * shown))
            gfx.text(canvas, label, x + reach + 20, y + 50, 62, FG, "demi", alpha=shown * gfx.ramp(grown, 0.6, 1.0))

    def draw(self, canvas, t, begin, end):
        def at(share):
            return begin + share * (end - begin)

        summary = self.summary
        calls = [summary[mode]["close_calls"] for mode in MODES]
        held = [summary[mode]["satisfied"] for mode in MODES]
        self.pair(canvas, 96, 330, "Close calls per run", calls, [f"{value:.2f}" for value in calls], max(calls), t, at(0.10))
        self.pair(canvas, 720, 330, "All seven requirements held", held, [f"{100 * value:.0f}%" for value in held], 1.0, t, at(0.34))
        start = at(0.66)
        shown = gfx.ease_out(gfx.ramp(t, start, start + 0.5))
        gfx.text(canvas, "Trip time", 1344, 330, 31, MUTED, "medium", alpha=shown)
        width = gfx.text(canvas, f"+{summary['extra_s']:.0f}", 1344, 520, 168, FG, "demi", alpha=shown)
        gfx.text(canvas, "s", 1344 + width + 14, 520, 72, MUTED, "medium", alpha=shown)
        gfx.text(canvas, "longer on average", 1344, 578, 29, MUTED, alpha=shown)
        noted = gfx.ease_out(gfx.ramp(t, at(0.10) + 0.6, at(0.10) + 1.1))
        gfx.text(canvas, f"{summary['pairs']} paired runs, in the {summary['scenarios_paired']} of {summary['scenarios']} scenarios where the two "
                 "drivers took different roads", 96, 760, 27, MUTED, alpha=noted)
        told = gfx.ease_out(gfx.ramp(t, at(0.34), at(0.34) + 0.5))
        gfx.chip(canvas, "About a third as many close calls", 96, 860, 28, FG, PLATE, alpha=gfx.ease_out(gfx.ramp(t, at(0.10) + 1.4, at(0.10) + 1.9)),
                 weight="demi", edge=GREEN)
        gfx.chip(canvas, "Twice as many drives with every requirement held", 720, 860, 28, FG, PLATE,
                 alpha=told * gfx.ramp(t, at(0.34) + 1.4, at(0.34) + 1.9), weight="demi", edge=GREEN)


class EndCard:
    def __init__(self, data):
        self.scenarios = data["runs"]["scenarios"]
        self.runs = data["runs"]["summary"]["runs"]

    def draw(self, canvas, t, begin, end):
        seeds = len(self.scenarios[0]["seeds"])
        pitch, pair = 29.0, 8.0
        left = 1824 - 2 * seeds * pitch - (seeds - 1) * pair + pitch / 2
        for row, scenario in enumerate(self.scenarios):
            for column in range(2 * seeds):
                held = scenario["seeds"][column // 2][MODES[column % 2]]["satisfied"]
                order = (row * 2 * seeds + column) / (len(self.scenarios) * 2 * seeds)
                arrived = gfx.ramp(t, begin + 0.4 + 1.6 * order, begin + 0.8 + 1.6 * order)
                wave = 0.5 + 0.5 * math.sin(t * 1.3 - 0.25 * (row + column))
                canvas.drawCircle(left + column * pitch + (column // 2) * pair, 354 + row * pitch, 8.0,
                                  fill(GREEN if held else RED, (0.5 + 0.3 * wave) * arrived))
        counted = gfx.ramp(t, begin + 2.2, begin + 2.7)
        gfx.text(canvas, f"{self.runs} runs: green where all seven requirements held", 1824, 354 + len(self.scenarios) * pitch + 24, 22, MUTED,
                 align="right", alpha=counted)
        shown = gfx.ease_out(gfx.ramp(t, begin + 0.2, begin + 0.8))
        gfx.text(canvas, "Thanks for watching", 96, 470, 92, FG, "demi", alpha=shown)
        for row, (name, where) in enumerate((("Code", CODE), (f"All {self.runs} runs", RUNS))):
            told = gfx.ease_out(gfx.ramp(t, begin + 0.7 + row * 0.35, begin + 1.2 + row * 0.35))
            y = 610 + row * 112 + 10 * (1 - told)
            gfx.label(canvas, name, 96, y - 44, 20, MUTED, told)
            gfx.text(canvas, where, 96, y, 36, FG, "medium", alpha=told)
