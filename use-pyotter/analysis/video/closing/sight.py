"""The driver's sight zone: a recorded drive turning into a low sun, and the sight range of four conditions."""
import math

import skia

from intro import gfx
from intro.gfx import BG, FG, GRID, MUTED, ORANGE, TEAL, WARN, fill, stroke
from intro.replay import angle_at, at_time

from .tradeoffs import PLATE, SIGHT, SUNLIT, marker

PANEL = (96.0, 250.0, 1000.0, 990.0)
PIXELS_PER_M = 5.4
PLAYBACK = 1.5
SIDE_X = 1070.0
ROAD = (46, 51, 63)
POINTS = ((0.04, "No camera and no learned policy on board"),
          (0.30, "Fixed rules react to road users inside the sight zone"),
          (0.66, "So two drives differ because of the plan, not because of perception noise"))
NOTES = {"Clear day": "nothing lost", "Clear night": "half of the range lost to the dark",
         "Night with rain and fog": "rain and fog on top of the dark", "Facing a low sun": "the sun {altitude:.0f}° above the horizon, straight ahead"}


def sun_position(time_of_day_h):
    """The sun's altitude and the direction toward it on the map, by the study's sun model (sunrise 6:00, sunset 18:00)."""
    day = (time_of_day_h - 6.0) / 12.0
    return 60.0 * math.sin(math.pi * day), math.radians(180.0 * day)


class Sight:
    def __init__(self, data):
        sight = data["sight"]
        self.car = sight["car"]
        self.times = self.car["time_s"]
        self.users = sight["users"]
        self.lanes = [gfx.polyline(lane) for lane in sight["lanes"]]
        self.full_m = sight["model"]["range_m"]
        self.altitude_deg, self.toward_sun = sun_position(sight["time_of_day_h"])

    def state(self, t, begin):
        time = min(self.times[-1], self.times[0] + max(0.0, t - begin - 0.5) * PLAYBACK)
        return {"time": time, "x": at_time(self.times, self.car["x"], time), "y": at_time(self.times, self.car["y"], time),
                "heading": angle_at(self.times, self.car["yaw_deg"], time),
                "range_m": at_time(self.times, self.car["detection_range_m"], time),
                "speed_kmh": at_time(self.times, self.car["speed_kmh"], time)}

    def panel(self, canvas, t, state):
        left, top, right, bottom = PANEL
        center_x, center_y = (left + right) / 2, (top + bottom) / 2
        canvas.save()
        canvas.clipRRect(skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(left, top, right, bottom), 22, 22), True)
        canvas.drawColor(gfx.color((21, 24, 30)))
        canvas.save()
        canvas.translate(center_x, center_y)
        canvas.scale(PIXELS_PER_M, PIXELS_PER_M)
        canvas.translate(-state["x"], -state["y"])
        for lane in self.lanes:
            canvas.drawPath(lane, stroke((30, 34, 43), 4.4))
        for lane in self.lanes:
            canvas.drawPath(lane, stroke(ROAD, 3.3))
        reach = state["range_m"]
        canvas.drawCircle(state["x"], state["y"], reach,
                          gfx.radial((state["x"], state["y"]), reach, [(SIGHT, 0.05), (SIGHT, 0.10), (SIGHT, 0.24)]))
        canvas.drawCircle(state["x"], state["y"], reach, stroke(SIGHT, 0.5))
        for user in self.users:
            if not user["t"][0] <= state["time"] <= user["t"][-1]:
                continue
            x, y = at_time(user["t"], user["x"], state["time"]), at_time(user["t"], user["y"], state["time"])
            inside = math.hypot(x - state["x"], y - state["y"]) <= reach
            rgb = TEAL if user["kind"] == "pedestrian" else WARN
            if inside:
                canvas.drawCircle(x, y, 2.6, fill(rgb, 0.28))
            canvas.drawCircle(x, y, 1.1 if user["kind"] == "pedestrian" else 1.6, fill(rgb if inside else MUTED, 1.0 if inside else 0.55))
        canvas.save()
        canvas.translate(state["x"], state["y"])
        canvas.rotate(math.degrees(state["heading"]))
        gfx.rounded_rect(canvas, -2.4, -1.08, 4.8, 2.16, 0.6, fill(ORANGE))
        gfx.rounded_rect(canvas, 0.3, -0.86, 1.3, 1.72, 0.3, fill(BG, 0.55))
        canvas.restore()
        canvas.restore()
        lost = 1 - state["range_m"] / self.full_m
        sun_x = center_x + 420 * math.cos(self.toward_sun)
        sun_y = center_y + 420 * math.sin(self.toward_sun)
        canvas.drawCircle(sun_x, sun_y, 900, gfx.radial((sun_x, sun_y), 900, [(SUNLIT, 0.10 + 0.5 * lost), (SUNLIT, 0.16 * lost), (SUNLIT, 0.0)],
                                                        blend=skia.BlendMode.kPlus))
        for ray in range(12):
            angle = ray * math.pi / 6 + t * 0.12
            canvas.drawLine(sun_x + 34 * math.cos(angle), sun_y + 34 * math.sin(angle), sun_x + 46 * math.cos(angle),
                            sun_y + 46 * math.sin(angle), stroke(SUNLIT, 3.2, 0.9))
        canvas.drawCircle(sun_x, sun_y, 24, fill((255, 236, 190)))
        canvas.restore()
        canvas.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(left, top, right, bottom), 22, 22), stroke(GRID, 1.5))
        gfx.text(canvas, "Low sun", sun_x + 58, sun_y - 46, 22, SUNLIT, "demi")
        gfx.text(canvas, f"{self.altitude_deg:.0f}° up", sun_x + 58, sun_y - 20, 20, FG, alpha=0.75)
        gfx.chip(canvas, "Sight zone", center_x, max(top + 34, center_y - state["range_m"] * PIXELS_PER_M - 30), 21, FG, PLATE, align="center",
                 weight="demi", edge=SIGHT)
        gfx.text(canvas, f"A recorded drive, played at {PLAYBACK:g}× speed", left + 24, bottom - 22, 20, MUTED)

    def readout(self, canvas, t, state, at):
        shown = gfx.ramp(t, at(0.0) + 0.2, at(0.0) + 0.7)
        gfx.label(canvas, "Sight range", SIDE_X, 290, 19, MUTED, shown)
        width = gfx.text(canvas, f"{state['range_m']:.0f}", SIDE_X, 392, 104, FG, "demi", alpha=shown)
        gfx.text(canvas, "m", SIDE_X + width + 14, 392, 44, MUTED, "medium", alpha=shown)
        bar = 420.0
        gfx.rounded_rect(canvas, SIDE_X, 420, bar, 12, 6, fill(GRID, shown))
        gfx.rounded_rect(canvas, SIDE_X, 420, max(12.0, bar * state["range_m"] / self.full_m), 12, 6, fill(SIGHT, shown))
        gfx.label(canvas, "Speed", SIDE_X + 500, 290, 19, MUTED, shown)
        width = gfx.text(canvas, f"{state['speed_kmh']:.0f}", SIDE_X + 500, 392, 104, FG, "demi", alpha=shown)
        gfx.text(canvas, "km/h", SIDE_X + 500 + width + 14, 392, 44, MUTED, "medium", alpha=shown)
        gfx.text(canvas, "The driver slows until it can stop within what it sees.", SIDE_X, 484, 25, MUTED, alpha=shown)
        for row, (share, words) in enumerate(POINTS):
            told = gfx.ease_out(gfx.ramp(t, at(share), at(share) + 0.5))
            if told <= 0:
                continue
            y = 590 + row * 136 + 12 * (1 - told)
            canvas.drawLine(SIDE_X, y - 30, SIDE_X, y + 56, stroke(SIGHT, 5, told, cap="butt"))
            for line_number, line in enumerate(gfx.wrap(words, 31, 700, "medium")):
                gfx.text(canvas, line, SIDE_X + 28, y + line_number * 42, 31, FG, "medium", alpha=told)

    def draw(self, canvas, t, begin, end):
        def at(share):
            return begin + share * (end - begin)

        state = self.state(t, begin)
        self.panel(canvas, t, state)
        self.readout(canvas, t, state, at)
        marker(canvas, 0, gfx.ramp(t, begin + 0.2, begin + 0.7))


class Visibility:
    """The sight range the driver had in four of the study's conditions, to one scale."""

    def __init__(self, data):
        self.rows = data["conditions"]
        self.full_m = data["sight"]["model"]["range_m"]
        self.least_m = data["sight"]["model"]["least_m"]
        self.altitude_deg, _ = sun_position(data["sight"]["time_of_day_h"])

    def draw(self, canvas, t, begin, end):
        def at(share):
            return begin + share * (end - begin)

        marker(canvas, 1, 1.0)
        shown = gfx.ease_out(gfx.ramp(t, at(0.02), at(0.02) + 0.5))
        rule = [("I", "sight range"), ("R", "  =  max ( "), ("R", f"{self.least_m:g} m ,  {self.full_m:g} m × ( 1 − "), ("I", "visibility loss"),
                ("R", " ) )")]
        gfx.formula(canvas, rule, 96, 318, 46, FG, shown)
        left, right = 640.0, 1700.0
        for row, condition in enumerate(self.rows):
            start = at(0.12 + row * 0.1)
            told = gfx.ease_out(gfx.ramp(t, start, start + 0.5))
            if told <= 0:
                continue
            y = 440 + row * 128
            gfx.text(canvas, condition["label"], 96, y + 2, 34, FG, "demi", alpha=told)
            gfx.text(canvas, NOTES[condition["label"]].format(altitude=self.altitude_deg), 96, y + 38, 23, MUTED, alpha=told)
            reach = (right - left) * condition["range_m"] / self.full_m * gfx.ease(gfx.ramp(t, start + 0.1, start + 1.0))
            canvas.drawLine(left, y - 34, left, y + 34, stroke(GRID, 1.5, told))
            canvas.drawRect(skia.Rect.MakeLTRB(left, y - 22, left + reach, y + 22),
                            gfx.linear((left, 0), (left + max(reach, 1.0), 0), [(SIGHT, 0.14 * told), (SIGHT, 0.5 * told)]))
            canvas.drawLine(left + reach, y - 26, left + reach, y + 26, stroke(SIGHT, 3, told, cap="butt"))
            gfx.rounded_rect(canvas, left - 44, y - 10, 40, 20, 5, fill(ORANGE, told))
            gfx.text(canvas, f"{condition['range_m']:g} m", left + reach + 18, y + 12, 34, FG, "demi", alpha=told)
        ticks = gfx.ramp(t, at(0.12), at(0.12) + 0.5)
        base = 440 + len(self.rows) * 128 - 62
        for meters in (0, 20, 40, 60):
            x = left + (right - left) * meters / self.full_m
            canvas.drawLine(x, base, x, base + 8, stroke(GRID, 1.5, ticks))
            gfx.text(canvas, f"{meters} m", x, base + 36, 21, MUTED, align="center", alpha=ticks)
        noted = gfx.ease_out(gfx.ramp(t, at(0.58), at(0.58) + 0.5))
        gfx.chip(canvas, "A proof of concept: not measured on a camera, lidar, or radar", 96, 992, 26, FG, PLATE, alpha=noted,
                 weight="demi", edge=WARN)
