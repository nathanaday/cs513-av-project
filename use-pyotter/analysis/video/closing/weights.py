"""The planner's limits: weights set by hand, and one scenario where slowing down was the only difference."""
import math

import skia

from intro import gfx
from intro.gfx import BLUE, FG, GRID, MUTED, ORANGE, WARN, fill, stroke

from .tradeoffs import PLATE, marker

# The narration turns from the weights to slowing down this far into its line.
TURN = 0.46
DIAL_RADIUS = 122.0
CHART = (182.0, 420.0, 1010.0, 760.0)
BARS = (1250.0, 420.0, 1700.0, 760.0)
TOP_KMH, TOP_CALLS = 60.0, 3.0


class Weights:
    def __init__(self, data):
        planner = data["runs"]["planner"]
        self.dials = (("Risk scale", planner["risk_scale"], "penalty against seconds of trip"),
                      ("Pedestrian weight", planner["hazard_weights"]["pedestrian"], "for pedestrians on the road"),
                      ("Red-light-runner weight", planner["hazard_weights"]["red_light_runner"], "for cars that run a red light"))
        self.most = max(value for _, value, _ in self.dials)
        only = data["speed_only"]
        self.only = only
        self.steps = {}
        for mode, steps in only["steps"].items():
            driven, rows = 0.0, []
            for step in steps:
                rows.append((driven, driven + step["length_m"], step["speed_kmh"]))
                driven += step["length_m"]
            self.steps[mode] = rows
            self.meters = driven
        self.slowed = sum(1 for (_, _, fast), (_, _, slow) in zip(self.steps["naive"], self.steps["risk-aware"]) if slow < fast - 0.5)
        self.seeds = len(only["close_calls"]["naive"])

    def dial(self, canvas, x, y, name, value, what, shown, turned):
        canvas.drawCircle(x, y, DIAL_RADIUS + 34, fill(PLATE, shown))
        canvas.drawCircle(x, y, DIAL_RADIUS + 34, stroke(GRID, 1.5, shown))
        box = skia.Rect.MakeLTRB(x - DIAL_RADIUS, y - DIAL_RADIUS, x + DIAL_RADIUS, y + DIAL_RADIUS)
        canvas.drawArc(box, 135, 270, False, stroke(GRID, 12, shown))
        share = math.log10(value) / math.log10(self.most) * gfx.pop(turned) if turned > 0 else 0.0
        share = gfx.clamp(share, 0.0, 1.04)
        if share > 0:
            canvas.drawArc(box, 135, 270 * min(share, 1.0), False, stroke(WARN, 12, shown))
        angle = math.radians(135 + 270 * share)
        canvas.drawLine(x, y, x + 0.5 * DIAL_RADIUS * math.cos(angle), y + 0.5 * DIAL_RADIUS * math.sin(angle), stroke(FG, 6, shown))
        canvas.drawCircle(x, y, 11, fill(FG, shown))
        for mark in (1, 10, 100, 1000):
            turn = math.radians(135 + 270 * math.log10(mark) / math.log10(self.most))
            gfx.text(canvas, str(mark), x + DIAL_RADIUS * math.cos(turn) * 0.7, y + DIAL_RADIUS * math.sin(turn) * 0.7 + 7, 18,
                     MUTED, align="center", alpha=shown * 0.9)
        gfx.text(canvas, f"{value:g}", x, y + DIAL_RADIUS + 18, 58, FG, "demi", "center", shown * gfx.clamp(turned * 2))
        gfx.text(canvas, name, x, y + DIAL_RADIUS + 112, 33, FG, "demi", "center", shown)
        gfx.text(canvas, what, x, y + DIAL_RADIUS + 150, 23, MUTED, align="center", alpha=shown)

    def by_hand(self, canvas, t, at, alpha):
        if alpha <= 0:
            return
        for index, (name, value, what) in enumerate(self.dials):
            start = at(0.03 + index * 0.07)
            shown = alpha * gfx.ease_out(gfx.ramp(t, start, start + 0.5))
            self.dial(canvas, 400 + index * 560, 470, name, value, what, shown, gfx.ramp(t, start + 0.25, start + 1.2))
        noted = alpha * gfx.ease_out(gfx.ramp(t, at(0.26), at(0.26) + 0.5))
        gfx.chip(canvas, "Chosen by hand so each scenario plays out as designed, not learned from data", 960, 900, 27, FG, PLATE, alpha=noted,
                 align="center", weight="demi", edge=WARN)

    def place(self, meters, kmh):
        left, top, right, bottom = CHART
        return left + (right - left) * meters / self.meters, bottom - (bottom - top) * kmh / TOP_KMH

    def slowing(self, canvas, t, at, alpha):
        if alpha <= 0:
            return
        left, top, right, bottom = CHART
        gfx.text(canvas, "Planned speed along the shared road", 96, 340, 34, FG, "demi", alpha=alpha)
        for kmh in (0, 20, 40, 60):
            y = self.place(0, kmh)[1]
            canvas.drawLine(left, y, right, y, stroke(GRID, 1.5, alpha))
            gfx.text(canvas, str(kmh), left - 16, y + 8, 22, MUTED, align="right", alpha=alpha)
        gfx.text(canvas, "km/h", left - 16, top - 22, 20, MUTED, align="right", alpha=alpha)
        for meters in range(0, int(self.meters) + 1, 200):
            x = self.place(meters, 0)[0]
            canvas.drawLine(x, bottom, x, bottom + 8, stroke(GRID, 1.5, alpha))
            gfx.text(canvas, f"{meters} m", x, bottom + 36, 22, MUTED, align="center", alpha=alpha)
        drawn = gfx.ease(gfx.ramp(t, at(TURN) + 0.3, at(TURN) + 1.8))
        canvas.save()
        canvas.clipRect(skia.Rect.MakeLTRB(left, top - 20, left + (right - left) * drawn, bottom + 2))
        for start, finish, kmh in self.steps["risk-aware"]:
            x0, y = self.place(start, kmh)
            x1 = self.place(finish, 0)[0]
            canvas.drawRect(skia.Rect.MakeLTRB(x0, y, x1, bottom), fill(BLUE, 0.2 * alpha))
            canvas.drawLine(x0, y, x1, y, stroke(BLUE, 5, alpha, cap="butt"))
        for start, finish, kmh in self.steps["naive"]:
            x0, y = self.place(start, kmh)
            canvas.drawLine(x0, y - 7, self.place(finish, 0)[0], y - 7, stroke(ORANGE, 5, alpha, cap="butt"))
        canvas.restore()
        for rgb, name, x in ((ORANGE, "naive: the limit all the way", left), (BLUE, f"risk-aware: slowed on {self.slowed} stretches", left + 400)):
            canvas.drawLine(x, 846, x + 36, 846, stroke(rgb, 5, alpha, cap="butt"))
            gfx.text(canvas, name, x + 50, 854, 24, MUTED, alpha=alpha)
        self.close_calls(canvas, t, at, alpha)

    def close_calls(self, canvas, t, at, alpha):
        left, top, right, bottom = BARS
        gfx.text(canvas, "Close calls per run", left - 70, 340, 34, FG, "demi", alpha=alpha)
        for calls in (0, 1, 2, 3):
            y = bottom - (bottom - top) * calls / TOP_CALLS
            canvas.drawLine(left, y, right, y, stroke(GRID, 1.5, alpha))
            gfx.text(canvas, str(calls), left - 16, y + 8, 22, MUTED, align="right", alpha=alpha)
        grown = gfx.ease(gfx.ramp(t, at(TURN) + 1.6, at(TURN) + 2.6))
        for index, (mode, rgb) in enumerate((("naive", ORANGE), ("risk-aware", BLUE))):
            mean = self.only["mean_close_calls"][mode]
            x = left + 70 + index * 200
            height = (bottom - top) * mean / TOP_CALLS * grown
            canvas.drawRect(skia.Rect.MakeLTRB(x, bottom - height, x + 120, bottom), fill(rgb, 0.9 * alpha))
            gfx.text(canvas, f"{mean:.2f}", x + 60, bottom - height - 16, 38, FG, "demi", "center", alpha * gfx.ramp(grown, 0.7, 1.0))
            gfx.text(canvas, mode, x + 60, bottom + 36, 24, MUTED, align="center", alpha=alpha)
        told = alpha * gfx.ease_out(gfx.ramp(t, at(TURN) + 2.8, at(TURN) + 3.3))
        gfx.chip(canvas, f"{self.seeds} seeds, {self.only['extra_s']:.0f} s slower, no safer", left - 70, 854, 26, FG, PLATE, alpha=told,
                 weight="demi", edge=WARN)

    def draw(self, canvas, t, begin, end):
        def at(share):
            return begin + share * (end - begin)

        marker(canvas, 2, 1.0)
        turned = gfx.ramp(t, at(TURN) - 0.25, at(TURN) + 0.25)
        self.by_hand(canvas, t, at, 1 - gfx.ramp(turned, 0.0, 0.5))
        self.slowing(canvas, t, at, gfx.ramp(turned, 0.5, 1.0))
