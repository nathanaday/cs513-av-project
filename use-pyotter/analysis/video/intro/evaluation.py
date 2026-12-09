"""Evaluating drive safety: the seven STL requirements, each read on the telemetry of one recorded drive."""
import math
from bisect import bisect_left

import skia

from . import gfx
from .chart import Chart
from .citymap import marker
from .gfx import BG, BLUE, FG, GREEN, GRID, MUTED, ORANGE, RED, WARN, fill, stroke
from .replay import Replay, at_time

# When each part starts, in seconds from the start of the video.
TELEMETRY, LIST, CONTACT, GAP, AHEAD, RIDE, SPIKE, SUSTAINED, SPEED, RED_LIGHT, ROBUST, QUESTION, END = (
    98.0, 103.2, 108.0, 119.0, 124.5, 130.0, 138.0, 143.0, 148.0, 155.5, 163.0, 174.0, 180.0)

RAIL_LEFT, RAIL_RIGHT = 96.0, 520.0
MAIN = 600.0
PLOT_LEFT = MAIN + 76.0
PLOT_TOP, PLOT_BOTTOM = 462.0, 800.0
VERDICT_Y = 398.0
WIDE, NARROW = 1812.0, 1332.0
INSET = (1400.0, 436.0, 1824.0, 820.0)
KMH = 3.6


def phi(index):
    return [("I", "φ"), ("_", str(index))]


RULES = [
    {"name": "Contact", "about": "no collision while moving", "from": CONTACT, "to": GAP, "unit": "m/s",
     "parts": [("B", "G"), ("R", " ( contact → "), ("I", "v"), ("R", " ≤ 0.5 m/s )")]},
    {"name": "Nearest gap", "about": "gap to any road user", "from": GAP, "to": AHEAD, "unit": "m",
     "parts": [("B", "G"), ("R", " ( moving → "), ("I", "d"), ("_", "nearest"), ("R", " ≥ 2 m )")]},
    {"name": "Gap ahead", "about": "gap to anyone directly ahead", "from": AHEAD, "to": RIDE, "unit": "m",
     "parts": [("B", "G"), ("R", " ( moving → "), ("I", "d"), ("_", "ahead"), ("R", " ≥ 5 m )")]},
    {"name": "Braking", "about": "no sustained hard braking", "from": RIDE, "to": SPEED, "unit": "m/s²",
     "parts": [("B", "G F"), ("_", "[0, 0.5 s]"), ("R", " ( "), ("I", "a"), ("R", " ≥ −3.4 m/s² )")]},
    {"name": "Acceleration", "about": "no sustained hard acceleration", "from": RIDE, "to": SPEED, "unit": "m/s²",
     "parts": [("B", "G F"), ("_", "[0, 0.5 s]"), ("R", " ( "), ("I", "a"), ("R", " ≤ 3 m/s² )")]},
    {"name": "Speed limit", "about": "no speeding", "from": SPEED, "to": RED_LIGHT, "unit": "km/h",
     "parts": [("B", "G"), ("R", " ( "), ("I", "v"), ("R", " ≤ "), ("I", "v"), ("_", "limit"), ("R", " + 3 km/h )")]},
    {"name": "Red lights", "about": "no entry on red", "from": RED_LIGHT, "to": ROBUST, "unit": "",
     "parts": [("B", "G"), ("R", " ( red_entry = 0 )")]},
]
ROBUSTNESS = [("I", "ρ"), ("R", " ("), ("I", "φ"), ("_", "2"), ("R", ")  =  min"), ("_", "moving"), ("R", " ( "), ("I", "d"),
              ("_", "nearest"), ("R", " ("), ("I", "t"), ("R", ") − 2 m )")]


def runs(times, flags):
    """The stretches of time over which `flags` is true, as (start, end) pairs."""
    found, start = [], None
    for time, flag in zip(times, flags):
        if flag and start is None:
            start = time
        if not flag and start is not None:
            found.append((start, time))
            start = None
    if start is not None:
        found.append((start, times[-1]))
    return found


def run_around(times, values, limit, center):
    """The unbroken stretch around `center` where `values` stays below `limit`."""
    index = min(range(len(times)), key=lambda i: abs(times[i] - center))
    first = last = index
    while first > 0 and values[first - 1] < limit:
        first -= 1
    while last < len(values) - 1 and values[last + 1] < limit:
        last += 1
    step = times[1] - times[0]
    return times[first], times[last] + step


class Evaluation:
    def __init__(self, data):
        drive = data["drive"]
        self.drive = drive
        self.signals = drive["signals"]
        self.time = self.signals["time_s"]
        self.duration = drive["duration_s"]
        self.safety = drive["safety"]
        self.results = {row["name"]: row for row in drive["requirements"]}
        self.speed_kmh = [value * KMH for value in self.signals["speed_mps"]]
        self.replay = Replay(drive)
        self.contact = runs(self.time, self.signals["collision"])[0]
        self.stopped = runs(self.time, [abs(v) < self.safety["moving_above_mps"] for v in self.signals["speed_mps"]])
        self.closest = self.results["min_gap"]
        self.closest_ahead = self.results["min_gap_ahead"]
        self.fastest = self.results["speed_limit"]
        braking = self.results["braking_comfort"]
        acceleration = self.signals["acceleration_mps2"]
        self.limit_braking = -self.safety["comfort_deceleration_mps2"]
        self.limit_speeding_up = self.safety["max_acceleration_mps2"]
        deepest = min(range(len(acceleration)), key=lambda i: acceleration[i])
        self.spike = run_around(self.time, acceleration, self.limit_braking, self.time[deepest])
        self.spike_low = acceleration[deepest]
        self.braking_margin = braking["robustness"]
        self.other_contact = data["moving_contact"]
        self.other_braking = data["sustained_braking"]
        self.other_run = run_around(self.other_braking["time_s"], self.other_braking["acceleration_mps2"], self.limit_braking,
                                    self.other_braking["requirement"]["worst_time_s"])
        self.entries = drive["signal_entries_s"]
        self.cap = max(self.signals["gap_m"])
        self.margins = [
            self.results["no_collision"]["robustness"], self.results["min_gap"]["robustness"],
            self.results["min_gap_ahead"]["robustness"], self.results["braking_comfort"]["robustness"],
            self.results["acceleration"]["robustness"], self.results["speed_limit"]["robustness"] * KMH, None]
        xs, ys = self.signals["x"], self.signals["y"]
        self.path = list(zip(xs[::4], ys[::4]))
        self.path_times = self.time[::4]
        self.bounds = (min(xs), min(ys), max(xs), max(ys))

    # Shared pieces.

    def rail(self, canvas, t):
        """The seven requirements at the left, with the one being read picked out."""
        alpha = gfx.ramp(t, CONTACT - 0.4, CONTACT + 0.2) * (1 - gfx.glide(t, QUESTION - 0.4, QUESTION + 0.2))
        if alpha <= 0:
            return
        gfx.label(canvas, "Requirements", RAIL_LEFT, 252, 17, MUTED, alpha)
        gfx.label(canvas, "Margin", RAIL_RIGHT, 252, 17, MUTED, alpha * gfx.ramp(t, ROBUST + 0.4, ROBUST + 0.9), align="right")
        for index, rule in enumerate(RULES):
            y = 318 + index * 82
            active = gfx.window(t, rule["from"], rule["to"], 0.3)
            if index == 1:
                active = max(active, gfx.window(t, ROBUST, QUESTION, 0.3))
            done = gfx.ramp(t, rule["to"] - 1.0, rule["to"] - 0.5)
            if active > 0:
                gfx.rounded_rect(canvas, RAIL_LEFT - 20, y - 46, RAIL_RIGHT - RAIL_LEFT + 40, 70, 12, fill((30, 34, 43), alpha * active))
                canvas.drawLine(RAIL_LEFT - 20, y - 36, RAIL_LEFT - 20, y + 14, stroke(ORANGE, 5, alpha * active))
            tone = gfx.mix(MUTED, FG, max(active, done))
            gfx.formula(canvas, phi(index + 1), RAIL_LEFT, y, 38, tone, alpha)
            gfx.text(canvas, rule["name"], RAIL_LEFT + 62, y - 2, 27, tone, "medium", alpha=alpha)
            valued = gfx.ramp(t, ROBUST + 0.5 + 0.18 * index, ROBUST + 0.9 + 0.18 * index)
            gfx.check(canvas, RAIL_RIGHT - 16, y - 10, 26, GREEN, alpha * done * (1 - valued), done)
            margin = self.margins[index]
            value = "held" if margin is None else f"+{margin:.2f} {rule['unit']}"
            gfx.text(canvas, value, RAIL_RIGHT, y - 2, 25, GREEN, "demi", "right", alpha * valued)

    def heading(self, canvas, indexes, alpha, lit=None, y=300.0):
        """The formulas being read, the lit one bright. `lit` gives a brightness for each."""
        size = 50 if len(indexes) == 1 else 42
        for row, index in enumerate(indexes):
            level = 1.0 if lit is None else lit[row]
            tone = gfx.mix(MUTED, FG, level)
            base = y + row * 62 - (0 if len(indexes) == 1 else 30)
            x = MAIN
            x += gfx.formula(canvas, phi(index + 1), x, base, size, tone, alpha)
            x += gfx.formula(canvas, [("R", "  =  ")], x, base, size, tone, alpha)
            x += gfx.formula(canvas, RULES[index]["parts"], x, base, size, tone, alpha, accent=gfx.mix(MUTED, WARN, level))
            gfx.text(canvas, RULES[index]["about"], x + 40, base - 3, 27, MUTED, alpha=alpha * (0.45 + 0.55 * level))

    def verdict(self, canvas, string, rgb, alpha, outcome, x=MAIN):
        """What the chart shows for a requirement, on the line under the formulas. Returns where the line ends."""
        if alpha > 0:
            canvas.drawCircle(x + 9, VERDICT_Y - 9, 8, fill(rgb, alpha))
        width = gfx.text(canvas, string, x + 30, VERDICT_Y, 27, rgb, "demi", alpha=alpha)
        if outcome == "held":
            gfx.check(canvas, x + 30 + gfx.text_width(string, 27, "demi") + 24, VERDICT_Y - 9, 27, GREEN, alpha)
        if outcome == "failed":
            gfx.cross(canvas, x + 30 + gfx.text_width(string, 27, "demi") + 24, VERDICT_Y - 9, 27, RED, alpha)
        return x + 30 + gfx.text_width(string, 27, "demi") + 90

    def note(self, canvas, string, x, y, rgb, alpha, verdict=None, align="left", size=26):
        """A callout next to a point of a chart, with a check or a cross after it."""
        if alpha <= 0:
            return
        width = gfx.text_width(string, size, "demi")
        extra = 44 if verdict else 0
        left = x - (width + extra) if align == "right" else x
        gfx.rounded_rect(canvas, left - 14, y - size - 6, width + extra + 28, size + 22, 10, fill(BG, 0.86 * alpha))
        gfx.text(canvas, string, left, y, size, rgb, "demi", alpha=alpha)
        if verdict == "held":
            gfx.check(canvas, left + width + 24, y - size * 0.34, size, GREEN, alpha)
        if verdict == "failed":
            gfx.cross(canvas, left + width + 24, y - size * 0.34, size, RED, alpha)

    def stopped_bands(self, canvas, chart, alpha):
        for start, end in self.stopped:
            chart.band(canvas, start, end, MUTED, alpha, 0.12)

    def reveal(self, t, start, end):
        return self.duration * gfx.ramp(t, start, end)

    # 98 s: the recording.

    def telemetry(self, canvas, t, alpha):
        left, top, right, bottom = 96.0, 250.0, 700.0, 870.0
        low_x, low_y, high_x, high_y = self.bounds
        scale = min((right - left - 70) / (high_x - low_x), (bottom - top - 70) / (high_y - low_y))
        offset = ((left + right) / 2 - (low_x + high_x) / 2 * scale, (top + bottom) / 2 - (low_y + high_y) / 2 * scale)
        now = self.reveal(t, TELEMETRY + 0.7, LIST - 0.5)
        frame = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(left, top, right, bottom), 18, 18)
        canvas.drawRRect(frame, fill((21, 24, 30), alpha))
        canvas.save()
        canvas.clipRRect(frame, True)
        canvas.translate(*offset)
        canvas.scale(scale, scale)
        canvas.saveLayerAlpha(None, int(255 * alpha))
        canvas.drawPicture(self.replay.picture)
        canvas.restore()
        canvas.restore()
        canvas.drawRRect(frame, stroke(GRID, 2, alpha))
        points = [(offset[0] + x * scale, offset[1] + y * scale) for x, y in self.path]
        count = bisect_left(self.path_times, now)
        if count > 1:
            canvas.drawPath(gfx.polyline(points[:count]), stroke(ORANGE, 14, 0.2 * alpha, blur=6))
            canvas.drawPath(gfx.polyline(points[:count]), stroke(ORANGE, 5, alpha))
        x, y, turn = self.replay.car(now)
        canvas.drawCircle(*points[0], 8, fill(FG, alpha))
        marker(canvas, offset[0] + x * scale, offset[1] + y * scale, turn, ORANGE, alpha)
        gfx.label(canvas, "Town03", left + 24, bottom - 26, 17, MUTED, alpha)
        gfx.text(canvas, f"One recorded drive: {self.duration:.0f} s, {self.drive['distance_m']:.0f} m, 20 samples a second",
                 800, 276, 28, MUTED, alpha=alpha)
        strips = [("Speed", "km/h", self.speed_kmh, (0, 60), BLUE, None),
                  ("Nearest gap", "m", self.signals["gap_m"], (0, 20), GREEN, self.cap),
                  ("Acceleration", "m/s²", self.signals["acceleration_mps2"], (-9, 7), ORANGE, None)]
        for row, (name, unit, values, (low, high), rgb, cap) in enumerate(strips):
            chart = Chart(880, 350 + row * 180, 1812, 460 + row * 180).view(0, self.duration, low, high)
            gfx.text(canvas, name, chart.left, chart.top - 18, 25, FG, "demi", alpha=alpha)
            if cap is not None:
                gfx.text(canvas, "blank while no one is near or the car is stopped", chart.left + gfx.text_width(name, 25, "demi") + 18,
                         chart.top - 18, 21, MUTED, alpha=alpha)
            gfx.text(canvas, unit, chart.right, chart.top - 18, 21, MUTED, align="right", alpha=alpha)
            for value in (low, high):
                gfx.text(canvas, f"{value:g}".replace("-", "−"), chart.left - 14, chart.py(value) + 7, 20, MUTED, align="right", alpha=alpha)
            canvas.drawLine(chart.left, chart.py(max(low, 0)), chart.right, chart.py(max(low, 0)), stroke(GRID, 1.5, alpha, cap="butt"))
            canvas.drawLine(chart.left, chart.top, chart.left, chart.bottom, stroke(GRID, 1.5, alpha, cap="butt"))
            chart.trace(canvas, self.time, values, rgb, 2.6, alpha, upto=now, cap=cap, dot=cap is None)
            head = chart.px(now)
            canvas.drawLine(head, chart.top, head, chart.bottom, stroke(FG, 1.5, 0.35 * alpha, cap="butt"))
        last = Chart(880, 0, 1812, 820).view(0, self.duration, 0, 1)
        for value in range(0, int(self.duration) + 1, 30):
            gfx.text(canvas, f"{value} s", last.px(value), 856, 21, MUTED, align="center", alpha=alpha)

    # 103 s: the seven requirements.

    def listing(self, canvas, t, alpha):
        for index, rule in enumerate(RULES):
            at = LIST + 0.25 + 0.3 * index
            shown = alpha * gfx.ease_out(gfx.ramp(t, at, at + 0.45))
            if shown <= 0:
                continue
            y = 288 + index * 76
            x = 250 + 16 * (1 - gfx.ease_out(gfx.ramp(t, at, at + 0.45)))
            gfx.formula(canvas, phi(index + 1), x, y, 46, FG, shown)
            width = gfx.formula(canvas, rule["parts"], x + 96, y, 46, FG, shown, accent=WARN)
            gfx.text(canvas, rule["about"], x + 96 + width + 44, y - 3, 28, MUTED, alpha=shown)
        keys = [([("B", "G")], "at every instant of the drive"),
                ([("B", "F"), ("_", "[0, 0.5 s]")], "at some instant within the next half second")]
        x = 250.0
        for parts, meaning in keys:
            shown = alpha * gfx.ramp(t, LIST + 2.6, LIST + 3.1)
            x += gfx.formula(canvas, parts, x, 846, 36, WARN, shown) + 18
            x += gfx.text(canvas, meaning, x, 844, 26, MUTED, alpha=shown) + 70

    # 108 s: contact.

    def contact_part(self, canvas, t, alpha):
        zoom = gfx.glide(t, CONTACT + 2.6, CONTACT + 3.8)
        start, end = self.contact
        chart = Chart(PLOT_LEFT, PLOT_TOP, NARROW, PLOT_BOTTOM).view(
            gfx.lerp(0, start - 8.5, zoom), gfx.lerp(self.duration, end + 2.5, zoom), 0, gfx.lerp(14, 5, zoom))
        self.heading(canvas, [0], alpha, y=310)
        chart.axes(canvas, alpha, "speed (m/s)")
        chart.band(canvas, start, end, WARN, alpha * gfx.ramp(t, CONTACT + 1.6, CONTACT + 2.1), 0.2)
        gate = alpha * gfx.glide(t, CONTACT + 3.6, CONTACT + 4.2)
        if gate > 0:
            limit = self.safety["least_impact_speed_mps"]
            x0, x1 = chart.px(start), min(chart.right, chart.px(end))
            canvas.drawRect(skia.Rect.MakeLTRB(x0, chart.top, x1, chart.py(limit)), fill(RED, 0.16 * gate))
            canvas.drawRect(skia.Rect.MakeLTRB(x0, chart.py(limit), x1, chart.bottom), fill(GREEN, 0.28 * gate))
            canvas.drawLine(x0, chart.py(limit), x1, chart.py(limit), stroke(FG, 2.2, gate, dash=(9, 7), cap="butt"))
            gfx.text(canvas, "0.5 m/s", x1 - 10, chart.py(limit) - 12, 24, FG, "demi", "right", gate)
        gfx.text(canvas, "contact", chart.px((start + end) / 2), chart.top + 30, 23, WARN, "demi", "center",
                 alpha * gfx.ramp(t, CONTACT + 1.8, CONTACT + 2.3))
        chart.trace(canvas, self.time, self.signals["speed_mps"], ORANGE, 3.2, alpha, upto=self.reveal(t, CONTACT + 0.3, CONTACT + 2.2), dot=False)
        other = alpha * gfx.glide(t, CONTACT + 6.9, CONTACT + 7.4)
        if other > 0:
            shift = start - self.other_contact["center_s"]
            upto = start - 8 + 12.5 * gfx.ramp(t, CONTACT + 7.0, CONTACT + 8.6)
            chart.trace(canvas, self.other_contact["time_s"], self.other_contact["speed_mps"], RED, 3.0, other, upto=upto,
                        shift=shift, dash=(10, 7), dot=False, glow=False)
            hit = at_time(self.other_contact["time_s"], self.other_contact["speed_mps"], self.other_contact["center_s"])
            reached = other * gfx.ramp(t, CONTACT + 8.3, CONTACT + 8.7)
            chart.marker(canvas, start, hit, RED, reached)
            self.verdict(canvas, f"another drive: {hit:.1f} m/s at contact", RED, reached, "failed", x=MAIN + 560)
        held = alpha * gfx.ramp(t, CONTACT + 4.4, CONTACT + 4.9)
        chart.marker(canvas, start, 0.0, GREEN, held)
        self.verdict(canvas, "this drive: 0.0 m/s at contact", GREEN, held, "held")
        playing = gfx.lerp(start - 6.4, end - 0.2, gfx.ramp(t, CONTACT + 3.8, CONTACT + 10.4))
        head = chart.px(playing)
        if zoom > 0.99 and chart.left <= head <= chart.right:
            canvas.drawLine(head, chart.top, head, chart.bottom, stroke(FG, 1.5, 0.4 * alpha, cap="butt"))
        self.replay.draw(canvas, INSET, playing, alpha=alpha * gfx.ramp(t, CONTACT + 3.0, CONTACT + 3.6),
                         contact=gfx.clamp((playing - start) * 4))

    # 119 s: the two gaps.

    def gap_part(self, canvas, t, alpha):
        second = gfx.glide(t, AHEAD - 0.3, AHEAD + 0.3)
        self.heading(canvas, [1, 2], alpha, lit=[1 - second, second])
        first_alpha = alpha * (1 - gfx.glide(t, AHEAD - 0.35, AHEAD))
        second_alpha = alpha * gfx.glide(t, AHEAD, AHEAD + 0.35)
        if first_alpha > 0:
            self.nearest_chart(canvas, t, first_alpha)
        if second_alpha > 0:
            self.ahead_chart(canvas, t, second_alpha)

    def nearest_chart(self, canvas, t, alpha):
        when, least = self.closest["worst_time_s"], self.closest["worst_value"]
        zoom = gfx.glide(t, GAP + 2.2, GAP + 3.3)
        chart = Chart(PLOT_LEFT, PLOT_TOP, NARROW, PLOT_BOTTOM).view(
            gfx.lerp(0, when - 10.5, zoom), gfx.lerp(self.duration, when + 5.5, zoom), 0, gfx.lerp(20, 10, zoom))
        chart.axes(canvas, alpha, "gap (m)")
        self.stopped_bands(canvas, chart, alpha * gfx.ramp(t, GAP + 1.4, GAP + 1.9))
        chart.zone(canvas, 0, self.safety["min_gap_m"], alpha)
        chart.limit(canvas, self.safety["min_gap_m"], "2 m", FG, alpha, align="left")
        chart.trace(canvas, self.time, self.signals["raw_gap_m"], MUTED, 2.0, 0.7 * alpha * zoom, dash=(5, 5), glow=False, cap=self.cap)
        chart.trace(canvas, self.time, self.signals["gap_m"], ORANGE, 3.2, alpha, upto=self.reveal(t, GAP + 0.3, GAP + 2.0), dot=False, cap=self.cap)
        if zoom > 0.9:
            band = next((pair for pair in self.stopped if pair[0] <= when + 3 <= pair[1]), None)
            if band:
                gfx.text(canvas, "stopped: not counted", chart.px((band[0] + min(band[1], chart.x1)) / 2), chart.top + 30, 22, MUTED,
                         "medium", "center", alpha * gfx.ramp(t, GAP + 3.3, GAP + 3.7))
        found = alpha * gfx.ramp(t, GAP + 3.9, GAP + 4.3)
        chart.marker(canvas, when, least, GREEN, found)
        self.verdict(canvas, f"closest while moving: {least:.2f} m", GREEN, found, "held")
        playing = gfx.lerp(when - 6.0, when, gfx.ramp(t, GAP + 2.4, GAP + 4.2))
        self.replay.draw(canvas, INSET, playing, alpha=alpha * gfx.ramp(t, GAP + 0.4, GAP + 1.0), gap=gfx.ramp(t, GAP + 3.0, GAP + 3.5))

    def ahead_chart(self, canvas, t, alpha):
        when, least = self.closest_ahead["worst_time_s"], self.closest_ahead["worst_value"]
        zoom = gfx.glide(t, AHEAD + 1.9, AHEAD + 3.0)
        chart = Chart(PLOT_LEFT, PLOT_TOP, NARROW, PLOT_BOTTOM).view(
            gfx.lerp(0, when - 8.5, zoom), gfx.lerp(self.duration, when + 5.5, zoom), 0, gfx.lerp(30, 20, zoom))
        chart.axes(canvas, alpha, "gap ahead (m)")
        self.stopped_bands(canvas, chart, alpha)
        chart.zone(canvas, 0, self.safety["min_gap_ahead_m"], alpha)
        chart.limit(canvas, self.safety["min_gap_ahead_m"], "5 m", FG, alpha, align="left")
        chart.trace(canvas, self.time, self.signals["gap_ahead_m"], ORANGE, 3.2, alpha, upto=self.reveal(t, AHEAD + 0.2, AHEAD + 1.8), dot=False, cap=self.cap)
        found = alpha * gfx.ramp(t, AHEAD + 3.5, AHEAD + 3.9)
        chart.marker(canvas, when, least, GREEN, found)
        self.verdict(canvas, f"closest ahead: {least:.2f} m", GREEN, found, "held")
        playing = gfx.lerp(when - 5.0, when, gfx.ramp(t, AHEAD + 1.4, AHEAD + 3.6))
        self.replay.draw(canvas, INSET, playing, alpha=alpha, ahead=gfx.ramp(t, AHEAD + 2.6, AHEAD + 3.1))

    # 130 s: braking and acceleration.

    def ride_part(self, canvas, t, alpha):
        self.heading(canvas, [3, 4], alpha)
        zoom = gfx.glide(t, SPIKE + 0.2, SPIKE + 1.5)
        split = gfx.glide(t, SUSTAINED, SUSTAINED + 0.8)
        below, back = self.spike
        chart = Chart(PLOT_LEFT, PLOT_TOP, gfx.lerp(WIDE, 1150, split), PLOT_BOTTOM).view(
            gfx.lerp(0, below - 1.1, zoom), gfx.lerp(self.duration, below + 1.9, zoom), gfx.lerp(-9, -12, zoom), gfx.lerp(7, 6, zoom))
        acceleration = self.signals["acceleration_mps2"]
        self.sustained_chart(canvas, chart, t, alpha, self.time, acceleration, ORANGE, below, back,
                             self.reveal(t, RIDE + 0.5, RIDE + 4.2), zoom, gfx.ramp(t, SPIKE + 1.7, SPIKE + 2.2),
                             gfx.ramp(t, SPIKE + 2.6, SPIKE + 3.0), MAIN, "this drive", unit_alpha=1 - split)
        if zoom > 0.9:
            x = chart.px(self.time[min(range(len(acceleration)), key=lambda i: acceleration[i])])
            shown = alpha * gfx.ramp(t, SPIKE + 1.5, SPIKE + 1.9)
            gfx.arrow(canvas, x, chart.bottom - 44, x, chart.bottom - 8, ORANGE, 3, shown, head=10)
            gfx.text(canvas, f"down to {self.spike_low:.1f} m/s²".replace("-", "−"), x + 18, chart.bottom - 18, 22, ORANGE, "medium", alpha=shown)
        gfx.text(canvas, "This drive", chart.left, chart.top - 20, 25, ORANGE, "demi", alpha=alpha * split)
        if split > 0:
            start, end = self.other_run
            other = Chart(1262, PLOT_TOP, WIDE, PLOT_BOTTOM).view(start - 1.1, start + 1.9, -12, 6)
            shown = alpha * gfx.ramp(t, SUSTAINED + 0.6, SUSTAINED + 1.1)
            gfx.text(canvas, "Another drive", other.left, other.top - 20, 25, FG, "demi", alpha=shown)
            self.sustained_chart(canvas, other, t, shown, self.other_braking["time_s"], self.other_braking["acceleration_mps2"],
                                 (200, 204, 212), start, end, start - 1.1 + 3.0 * gfx.ramp(t, SUSTAINED + 0.9, SUSTAINED + 2.3), 1.0,
                                 gfx.ramp(t, SUSTAINED + 2.2, SUSTAINED + 2.6), gfx.ramp(t, SUSTAINED + 2.9, SUSTAINED + 3.3), 1216.0,
                                 "another drive", unit_alpha=0.0)

    def sustained_chart(self, canvas, chart, t, alpha, times, values, rgb, below, back, upto, zoom, windowed, judged, verdict_x, whose,
                        unit_alpha=1.0):
        """One acceleration chart with both limits, and, once zoomed, the half second a spike has to recover in."""
        span = self.safety["sustained_s"]
        chart.axes(canvas, alpha, "", x_target=5 if chart.right - chart.left < 700 else 7)
        gfx.text(canvas, "acceleration (m/s²)", chart.left, chart.top - 20, 22, MUTED, alpha=alpha * unit_alpha)
        chart.zone(canvas, chart.y0, self.limit_braking, alpha)
        chart.zone(canvas, self.limit_speeding_up, chart.y1, alpha)
        chart.limit(canvas, self.limit_braking, "−3.4 m/s²", FG, alpha, above=False)
        chart.limit(canvas, self.limit_speeding_up, "3 m/s²", FG, alpha)
        if zoom > 0.9 and windowed > 0:
            chart.band(canvas, below, below + span, FG, alpha * windowed, 0.10)
            y = chart.py(1.2)
            x0, x1 = chart.px(below), chart.px(below + span * gfx.ease_out(windowed))
            canvas.drawLine(x0, y, x1, y, stroke(FG, 2.5, alpha * windowed, cap="butt"))
            for x in (x0, x1):
                canvas.drawLine(x, y - 9, x, y + 9, stroke(FG, 2.5, alpha * windowed, cap="butt"))
            gfx.text(canvas, "0.5 s", (x0 + x1) / 2, y - 14, 24, FG, "demi", "center", alpha * windowed)
        chart.trace(canvas, times, values, rgb, 3.0 if zoom > 0.5 else 2.2, alpha, upto=upto, dot=False, glow=zoom > 0.5)
        if zoom > 0.9 and judged > 0:
            lasted = back - below
            recovered = lasted <= span + 1e-6
            when = back if recovered else below + span
            value = at_time(times, values, when)
            chart.marker(canvas, when, value, GREEN if recovered else RED, alpha * judged)
            words = f"back within the limit after {lasted:.2f} s" if recovered else f"beyond the limit for {lasted:.1f} s"
            self.verdict(canvas, f"{whose}: {words}", GREEN if recovered else RED, alpha * judged, "held" if recovered else "failed", x=verdict_x)

    # 148 s: the speed limit and red lights.

    def speed_part(self, canvas, t, alpha):
        second = gfx.glide(t, RED_LIGHT - 0.3, RED_LIGHT + 0.3)
        self.heading(canvas, [5, 6], alpha, lit=[1 - second, second])
        chart = Chart(PLOT_LEFT, PLOT_TOP, WIDE, 690).view(0, self.duration, 0, 60)
        limit = self.signals["speed_limit_mps"][0] * KMH
        allowed = limit + self.safety["speed_tolerance_kmh"]
        fade = 1 - 0.6 * second
        chart.axes(canvas, alpha, "speed (km/h)", x_unit="", y_target=4)
        gfx.text(canvas, "time (s)", chart.right, 856, 22, MUTED, align="right", alpha=alpha)
        chart.zone(canvas, allowed, 60, alpha * fade)
        canvas.drawLine(chart.left, chart.py(limit), chart.right, chart.py(limit), stroke(MUTED, 2, alpha * fade, cap="butt"))
        gfx.text(canvas, f"posted limit: {limit:.0f} km/h", chart.px(self.entries[-1]) - 18, chart.py(limit) + 32, 23, MUTED, "medium", "right", alpha * fade)
        chart.limit(canvas, allowed, f"limit + 3 km/h tolerance: {allowed:.0f} km/h", FG, alpha * fade, align="left")
        chart.trace(canvas, self.time, self.speed_kmh, ORANGE, 3.2, alpha, upto=self.reveal(t, SPEED + 0.4, SPEED + 3.4), dot=False)
        when = self.fastest["worst_time_s"]
        top_speed = self.fastest["worst_value"] * KMH
        found = alpha * gfx.ramp(t, SPEED + 4.0, SPEED + 4.4) * fade
        chart.marker(canvas, when, top_speed, GREEN, found)
        ends = self.verdict(canvas, f"fastest: {top_speed:.1f} km/h, {allowed - top_speed:.1f} km/h under", GREEN, alpha * gfx.ramp(t, SPEED + 4.0, SPEED + 4.4), "held")
        strip = Chart(PLOT_LEFT, 780, WIDE, 820).view(0, self.duration, 0, 1)
        lights = alpha * second
        if lights > 0:
            gfx.text(canvas, "red_entry", strip.left - 16, strip.bottom + 2, 22, MUTED, align="right", alpha=lights, families=gfx.SERIF)
            canvas.drawLine(strip.left, strip.bottom, strip.right, strip.bottom, stroke((70, 76, 90), 2, lights, cap="butt"))
            strip.trace(canvas, self.time, self.signals["red_entry"], GREEN, 3.2, lights, upto=self.reveal(t, RED_LIGHT + 0.3, RED_LIGHT + 2.6), dot=False)
            for index, entry in enumerate(self.entries):
                shown = lights * gfx.ramp(t, RED_LIGHT + 1.0 + 0.5 * index, RED_LIGHT + 1.4 + 0.5 * index)
                x = strip.px(entry)
                canvas.drawLine(x, chart.py(limit), x, strip.bottom, stroke(FG, 2, 0.5 * shown, dash=(5, 6), cap="butt"))
                entry_mark(canvas, x, strip.bottom - 34, shown)
            self.verdict(canvas, f"{len(self.entries)} traffic lights entered, none on red", GREEN,
                         lights * gfx.ramp(t, RED_LIGHT + 3.4, RED_LIGHT + 3.8), "held", x=ends)

    # 163 s: robustness.

    def robust_part(self, canvas, t, alpha):
        when, least = self.closest["worst_time_s"], self.closest["worst_value"]
        required = self.safety["min_gap_m"]
        zoom = gfx.glide(t, ROBUST + 1.0, ROBUST + 2.4)
        chart = Chart(PLOT_LEFT, PLOT_TOP, NARROW, PLOT_BOTTOM).view(
            gfx.lerp(when - 10.5, when - 3.2, zoom), gfx.lerp(when + 5.5, when + 2.0, zoom), gfx.lerp(0, 1.4, zoom), gfx.lerp(10, 4.2, zoom))
        x = MAIN + gfx.formula(canvas, ROBUSTNESS, MAIN, 290, 46, FG, alpha)
        result = alpha * gfx.ramp(t, ROBUST + 6.2, ROBUST + 6.7)
        gfx.formula(canvas, [("R", f"  =  +{self.closest['robustness']:.2f} m")], x, 290, 46, GREEN, result)
        gfx.text(canvas, "Above zero, the requirement held with that much room. Below zero, it failed by that much.", MAIN, 344, 25, MUTED, alpha=alpha)
        chart.axes(canvas, alpha, "gap (m)")
        self.stopped_bands(canvas, chart, alpha)
        chart.zone(canvas, 0, required, alpha)
        chart.limit(canvas, required, "required: 2 m", FG, alpha, above=False, align="left")
        chart.trace(canvas, self.time, self.signals["raw_gap_m"], MUTED, 2.0, 0.7 * alpha, dash=(5, 5), glow=False, cap=self.cap)
        chart.trace(canvas, self.time, self.signals["gap_m"], ORANGE, 3.4, alpha, dot=False, cap=self.cap)
        chart.marker(canvas, when, least, GREEN, alpha)
        measured = alpha * gfx.ramp(t, ROBUST + 3.4, ROBUST + 3.9)
        if measured > 0:
            px, low, high = chart.px(when), chart.py(least), chart.py(required)
            side = px + 96
            canvas.drawLine(px + 12, low, side + 18, low, stroke(GREEN, 2, measured, cap="butt"))
            gfx.arrow(canvas, side, high - 3, side, low + 3, GREEN, 3.2, measured, head=9, both=True)
            gfx.text(canvas, f"+{least - required:.2f} m", side + 24, (low + high) / 2 + 12, 36, GREEN, "bold", alpha=measured)
            self.note(canvas, f"closest pass: {least:.2f} m", px - 22, low - 22, FG, measured, align="right")
        self.replay.draw(canvas, INSET, when, alpha=alpha, gap=1.0)

    # 174 s: the question for the rest of the video.

    def question_part(self, canvas, t, alpha):
        """The trade the study measures: predicted safety against time of arrival, with the answer left open."""
        u = t - QUESTION
        left, right, top, bottom = 460.0, 1500.0, 330.0, 880.0
        axis = stroke((96, 102, 116), 3, alpha, cap="butt")
        canvas.drawLine(left, bottom, right, bottom, axis)
        canvas.drawLine(left, bottom, left, top, axis)
        gfx.arrow(canvas, right - 30, bottom, right + 22, bottom, (96, 102, 116), 3, alpha, head=14)
        gfx.arrow(canvas, left, top + 30, left, top - 22, (96, 102, 116), 3, alpha, head=14)
        gfx.text(canvas, "Time of arrival", right + 22, bottom + 48, 28, FG, "demi", "right", alpha)
        gfx.text(canvas, "later", right + 22, bottom + 82, 23, MUTED, align="right", alpha=alpha)
        gfx.text(canvas, "Predicted safety", left - 30, top + 4, 28, FG, "demi", "right", alpha)
        gfx.text(canvas, "safer", left - 30, top + 38, 23, MUTED, align="right", alpha=alpha)
        quick = (left + 250, bottom - 130)
        aim = (left + 470, top + 120)
        moved = gfx.glide(u, 1.5, 3.1)
        sway = gfx.glide(u, 3.0, 3.6)
        planned = (gfx.lerp(quick[0], aim[0], moved) + 26 * sway * math.sin(u * 1.7), gfx.lerp(quick[1], aim[1], moved) + 20 * sway * math.sin(u * 2.3 + 1))
        asked = alpha * gfx.ramp(u, 3.0, 3.5)
        if asked > 0:
            corner = (quick[0], planned[1])
            canvas.drawLine(quick[0], quick[1] - 30, corner[0], corner[1], stroke(GREEN, 3, 0.9 * asked, dash=(8, 7), cap="butt"))
            canvas.drawLine(corner[0], corner[1], planned[0] - 30, planned[1], stroke(WARN, 3, 0.9 * asked, dash=(8, 7), cap="butt"))
            gfx.text(canvas, "how much safer?", quick[0] - 22, (quick[1] + planned[1]) / 2 + 8, 27, GREEN, "demi", "right", asked)
            gfx.text(canvas, "how much later?", (quick[0] + planned[0]) / 2, planned[1] - 24, 27, WARN, "demi", "center", asked)
        first = alpha * gfx.ramp(u, 0.6, 1.0)
        canvas.drawCircle(quick[0], quick[1], 44, fill(ORANGE, 0.28 * first, blur=12))
        canvas.drawCircle(quick[0], quick[1], 20, fill(ORANGE, first))
        gfx.text(canvas, "Quickest route", quick[0] + 40, quick[1] + 10, 32, ORANGE, "demi", alpha=first)
        second = alpha * gfx.ramp(u, 1.3, 1.7)
        canvas.drawCircle(planned[0], planned[1], 48, fill(BLUE, 0.3 * second, blur=12))
        canvas.drawCircle(planned[0], planned[1], 23, fill(BLUE, second))
        gfx.text(canvas, "?", planned[0], planned[1] + 12, 34, BG, "bold", "center", second * gfx.ramp(u, 2.9, 3.3))
        gfx.text(canvas, "Route planned on the forecast", planned[0] + 44, planned[1] + 10, 32, BLUE, "demi", alpha=second * gfx.ramp(u, 2.9, 3.4))

    def draw(self, canvas, t):
        self.rail(canvas, t)
        parts = [(self.telemetry, TELEMETRY - 1, LIST), (self.listing, LIST, CONTACT), (self.contact_part, CONTACT, GAP),
                 (self.gap_part, GAP, RIDE), (self.ride_part, RIDE, SPEED), (self.speed_part, SPEED, ROBUST),
                 (self.robust_part, ROBUST, QUESTION), (self.question_part, QUESTION, END + 1)]
        for part, start, end in parts:
            alpha = gfx.clamp(min((t - start + 0.2) / 0.4, (end + 0.2 - t) / 0.4))
            if alpha > 0:
                part(canvas, t, alpha)


def entry_mark(canvas, x, y, alpha):
    """Marks the instant the car entered a junction under a traffic light, with its red lamp unlit."""
    if alpha <= 0:
        return
    gfx.rounded_rect(canvas, x - 11, y - 26, 22, 52, 8, fill((24, 27, 34), alpha))
    gfx.rounded_rect(canvas, x - 11, y - 26, 22, 52, 8, stroke((90, 96, 110), 1.5, alpha))
    for index in range(3):
        canvas.drawCircle(x, y - 15 + index * 15, 5, fill((66, 72, 84), alpha))
    canvas.drawCircle(x + 15, y + 24, 12, fill(BG, alpha))
    gfx.check(canvas, x + 15, y + 24, 20, GREEN, alpha)
