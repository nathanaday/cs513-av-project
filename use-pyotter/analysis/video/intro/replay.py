"""A top-down replay of the recorded drive: the car, the road users around it, and the lanes under them."""
import math
from bisect import bisect_left

import skia

from . import gfx, street
from .gfx import BG, FG, GREEN, GRID, MUTED, ORANGE, fill, stroke

# The footprint of the car the study drives, a Tesla Model 3, and the radius the gap allows a pedestrian.
CAR_HALF_LENGTH_M = 2.4
CAR_HALF_WIDTH_M = 1.08
WALKER_RADIUS_M = 0.4
ROAD = (46, 51, 63)


def at_time(times, values, time):
    """A value of a sampled series at `time`, between its two nearest samples."""
    index = bisect_left(times, time)
    if index <= 0:
        return values[0]
    if index >= len(times):
        return values[-1]
    share = (time - times[index - 1]) / (times[index] - times[index - 1])
    return gfx.lerp(values[index - 1], values[index], share)


def angle_at(times, degrees, time):
    index = min(len(times) - 1, max(1, bisect_left(times, time)))
    share = gfx.clamp((time - times[index - 1]) / (times[index] - times[index - 1]))
    turn = (degrees[index] - degrees[index - 1] + 180) % 360 - 180
    return math.radians(degrees[index - 1] + turn * share)


class Replay:
    def __init__(self, drive):
        self.signals = drive["signals"]
        self.times = self.signals["time_s"]
        self.users = drive["users"]
        self.lanes = [gfx.polyline(lane["points"]) for lane in drive["lanes"]]

        def base(canvas):
            for lane in self.lanes:
                canvas.drawPath(lane, stroke((30, 34, 43), 5.4))
            for lane in self.lanes:
                canvas.drawPath(lane, stroke(ROAD, 3.7))

        self.picture = street.record(base, (-2000, -2000, 2000, 2000))

    def car(self, time):
        return (at_time(self.times, self.signals["x"], time), at_time(self.times, self.signals["y"], time),
                angle_at(self.times, self.signals["yaw_deg"], time))

    def present(self, time):
        """Every road user on the road at `time`, as (user, x, y, heading)."""
        found = []
        for user in self.users:
            if user["t"][0] <= time <= user["t"][-1]:
                found.append((user, at_time(user["t"], user["x"], time), at_time(user["t"], user["y"], time),
                              angle_at(user["t"], user["yaw"], time)))
        return found

    def nearest_walker(self, time):
        """The pedestrian closest to the car's body, and the two ends of the gap between them."""
        x, y, heading = self.car(time)
        best = None
        for user, ux, uy, _ in self.present(time):
            if user["kind"] != "pedestrian":
                continue
            dx, dy = ux - x, uy - y
            forward = dx * math.cos(heading) + dy * math.sin(heading)
            side = -dx * math.sin(heading) + dy * math.cos(heading)
            near_forward = gfx.clamp(forward, -CAR_HALF_LENGTH_M, CAR_HALF_LENGTH_M)
            near_side = gfx.clamp(side, -CAR_HALF_WIDTH_M, CAR_HALF_WIDTH_M)
            distance = math.hypot(forward - near_forward, side - near_side)
            if best is None or distance < best[0]:
                on_car = (x + near_forward * math.cos(heading) - near_side * math.sin(heading),
                          y + near_forward * math.sin(heading) + near_side * math.cos(heading))
                reach = max(1e-6, distance)
                on_walker = (ux + (on_car[0] - ux) * WALKER_RADIUS_M / reach, uy + (on_car[1] - uy) * WALKER_RADIUS_M / reach)
                best = (distance, on_car, on_walker, (ux, uy))
        return best

    def ahead(self, time):
        """The road user in the car's path that is closest ahead."""
        x, y, heading = self.car(time)
        best = None
        for user, ux, uy, _ in self.present(time):
            dx, dy = ux - x, uy - y
            forward = dx * math.cos(heading) + dy * math.sin(heading)
            side = -dx * math.sin(heading) + dy * math.cos(heading)
            if forward > 0 and abs(side) < 1.8 and (best is None or forward < best[0]):
                best = (forward, (ux, uy))
        return best

    def draw(self, canvas, rect, time, scale=17.0, alpha=1.0, gap=0.0, ahead=0.0, contact=0.0):
        """Draw the scene at drive time `time` inside `rect`, centered on the car.

        `gap`, `ahead` and `contact` (0 to 1) show the measured gap to the nearest pedestrian,
        mark the road user ahead, and mark a contact.
        """
        if alpha <= 0:
            return
        left, top, right, bottom = rect
        frame = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(*rect), 18, 18)
        canvas.saveLayerAlpha(skia.Rect.MakeLTRB(left - 4, top - 4, right + 4, bottom + 60), int(255 * alpha))
        canvas.drawRRect(frame, fill((16, 18, 23)))
        canvas.save()
        canvas.clipRRect(frame, True)
        x, y, heading = self.car(time)
        camera = street.Camera((x, y), scale, ((left + right) / 2, (top + bottom) / 2))
        camera.apply(canvas)
        canvas.drawPicture(self.picture)
        for user, ux, uy, turn in self.present(time):
            if user["kind"] == "pedestrian":
                continue
            street.car(canvas, ux, uy, turn, (104, 112, 130), length=2 * (user["half_length_m"] or 2.3),
                       width=2 * (user["half_width_m"] or 1.0))
        street.car(canvas, x, y, heading, ORANGE, length=2 * CAR_HALF_LENGTH_M, width=2 * CAR_HALF_WIDTH_M)
        for index, (user, ux, uy, turn) in enumerate(self.present(time)):
            if user["kind"] == "pedestrian":
                street.person(canvas, ux, uy, turn, street.CLOTHES[index % len(street.CLOTHES)], stride=time * 8 + index, size=1.9)
        nearest = self.nearest_walker(time)
        if gap > 0 and nearest:
            _, on_car, on_walker, center = nearest
            canvas.drawCircle(*center, 1.05, stroke(GREEN, 0.12, gap))
            canvas.drawLine(*on_car, *on_walker, stroke(GREEN, 0.16, gap))
            for end in (on_car, on_walker):
                canvas.drawCircle(*end, 0.2, fill(GREEN, gap))
        if contact > 0 and nearest:
            street.ring(canvas, *nearest[3], 1.25, gfx.WARN, contact, width=0.14)
        in_path = self.ahead(time)
        if ahead > 0 and in_path:
            street.ring(canvas, *in_path[1], 1.2, GREEN, ahead, width=0.13)
            canvas.drawLine(x, y, *in_path[1], stroke(GREEN, 0.14, ahead, dash=(0.5, 0.4), cap="butt"))
        canvas.restore()
        canvas.drawRRect(frame, stroke(GRID, 2))
        gfx.label(canvas, "Replay of the recording", left + 4, bottom + 38, 16, MUTED)
        gfx.text(canvas, f"t = {time:.1f} s", right - 4, bottom + 40, 24, FG, "demi", "right")
        canvas.restore()
        if gap > 0 and nearest:
            middle = camera.project((nearest[1][0] + nearest[2][0]) / 2, (nearest[1][1] + nearest[2][1]) / 2)
            value = at_time(self.times, self.signals["raw_gap_m"], time)
            gfx.chip(canvas, f"{value:.2f} m", middle[0] - 18, middle[1], 24, BG, GREEN, alpha=gap * alpha, align="right", weight="bold")
