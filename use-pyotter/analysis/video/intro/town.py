"""One town's morning forecast and the plan made on it: what the planner knows, and what it decides."""
import math
import random

import skia

from . import gfx
from .gfx import BG, BLUE, FG, GRID, MUTED, ORANGE, TEAL, WARN, fill, stroke

START = 60.0
DECIDE = 76.0
ROLL = 92.0
END = 98.0
MAP_SCALE = 3.2
MAP_LEFT, MAP_TOP = 112.0, 244.0
SIDE_X = 1030.0
LANE = (40, 45, 56)
SUNLIT = (255, 218, 140)
# Each roll is played back over about one drive's worth of time.
ROLL_SPAN_S = 60.0
ROLL_FROM_S, ROLL_EACH_S = ROLL + 0.3, 1.85
MINI_WIDTH, MINI_GAP, MINI_TOP = 228.0, 44.0, 430.0
SLOW_BELOW_KMH = 45.0
LOW_SUN_BELOW_DEG = 25.0


# Where a speed tag sits when the default, beside the route, would cover something.
TAG_OFFSETS = {0: (76, 0)}
CALLOUT_OFFSET = (0, -64)
SHORTEST_LABEL_AT = 0.3


class Town:
    def __init__(self, data):
        forecast = data["forecast"]
        self.forecast = forecast
        self.lanes = forecast["lanes"]
        xs = [x for lane in self.lanes.values() for x, _ in lane["points"]]
        ys = [y for lane in self.lanes.values() for _, y in lane["points"]]
        self.low = (min(xs), min(ys))
        self.size = ((max(xs) - min(xs)) * MAP_SCALE, (max(ys) - min(ys)) * MAP_SCALE)
        self.paths = {name: gfx.polyline([self.place(x, y) for x, y in lane["points"]]) for name, lane in self.lanes.items()}
        density = {name: lane["pedestrian_per_s"] / lane["length_m"] for name, lane in self.lanes.items()}
        most = max(density.values())
        usual = sorted(density.values())[len(density) // 2]
        self.walkers = {name: math.sqrt(value / most) for name, value in density.items()}
        self.busiest_ratio = most / usual
        self.busiest_at = self.middle(max(self.lanes, key=lambda name: self.lanes[name]["pedestrian_per_s"]))
        self.glare = {name: lane["visibility_loss"] for name, lane in self.lanes.items()}
        exposed = max(self.lanes, key=lambda name: self.glare[name] * self.lanes[name]["length_m"])
        self.exposed_at = self.middle(exposed)
        self.sun = forecast["sun"]
        self.town = forecast["name"].split("-")[0].capitalize()
        azimuth = math.radians(self.sun["azimuth_deg"])
        reach = self.size[0] / 2 + 84
        self.sun_at = (MAP_LEFT + self.size[0] / 2 + reach * math.cos(azimuth), MAP_TOP + self.size[1] / 2 + reach * math.sin(azimuth))
        mini = MINI_WIDTH / (self.size[0] / MAP_SCALE)
        self.mini_scale = mini
        self.mini_height = self.size[1] / MAP_SCALE * mini
        self.mini_paths = [gfx.polyline([((x - self.low[0]) * mini, (y - self.low[1]) * mini) for x, y in lane["points"]])
                           for lane in self.lanes.values()]
        self.plan = self.route("risk-aware")
        self.shortest = self.route("naive")
        self.rolls = [{"seed": roll["seed"], "events": [event for event in roll["events"] if event["t"] <= ROLL_SPAN_S]}
                      for roll in forecast["rolls"]]
        rng = random.Random(2)
        names = sorted(self.lanes)
        self.unknowns = []
        for _ in range(9):
            points = self.lanes[rng.choice(names)]["points"]
            self.unknowns.append((self.place(*points[len(points) // 2]), rng.uniform(0.3, 3.4)))

    def place(self, x, y):
        return MAP_LEFT + (x - self.low[0]) * MAP_SCALE, MAP_TOP + (y - self.low[1]) * MAP_SCALE

    def middle(self, name):
        points = self.lanes[name]["points"]
        return self.place(*points[len(points) // 2])

    def route(self, mode):
        """A planned route as screen points, with each step's stretch of distance and its target speed."""
        points, steps, driven = [], [], 0.0
        for step in self.forecast["routes"][mode]:
            lane = self.lanes[step["segment"]]["points"]
            cumulative = gfx.lengths(lane)
            piece = gfx.part(lane, step["start_m"], step["end_m"], cumulative)
            points += [self.place(x, y) for x, y in piece]
            length = step["end_m"] - step["start_m"]
            steps.append({"from_m": driven, "to_m": driven + length, "speed_kmh": step["speed_kmh"],
                          "junction": self.lanes[step["segment"]]["junction"]})
            driven += length
        cumulative = gfx.lengths(points)
        return {"points": points, "lengths": cumulative, "steps": steps, "meters": driven,
                "pixels_per_meter": cumulative[-1] / driven}

    # The map.

    def draw_roads(self, canvas, drawn):
        """The lanes of the town, drawn in from the left as `drawn` goes from 0 to 1."""
        if drawn < 1:
            canvas.save()
            canvas.clipRect(skia.Rect.MakeLTRB(0, 0, MAP_LEFT - 20 + (self.size[0] + 40) * drawn, gfx.H))
        for name, path in self.paths.items():
            canvas.drawPath(path, stroke((30, 34, 43), 13.0))
        for name, path in self.paths.items():
            canvas.drawPath(path, stroke(LANE, 8.6))
        if drawn < 1:
            canvas.restore()

    def draw_walkers(self, canvas, strength, t):
        """Pedestrian rate per meter of lane: brighter lanes are busier."""
        if strength <= 0:
            return
        for name, path in self.paths.items():
            level = self.walkers[name]
            shimmer = 0.9 + 0.1 * math.sin(t * 2.2 + self.lanes[name]["length_m"])
            canvas.drawPath(path, stroke(TEAL, 15.0, 0.42 * level * level * strength, blur=5))
            canvas.drawPath(path, stroke(gfx.mix((52, 92, 100), (120, 236, 236), level), 4.4, (0.25 + 0.75 * level) * strength * shimmer))

    def draw_glare(self, canvas, strength):
        """Expected visibility loss per lane: lanes that head into the low sun are lit."""
        if strength <= 0:
            return
        for name, path in self.paths.items():
            loss = self.glare[name]
            if loss < 0.02:
                continue
            canvas.drawPath(path, stroke(SUNLIT, 20.0, 0.34 * loss * strength, blur=7))
            canvas.drawPath(path, stroke(SUNLIT, 8.6, 0.62 * loss * strength))

    def draw_sun(self, canvas, strength, t):
        """The sun at the edge of the map, on the side the forecast's time of day puts it."""
        if strength <= 0:
            return
        x, y = self.sun_at
        canvas.drawCircle(x, y, 120, gfx.radial((x, y), 120, [(SUNLIT, 0.42 * strength), (SUNLIT, 0.0)], blend=skia.BlendMode.kPlus))
        for ray in range(12):
            angle = ray * math.pi / 6 + t * 0.12
            inner, outer = 30, 40 + 5 * math.sin(t * 1.6 + ray)
            canvas.drawLine(x + inner * math.cos(angle), y + inner * math.sin(angle), x + outer * math.cos(angle), y + outer * math.sin(angle),
                            stroke(SUNLIT, 3.2, 0.9 * strength))
        canvas.drawCircle(x, y, 21, fill((255, 236, 190), strength))
        gfx.text(canvas, "Low sun", x, y + 78, 22, SUNLIT, "demi", "center", strength)
        gfx.text(canvas, f"{self.sun['altitude_deg']:.0f}° up", x, y + 106, 20, MUTED, align="center", alpha=strength)

    def draw_unknowns(self, canvas, t):
        for (x, y), at in self.unknowns:
            shown = gfx.window(t - START, at, at + 1.5, 0.35)
            if shown > 0:
                canvas.drawCircle(x, y, 19, fill((30, 34, 43), 0.95 * shown))
                canvas.drawCircle(x, y, 19, stroke(MUTED, 1.6, 0.8 * shown))
                gfx.text(canvas, "?", x, y + 9, 26, FG, "demi", "center", shown)

    def draw_roll(self, canvas, t):
        """Events of three rolls of the forecast, each played back in turn."""
        for index, roll in enumerate(self.rolls):
            begin = ROLL_FROM_S + index * ROLL_EACH_S
            shown = gfx.window(t, begin, begin + ROLL_EACH_S, 0.2)
            if shown <= 0:
                continue
            clock = ROLL_SPAN_S * gfx.ramp(t, begin + 0.1, begin + 1.5)
            for event in roll["events"]:
                if event["t"] > clock:
                    continue
                age = (clock - event["t"]) / ROLL_SPAN_S
                x, y = self.place(*event["xy"])
                grow = gfx.pop(gfx.clamp(age * 14))
                canvas.drawCircle(x, y, 15 * grow, gfx.radial((x, y), 15 * grow, [(TEAL, 0.7 * shown), (TEAL, 0.0)], blend=skia.BlendMode.kPlus))
                canvas.drawCircle(x, y, 5.5 * grow, fill((190, 250, 250), shown))

    # The route.

    def draw_plan(self, canvas, route, drawn, slow_pulse=0.0, alpha=1.0):
        """The planned route up to `drawn` of its length, each step in the color of its target speed."""
        reach = route["meters"] * drawn
        scale = route["pixels_per_meter"]
        whole = gfx.part(route["points"], 0.0, reach * scale, route["lengths"])
        if len(whole) < 2:
            return
        canvas.drawPath(gfx.polyline(whole), stroke(BLUE, 24, 0.20 * alpha, blur=9))
        canvas.drawPath(gfx.polyline(whole), stroke(BG, 13, 0.8 * alpha))
        for step in route["steps"]:
            if step["from_m"] >= reach:
                break
            piece = gfx.part(route["points"], step["from_m"] * scale, min(step["to_m"], reach) * scale, route["lengths"])
            if len(piece) < 2:
                continue
            slow = step["speed_kmh"] < SLOW_BELOW_KMH
            if slow and slow_pulse > 0:
                canvas.drawPath(gfx.polyline(piece), stroke(WARN, 28, 0.45 * slow_pulse * alpha, blur=7))
            canvas.drawPath(gfx.polyline(piece), stroke(WARN if slow else BLUE, 8.0, alpha))

    def pin(self, canvas, point, name, grow, flag=False, side=1, rise=-34, away=26):
        if grow <= 0:
            return
        x, y = point
        size = gfx.pop(grow)
        canvas.drawCircle(x, y, 22 * size, fill(BG, 0.6, blur=5))
        canvas.drawCircle(x, y, 13 * size, fill(FG))
        canvas.drawCircle(x, y, 8 * size, fill(BG))
        if flag:
            canvas.drawCircle(x, y, 4.2 * size, fill(FG))
        gfx.chip(canvas, name, x + side * away, y + rise, 23, FG, (30, 34, 42), alpha=gfx.clamp(grow),
                 align="left" if side > 0 else "right", weight="demi")

    def tagged_steps(self):
        """The first step of the route and the slowest step of each slowed stretch."""
        steps = self.plan["steps"]
        tagged, run = [0], []
        for index, step in enumerate(steps + [{"speed_kmh": SLOW_BELOW_KMH}]):
            if step["speed_kmh"] < SLOW_BELOW_KMH:
                run.append(index)
            elif run:
                tagged.append(min(run, key=lambda i: steps[i]["speed_kmh"]))
                run = []
        return tagged

    def speed_tags(self, canvas, t):
        """The target speed on a few steps of the route, shown as the route reaches them."""
        route = self.plan
        drawn = gfx.ramp(t, DECIDE + 2.4, DECIDE + 7.0)
        for index in self.tagged_steps():
            step = route["steps"][index]
            middle = (step["from_m"] + step["to_m"]) / 2
            if middle > route["meters"] * drawn:
                continue
            x, y, heading = gfx.along(route["points"], middle * route["pixels_per_meter"], route["lengths"])
            dx, dy = TAG_OFFSETS.get(index, (58 * math.cos(heading + math.pi / 2), 58 * math.sin(heading + math.pi / 2)))
            slow = step["speed_kmh"] < SLOW_BELOW_KMH
            reached = t - (DECIDE + 2.4 + 4.6 * middle / route["meters"])
            gfx.chip(canvas, f"{step['speed_kmh']:.0f} km/h", x + dx, y + dy, 21, BG, WARN if slow else BLUE,
                     alpha=gfx.clamp(reached * 4) * (1 - gfx.glide(t, DECIDE + 7.6, DECIDE + 8.2)), align="center", weight="bold")

    # The side column.

    def inputs(self, canvas, t, alpha):
        """The three things the planner is given, appearing as the narration names them."""
        altitude = self.sun["altitude_deg"]
        sky = ", at night" if altitude < 0 else ", with the sun low" if altitude < LOW_SUN_BELOW_DEG else ""
        rows = [("forecast", "Lane forecast", "How likely each hazard is on each lane", 64.6),
                ("weather", "Weather", "Clear", 66.3),
                ("clock", "Time of day", f"{clock_text(self.forecast['time_of_day_h'])}{sky}", 67.6)]
        gfx.label(canvas, "The planner is given", SIDE_X, 292, 19, MUTED, alpha * gfx.ramp(t, 64.2, 64.7))
        for index, (icon, name, value, at) in enumerate(rows):
            shown = alpha * gfx.ease_out(gfx.ramp(t, at, at + 0.5))
            if shown <= 0:
                continue
            y = 372 + index * 152 + 14 * (1 - shown)
            canvas.drawCircle(SIDE_X + 44, y + 22, 44, fill((30, 34, 43), shown))
            canvas.drawCircle(SIDE_X + 44, y + 22, 44, stroke(GRID, 2, shown))
            canvas.save()
            canvas.translate(SIDE_X + 44, y + 22)
            ICONS[icon](canvas, shown)
            canvas.restore()
            gfx.text(canvas, name, SIDE_X + 118, y + 14, 40, FG, "demi", alpha=shown)
            gfx.text(canvas, value, SIDE_X + 118, y + 56, 28, MUTED, alpha=shown)

    def legend(self, canvas, t, alpha):
        """What the two layers of the forecast say, with the forecast's own rates."""
        rows = [(TEAL, "Pedestrians", "are likeliest on a few streets",
                 f"about {self.busiest_ratio:.0f} times likelier there than on a typical lane", 69.3),
                (SUNLIT, "Low sun", "hides hazards on roads that face it",
                 "the forecast gives each lane its expected loss of visibility", 72.6)]
        for index, (rgb, name, what, rate, at) in enumerate(rows):
            shown = alpha * gfx.ease_out(gfx.ramp(t, at, at + 0.5))
            if shown <= 0:
                continue
            y = 356 + index * 226
            canvas.drawLine(SIDE_X, y - 26, SIDE_X, y + 104, stroke(rgb, 6, shown, cap="butt"))
            gfx.text(canvas, name, SIDE_X + 34, y + 8, 44, FG, "demi", alpha=shown)
            gfx.text(canvas, what, SIDE_X + 34, y + 56, 30, FG, alpha=shown * 0.9)
            gfx.text(canvas, rate, SIDE_X + 34, y + 98, 25, MUTED, alpha=shown)

    def roll_maps(self, canvas, t, alpha):
        """Three rolls of the forecast side by side: the same odds, different pedestrians."""
        if alpha <= 0:
            return
        gfx.text(canvas, "One forecast, three possible mornings", SIDE_X, 318, 40, FG, "demi", alpha=alpha)
        gfx.text(canvas, "Each seed draws its own pedestrians from the same odds.", SIDE_X, 364, 27, MUTED, alpha=alpha)
        for index, roll in enumerate(self.rolls):
            begin = ROLL_FROM_S + index * ROLL_EACH_S
            shown = alpha * gfx.ramp(t, ROLL_FROM_S + index * 0.15, ROLL_FROM_S + 0.4 + index * 0.15)
            live = gfx.window(t, begin, begin + ROLL_EACH_S, 0.2)
            clock = ROLL_SPAN_S * gfx.ramp(t, begin + 0.1, begin + 1.5)
            left = SIDE_X + index * (MINI_WIDTH + MINI_GAP)
            gfx.rounded_rect(canvas, left - 10, MINI_TOP - 10, MINI_WIDTH + 20, self.mini_height + 20, 14,
                             fill((24, 27, 34), (0.6 + 0.4 * live) * shown))
            gfx.rounded_rect(canvas, left - 10, MINI_TOP - 10, MINI_WIDTH + 20, self.mini_height + 20, 14,
                             stroke(gfx.mix(GRID, TEAL, live), 1.5 + live, shown))
            canvas.save()
            canvas.translate(left, MINI_TOP)
            for path in self.mini_paths:
                canvas.drawPath(path, stroke((58, 64, 78), 2.0, shown))
            for event in roll["events"]:
                if event["t"] > clock:
                    continue
                x = (event["xy"][0] - self.low[0]) * self.mini_scale
                y = (event["xy"][1] - self.low[1]) * self.mini_scale
                canvas.drawCircle(x, y, 3.3, fill((150, 240, 240), 0.9 * shown))
            canvas.restore()
            gfx.text(canvas, f"Seed {roll['seed']}", left + MINI_WIDTH / 2, MINI_TOP + self.mini_height + 52, 28,
                     gfx.mix(MUTED, FG, live), "demi", "center", shown)
        gfx.text(canvas, "Pedestrians who step out during one minute of driving", SIDE_X, MINI_TOP + self.mini_height + 116, 24, MUTED,
                 alpha=alpha * gfx.ramp(t, ROLL_FROM_S + 0.6, ROLL_FROM_S + 1.0))

    def speed_chart(self, canvas, t, alpha):
        """The plan's target speed against distance along the route."""
        route = self.plan
        left, right, top, bottom = SIDE_X + 86, SIDE_X + 780, 356, 640
        drawn = gfx.ramp(t, DECIDE + 2.4, DECIDE + 7.0)
        gfx.text(canvas, "Target speed along the route", SIDE_X, 304, 36, FG, "demi", alpha=alpha)

        def at(meters, kmh):
            return left + (right - left) * meters / route["meters"], bottom - (bottom - top) * kmh / 60

        for kmh in (0, 20, 40, 60):
            y = at(0, kmh)[1]
            canvas.drawLine(left, y, right, y, stroke(GRID, 1.5, alpha))
            gfx.text(canvas, str(kmh), left - 16, y + 8, 22, MUTED, align="right", alpha=alpha)
        gfx.text(canvas, "km/h", left - 16, top - 22, 20, MUTED, align="right", alpha=alpha)
        for meters in range(0, int(route["meters"]) + 1, 200):
            x = at(meters, 0)[0]
            canvas.drawLine(x, bottom, x, bottom + 8, stroke(GRID, 1.5, alpha))
            gfx.text(canvas, f"{meters} m", x, bottom + 36, 22, MUTED, align="center", alpha=alpha)
        reach = route["meters"] * drawn
        pulse = gfx.window(t, DECIDE + 11.6, DECIDE + 15.6, 0.4)
        for step in route["steps"]:
            if step["from_m"] >= reach:
                break
            slow = step["speed_kmh"] < SLOW_BELOW_KMH
            x0, y = at(step["from_m"], step["speed_kmh"])
            x1 = at(min(step["to_m"], reach), 0)[0]
            rgb = WARN if slow else BLUE
            canvas.drawRect(skia.Rect.MakeLTRB(x0, y, x1, bottom), fill(rgb, (0.16 + 0.22 * pulse * slow) * alpha))
            canvas.drawLine(x0, y, x1, y, stroke(rgb, 5, alpha, cap="butt"))
        for rgb, name, x in ((BLUE, "at or near the limit", SIDE_X + 86), (WARN, "slowed on an exposed stretch", SIDE_X + 400)):
            canvas.drawLine(x, 716, x + 36, 716, stroke(rgb, 5, alpha, cap="butt"))
            gfx.text(canvas, name, x + 50, 724, 24, MUTED, alpha=alpha)

    def choices(self, canvas, t, alpha):
        """The two ways the plan trades time for safety."""
        slowed = sum(1 for step in self.plan["steps"] if step["speed_kmh"] < SLOW_BELOW_KMH)
        words = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
        rows = [(BLUE, "Take a detour", "away from the low sun and the busiest streets", DECIDE + 8.4),
                (WARN, "Slow down", f"on exposed stretches: here, {words[slowed]} segments", DECIDE + 11.6)]
        for index, (rgb, name, what, at) in enumerate(rows):
            shown = alpha * gfx.ease_out(gfx.ramp(t, at, at + 0.5))
            if shown <= 0:
                continue
            y = 800 + index * 0
            x = SIDE_X + index * 420
            canvas.drawLine(x, y - 30, x, y + 44, stroke(rgb, 6, shown, cap="butt"))
            gfx.text(canvas, name, x + 24, y, 34, FG, "demi", alpha=shown)
            for row, line in enumerate(gfx.wrap(what, 23, 350)):
                gfx.text(canvas, line, x + 24, y + 34 + row * 30, 23, MUTED, alpha=shown)

    def draw(self, canvas, t):
        deciding = gfx.glide(t, DECIDE - 0.3, DECIDE + 0.5)
        rolling = gfx.window(t, ROLL, END + 1, 0.3)
        planning = 1 - gfx.ramp(t, ROLL - 0.3, ROLL + 0.1)
        self.draw_roads(canvas, gfx.glide(t, START + 0.2, START + 2.4))
        if t < DECIDE + 1:
            self.draw_unknowns(canvas, t)
        layer = 1 - 0.72 * deciding
        glare = gfx.glide(t, 72.5, 73.3)
        self.draw_sun(canvas, (0.55 * gfx.glide(t, 67.6, 68.4) + 0.45 * glare) * (1 - 0.45 * deciding), t)
        self.draw_glare(canvas, glare * layer * (1 - 0.5 * rolling))
        self.draw_walkers(canvas, gfx.glide(t, 64.8, 66.0) * layer * (1 - 0.5 * gfx.window(t, 72.6, DECIDE, 0.5)), t)
        self.draw_roll(canvas, t)
        if t > DECIDE:
            self.draw_decision(canvas, t)
        gfx.label(canvas, self.town, MAP_LEFT, MAP_TOP + self.size[1] + 44, 18, MUTED, gfx.ramp(t, START + 1.5, START + 2.2))
        self.inputs(canvas, t, gfx.window(t, START, 69.0, 0.35))
        self.legend(canvas, t, gfx.window(t, 69.0, DECIDE + 0.1, 0.35))
        self.roll_maps(canvas, t, gfx.window(t, ROLL + 0.1, END + 1, 0.35))
        self.speed_chart(canvas, t, gfx.ramp(t, DECIDE + 1.6, DECIDE + 2.2) * planning)
        self.choices(canvas, t, planning)
        self.callout(canvas, "Busiest streets", self.busiest_at, TEAL, gfx.window(t, 69.8, 72.5, 0.3))
        self.callout(canvas, "Driving into the sun", self.exposed_at, SUNLIT, gfx.window(t, 73.0, DECIDE + 0.1, 0.3))

    def callout(self, canvas, words, point, rgb, shown):
        if shown <= 0:
            return
        x, y = point
        dx, dy = CALLOUT_OFFSET
        canvas.drawLine(x, y, x + dx, y + dy + 18, stroke(rgb, 2, 0.8 * shown))
        canvas.drawCircle(x, y, 5, fill(rgb, shown))
        gfx.chip(canvas, words, x + dx, y + dy, 23, FG, (30, 34, 42), alpha=shown, align="center", weight="demi", edge=rgb)

    def draw_decision(self, canvas, t):
        detour = gfx.window(t, DECIDE + 8.2, ROLL + 0.2, 0.5)
        if detour > 0:
            shortest = self.shortest
            piece = gfx.part(shortest["points"], 0.0, shortest["lengths"][-1] * gfx.glide(t, DECIDE + 8.2, DECIDE + 9.8), shortest["lengths"])
            if len(piece) > 1:
                canvas.drawPath(gfx.polyline(piece), stroke(BG, 11, 0.8 * detour))
                canvas.drawPath(gfx.polyline(piece), stroke(ORANGE, 5, detour, dash=(14, 10), cap="butt"))
        self.draw_plan(canvas, self.plan, gfx.ramp(t, DECIDE + 2.4, DECIDE + 7.0), slow_pulse=gfx.window(t, DECIDE + 11.6, DECIDE + 15.6, 0.4))
        self.pin(canvas, self.plan["points"][0], "Origin", gfx.ramp(t, DECIDE + 0.6, DECIDE + 1.1), side=-1, rise=8, away=34)
        self.pin(canvas, self.plan["points"][-1], "Destination", gfx.ramp(t, DECIDE + 1.4, DECIDE + 1.9), flag=True, rise=46, away=20)
        self.speed_tags(canvas, t)
        if detour > 0:
            x, y, _ = gfx.along(shortest["points"], shortest["lengths"][-1] * SHORTEST_LABEL_AT, shortest["lengths"])
            gfx.chip(canvas, "Shortest path", x, y - 38, 22, FG, (30, 34, 42), alpha=gfx.ramp(t, DECIDE + 9.6, DECIDE + 10.0) * detour,
                     align="center", weight="demi", edge=ORANGE)


def clock_text(hour):
    whole = int(hour) % 24
    minutes = int(round((hour - int(hour)) * 60))
    return f"{(whole - 1) % 12 + 1}:{minutes:02d} {'am' if whole < 12 else 'pm'}"


def forecast_icon(canvas, alpha):
    for row, width in enumerate((30, 22, 34)):
        y = -13 + row * 13
        canvas.drawLine(-18, y, -18 + width, y, stroke((TEAL, SUNLIT, TEAL)[row], 5, alpha))


def weather_icon(canvas, alpha):
    canvas.drawCircle(0, 0, 10, fill(FG, alpha))
    for ray in range(8):
        angle = ray * math.pi / 4
        canvas.drawLine(15 * math.cos(angle), 15 * math.sin(angle), 21 * math.cos(angle), 21 * math.sin(angle), stroke(FG, 3.2, alpha))


def clock_icon(canvas, alpha):
    canvas.drawCircle(0, 0, 19, stroke(FG, 3.5, alpha))
    canvas.drawLine(0, 0, 0, -12, stroke(FG, 3.5, alpha))
    canvas.drawLine(0, 0, 5.5, -9.5, stroke(FG, 3.5, alpha))


ICONS = {"forecast": forecast_icon, "weather": weather_icon, "clock": clock_icon}
