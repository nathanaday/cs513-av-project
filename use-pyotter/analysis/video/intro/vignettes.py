"""The four street scenes of the motivation: reacting to what the car sees, low sun, a red-light runner, a crowd."""
import math
import random

import skia

from . import gfx, street
from .gfx import BG, FG, ORANGE, RED, fill, stroke
from .street import CAR_LENGTH_M, LANE_M, Camera

WALKER_SIZE = 2.5
CROWD_SIZE = 1.9
SIGHT_SPREAD = 0.2
KMH = 1 / 3.6


def follow(car_x, scale, lead=0.2, height=0.0, anchor_y=gfx.H / 2 + 30):
    """A camera that keeps a car heading right in the left part of the frame."""
    return Camera((car_x + lead * gfx.W / scale, height), scale, (gfx.W / 2, anchor_y))


def shade(canvas, rgb, alpha):
    canvas.drawRect(skia.Rect.MakeWH(gfx.W, gfx.H), fill(rgb, alpha))


def street_base(canvas, rng, left, right, top="buildings", bottom="buildings", parking=None):
    """A two-lane street along y = 0 with sidewalks, lane marks, trees and a row of buildings on each side."""
    canvas.drawRect(skia.Rect.MakeLTRB(left - 50, -90, right + 50, 90), fill(street.GROUND))
    extra = 2.4 if parking else 0.0
    center = extra / 2 if parking == "bottom" else -extra / 2 if parking == "top" else 0.0
    street.road(canvas, [(left - 50, center), (right + 50, center)], 2 * LANE_M + extra, sidewalk=3.0)
    street.dashes(canvas, [(left - 50, 0), (right + 50, 0)], dash=(3.0, 5.0))
    if parking:
        edge = LANE_M if parking == "bottom" else -LANE_M
        street.line(canvas, [(left - 50, edge), (right + 50, edge)], alpha=0.25, width=0.12)
    for side, kind in ((-1, top), (1, bottom)):
        curb = LANE_M + (extra if (parking == "bottom") == (side == 1) and parking else 0.0)
        if kind != "buildings":
            continue
        cursor = left - 40
        while cursor < right + 40:
            width = rng.uniform(34, 58)
            depth = rng.uniform(16, 24)
            y = side * (curb + 4.4) if side == 1 else -(curb + 4.4) - depth
            street.block(canvas, cursor, y, width, depth, rng)
            cursor += width + rng.choice((2.0, 2.0, 7.0))
        x = left - 40 + rng.uniform(0, 8)
        while x < right + 40:
            street.tree(canvas, x, side * (curb + 1.7), rng.uniform(1.1, 1.6), rng)
            x += rng.uniform(11, 19)


class Reactive:
    """8 s to 15 s: the car sees a pedestrian step into the road, and stops for them."""

    START = 8.0
    SCALE = 20.0
    DRIVE = [(0.0, 11.0), (2.6, 11.0), (4.6, 0.0), (5.3, 0.0), (7.6, 6.5)]
    CROSSING_X = 47.0
    SEEN_AT = 2.3

    def __init__(self):
        rng = random.Random(3)
        self.parked = [(x, rng.choice(street.PAINTS)) for x in (-21.0, -14.5, 2.0, 21.5, 28.2, 61.0, 74.0, 80.6)]

        def base(canvas):
            street_base(canvas, rng, -60, 150, parking="top")
            street.crosswalk(canvas, self.CROSSING_X, 0, 2 * LANE_M)

        self.picture = street.record(base)

    def draw(self, canvas, t):
        u = t - self.START
        car_x = street.motion(u, self.DRIVE)
        camera = follow(car_x, self.SCALE, lead=0.17)
        walker_y = -7.4 + 2.2 * max(0.0, u)
        seen = gfx.ramp(u, self.SEEN_AT, self.SEEN_AT + 0.3)
        canvas.save()
        camera.apply(canvas)
        canvas.drawPicture(self.picture)
        street.sight(canvas, car_x, LANE_M / 2, 0.0, 34.0, spread=SIGHT_SPREAD)
        for x, paint in self.parked:
            street.car(canvas, x, -LANE_M - 1.25, math.pi, paint)
        other_x = 120 - 10.5 * (u + 1.0)
        street.car(canvas, other_x, -LANE_M / 2, math.pi, (118, 128, 148))
        street.ring(canvas, self.CROSSING_X, walker_y, 1.5 + 0.25 * math.sin(u * 7), RED, seen * gfx.window(u, self.SEEN_AT, 5.2, 0.3))
        street.person(canvas, self.CROSSING_X, walker_y, math.pi / 2, street.CLOTHES[0], stride=u * 9, size=WALKER_SIZE)
        street.car(canvas, car_x, LANE_M / 2, 0.0, ORANGE, braking=street.slowing(u, self.DRIVE))
        canvas.restore()


class Glare:
    """15 s to 27 s: on a highway into a low sun, the car sees a slow truck late."""

    START = 15.0
    SCALE = 15.0
    LANE_Y = 6.75
    CRUISE = 100 * KMH
    SLOW = 40 * KMH
    BRAKE_AT = 7.2
    DRIVE = [(0.0, CRUISE), (BRAKE_AT, CRUISE), (BRAKE_AT + 2.39, SLOW), (12.5, SLOW)]
    TRUCK_LENGTH = 7.4
    CLEAR_SIGHT_M = 60.0
    GLARE_SIGHT_M = 24.0

    def __init__(self):
        rng = random.Random(5)
        front_at_brake = street.motion(self.BRAKE_AT, self.DRIVE) + CAR_LENGTH_M / 2
        self.truck_start = front_at_brake + self.GLARE_SIGHT_M + self.TRUCK_LENGTH / 2 - self.SLOW * self.BRAKE_AT
        self.ruler_x = front_at_brake
        self.trees = []
        x = -120.0
        while x < 620:
            for side in (-1, 1):
                if rng.random() < 0.8:
                    self.trees.append((x + rng.uniform(-6, 6), side * rng.uniform(17, 40), rng.uniform(1.8, 3.4)))
            x += rng.uniform(7, 15)

        def base(canvas):
            canvas.drawRect(skia.Rect.MakeLTRB(-200, -90, 700, 90), fill((23, 31, 30)))
            for row in range(-80, 90, 9):
                canvas.drawLine(-200, row, 700, row + 4, stroke((28, 38, 36), 3.0, 0.7, cap="butt"))
            for side in (-1, 1):
                middle = side * 5.0
                canvas.drawLine(-200, middle, 700, middle, stroke((44, 49, 58), 9.6, cap="butt"))
                canvas.drawLine(-200, middle, 700, middle, stroke(street.ASPHALT, 9.0, cap="butt"))
                for edge in (1.5, 8.5):
                    street.line(canvas, [(-200, side * edge), (700, side * edge)], alpha=0.6)
                street.dashes(canvas, [(-200, side * 5.0), (700, side * 5.0)], dash=(4.0, 8.0))
            canvas.drawLine(-200, 0, 700, 0, stroke((60, 66, 78), 0.5, cap="butt"))
            for post in range(-200, 700, 12):
                canvas.drawCircle(post, 0, 0.32, fill((96, 102, 116)))
            for x, y, radius in self.trees:
                canvas.drawOval(skia.Rect.MakeLTRB(x - radius * 5.5, y - radius * 0.75, x + radius * 0.4, y + radius * 0.75),
                                fill((6, 8, 9), 0.42, blur=0.8))
            tree_rng = random.Random(9)
            for x, y, radius in self.trees:
                street.tree(canvas, x, y, radius, tree_rng, shadow=(-0.5, 0.2))

        self.picture = street.record(base)
        self.traffic = [(rng.uniform(-150, 900), rng.choice((-3.25, -6.75)), rng.choice(street.PAINTS)) for _ in range(9)]

    def long_shadow(self, canvas, x, y, length, glare):
        canvas.drawRect(skia.Rect.MakeLTRB(x - length / 2 - 13 * glare, y - 0.85, x, y + 0.85), fill((5, 6, 8), 0.4 * glare, blur=0.7))

    def draw(self, canvas, t):
        u = t - self.START
        glare = gfx.glide(u, 0.8, 4.6)
        car_x = street.motion(u, self.DRIVE)
        truck_x = self.truck_start + self.SLOW * u
        reach = gfx.lerp(self.CLEAR_SIGHT_M, self.GLARE_SIGHT_M, glare)
        seen = gfx.ramp(u, self.BRAKE_AT - 0.05, self.BRAKE_AT + 0.25)
        camera = follow(car_x, self.SCALE, lead=0.24, anchor_y=gfx.H / 2 + 10)
        canvas.save()
        camera.apply(canvas)
        canvas.drawPicture(self.picture)
        street.sight(canvas, car_x, self.LANE_Y, 0.0, reach, rgb=gfx.mix(ORANGE, (255, 214, 150), 0.4 * glare), spread=0.17)
        for start, lane, paint in self.traffic:
            x = start - 26.0 * u
            self.long_shadow(canvas, x, lane, CAR_LENGTH_M, glare)
            street.car(canvas, x, lane, math.pi, paint)
        self.long_shadow(canvas, truck_x, self.LANE_Y, self.TRUCK_LENGTH, glare)
        self.long_shadow(canvas, car_x, self.LANE_Y, CAR_LENGTH_M, glare)
        self.rulers(canvas, u)
        beyond = gfx.clamp((truck_x - self.TRUCK_LENGTH / 2 - car_x - CAR_LENGTH_M / 2 - reach) / 30.0)
        truck(canvas, truck_x, self.LANE_Y, self.TRUCK_LENGTH, alpha=1 - 0.8 * beyond * glare)
        street.ring(canvas, truck_x - self.TRUCK_LENGTH / 2, self.LANE_Y, 2.6 + 0.3 * math.sin(u * 7), RED,
                    seen * gfx.window(u, self.BRAKE_AT, self.BRAKE_AT + 2.6, 0.3), width=0.26)
        street.car(canvas, car_x, self.LANE_Y, 0.0, ORANGE, braking=street.slowing(u, self.DRIVE))
        canvas.restore()
        self.sun(canvas, glare, u)
        tip = camera.project(car_x + CAR_LENGTH_M / 2 + reach, self.LANE_Y)
        gfx.chip(canvas, f"Sees {reach:.0f} m ahead", tip[0] + 14, tip[1] - 118, 26, FG, (30, 34, 42),
                 alpha=gfx.window(u, 0.5, self.BRAKE_AT + 0.4, 0.4), align="center", weight="demi", edge=ORANGE)
        self.ruler_labels(canvas, camera, u)

    def rulers(self, canvas, u):
        """How far a car travels in one second, laid on the road from where the truck was first seen."""
        shown = gfx.window(u, self.BRAKE_AT + 0.2, 11.7, 0.4)
        if shown <= 0:
            return
        for row, (speed_kmh, rgb) in enumerate(((100, FG), (50, gfx.MUTED))):
            y = self.LANE_Y + 4.6 + row * 3.6
            end = self.ruler_x + speed_kmh * KMH * gfx.glide(u, self.BRAKE_AT + 0.2 + 0.5 * row, self.BRAKE_AT + 1.0 + 0.5 * row)
            canvas.drawLine(self.ruler_x, y, end, y, stroke(rgb, 0.28, shown))
            for x in (self.ruler_x, end):
                canvas.drawLine(x, y - 0.9, x, y + 0.9, stroke(rgb, 0.28, shown))

    def ruler_labels(self, canvas, camera, u):
        for row, (speed_kmh, rgb) in enumerate(((100, FG), (50, gfx.MUTED))):
            shown = gfx.window(u, self.BRAKE_AT + 0.9 + 0.5 * row, 11.7, 0.4)
            x, y = camera.project(self.ruler_x + speed_kmh * KMH, self.LANE_Y + 4.6 + row * 3.6)
            gfx.text(canvas, f"1 second at {speed_kmh} km/h: {speed_kmh * KMH:.0f} m", x + 22, y + 10, 28, rgb,
                     "demi" if row == 0 else "medium", alpha=shown)

    def sun(self, canvas, glare, u):
        """Light from a sun low over the road ahead, washing out the right of the frame."""
        if glare <= 0:
            return
        center = (gfx.W + 120, gfx.H / 2 + 60)
        shade(canvas, (255, 150, 60), 0.05 * glare)
        flicker = 1 + 0.03 * math.sin(u * 5.3)
        canvas.drawRect(skia.Rect.MakeWH(gfx.W, gfx.H), gfx.radial(center, 1900, [
            ((255, 236, 200), 0.95 * glare * flicker), ((255, 196, 120), 0.55 * glare), ((255, 150, 70), 0.20 * glare),
            ((255, 130, 60), 0.0)], blend=skia.BlendMode.kPlus))
        for index in range(7):
            y = center[1] + (index - 3) * 54 + 20 * math.sin(index * 2.1)
            length = 1500 - 130 * abs(index - 3)
            ray = gfx.linear((gfx.W, y), (gfx.W - length, y), [((255, 226, 180), 0.20 * glare), ((255, 226, 180), 0.0)])
            ray.setBlendMode(skia.BlendMode.kPlus)
            ray.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 9))
            canvas.drawRect(skia.Rect.MakeLTRB(gfx.W - length, y - 5, gfx.W, y + 5), ray)


def truck(canvas, x, y, length, alpha=1.0):
    """A box truck heading right. A low `alpha` leaves it faint, as when glare hides it."""
    half = length / 2
    canvas.saveLayerAlpha(skia.Rect.MakeLTRB(x - length, y - 4, x + length, y + 4), int(255 * alpha))
    gfx.rounded_rect(canvas, x - half + 0.4, y - 1.2 + 0.5, length, 2.4, 0.4, fill((5, 6, 8), 0.6, blur=0.5))
    gfx.rounded_rect(canvas, x - half, y - 1.22, length - 1.9, 2.44, 0.25, fill((158, 162, 170)))
    gfx.rounded_rect(canvas, x - half + 0.3, y - 0.95, length - 2.5, 1.9, 0.15, stroke((120, 124, 134), 0.12))
    gfx.rounded_rect(canvas, x + half - 1.75, y - 1.1, 1.75, 2.2, 0.45, fill((92, 104, 126)))
    gfx.rounded_rect(canvas, x + half - 1.0, y - 0.9, 0.6, 1.8, 0.2, fill((16, 18, 24)))
    for side in (-1, 1):
        canvas.drawOval(skia.Rect.MakeXYWH(x - half + 0.04, y + side * 0.85 - 0.3, 0.26, 0.6), fill((200, 52, 46)))
    canvas.restore()


class RedLight:
    """27 s to 39 s: the car's light turns green, and a driver on the cross street runs the red."""

    START = 27.0
    SCALE = 22.0
    STOP_X = -8.5
    GREEN_AT = 8.0
    DRIVE = [(0.0, 12.5), (0.6, 12.5), (3.2, 0.0), (8.45, 0.0), (9.95, 3.75), (10.5, 0.0), (11.1, 0.0), (13.0, 4.5)]
    RUNNER_SPEED = 17.0
    RUNNER_CENTER_AT = 10.72

    def __init__(self):
        rng = random.Random(21)
        stopped_at = self.STOP_X - 0.5 - CAR_LENGTH_M / 2
        self.start_x = stopped_at - street.motion(4.0, self.DRIVE)
        self.cross = [(-1.75, 1, 1.4, 0), (1.75, -1, 2.3, 1), (-1.75, 1, 3.6, 2), (1.75, -1, 4.6, 3), (-1.75, 1, 5.6, 4)]
        self.lamps = [(x, y) for x in (-34, -12, 12, 34) for y in (-6.6, 6.6)] + [(x, y) for y in (-30, -14, 14, 30) for x in (-6.6, 6.6)]

        def base(canvas):
            canvas.drawRect(skia.Rect.MakeLTRB(-90, -70, 90, 70), fill(street.GROUND))
            street.road(canvas, [(-90, 0), (90, 0)], 2 * LANE_M, sidewalk=3.0)
            street.road(canvas, [(0, -70), (0, 70)], 2 * LANE_M, sidewalk=3.0)
            canvas.drawRect(skia.Rect.MakeLTRB(-90, -LANE_M, 90, LANE_M), fill(street.ASPHALT))
            canvas.drawRect(skia.Rect.MakeLTRB(-LANE_M, -70, LANE_M, 70), fill(street.ASPHALT))
            for sign in (-1, 1):
                street.dashes(canvas, [(sign * 9.5, 0), (sign * 90, 0)], dash=(3.0, 5.0))
                street.dashes(canvas, [(0, sign * 9.5), (0, sign * 70)], dash=(3.0, 5.0))
                street.crosswalk(canvas, sign * 6.1, 0, 2 * LANE_M)
                street.crosswalk(canvas, 0, sign * 6.1, 2 * LANE_M, vertical=False)
            for sx in (-1, 1):
                for sy in (-1, 1):
                    corner_x, corner_y = sx * 8.2, sy * 8.2
                    width, depth = 70, 52
                    x = corner_x if sx == 1 else corner_x - width
                    y = corner_y if sy == 1 else corner_y - depth
                    cursor = x
                    while cursor < x + width - 4:
                        lot = rng.uniform(16, 26)
                        size = rng.uniform(18, 26)
                        top = y if sy == 1 else y + depth - size
                        street.building(canvas, cursor, top, min(lot, x + width - cursor) - 1.6, size, rng, tone=rng.uniform(0, 0.6))
                        cursor += lot
            for x, y in self.lamps:
                canvas.drawCircle(x, y, 0.3, fill((120, 124, 134)))

        self.picture = street.record(base)

    def lights(self, u):
        """The state of our light and of the cross street's light."""
        ours = "green" if u >= self.GREEN_AT else "red"
        cross = "green" if u < 6.3 else "yellow" if u < 7.3 else "red"
        return ours, cross

    def draw(self, canvas, t):
        u = t - self.START
        car_x = self.start_x + street.motion(u, self.DRIVE)
        runner_y = (u - self.RUNNER_CENTER_AT) * self.RUNNER_SPEED
        ours, cross = self.lights(u)
        focus = gfx.glide(u, 8.6, 10.4)
        camera = Camera((gfx.lerp(-6.0, -2.0, focus), 0.0), self.SCALE * (1 + 0.12 * focus), (gfx.W / 2, gfx.H / 2 + 36))
        canvas.save()
        camera.apply(canvas)
        canvas.drawPicture(self.picture)
        canvas.drawRect(skia.Rect.MakeLTRB(-100, -80, 100, 80), fill((6, 9, 20), 0.46))
        for x, y in self.lamps:
            street.light_pool(canvas, x, y, 13.0, strength=0.16)
        street.stop_glow(canvas, self.STOP_X, 0.15, self.STOP_X, LANE_M, ours)
        street.stop_glow(canvas, -self.STOP_X, -0.15, -self.STOP_X, -LANE_M, ours)
        street.stop_glow(canvas, -0.15, self.STOP_X, -LANE_M, self.STOP_X, cross)
        street.stop_glow(canvas, 0.15, -self.STOP_X, LANE_M, -self.STOP_X, cross)
        cars = []
        for lane_x, direction, at, paint in self.cross:
            y = (u - at) * 11.0 * direction
            cars.append((lane_x, y, direction * math.pi / 2, street.PAINTS[paint], 0.0))
        cars.append((-1.75, runner_y, math.pi / 2, (214, 70, 70), 0.0))
        cars.append((car_x, LANE_M / 2, 0.0, ORANGE, street.slowing(u, self.DRIVE)))
        for x, y, heading, paint, braking in cars:
            street.beams(canvas, x, y, heading, strength=0.85, reach=24)
        trail = gfx.window(u, 9.3, 11.6, 0.3)
        if trail > 0:
            streak = gfx.linear((-1.75, runner_y), (-1.75, runner_y - 16), [((255, 90, 80), 0.5 * trail), ((255, 90, 80), 0.0)])
            streak.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 0.5))
            canvas.drawRect(skia.Rect.MakeLTRB(-2.7, runner_y - 16, -0.8, runner_y), streak)
        for x, y, heading, paint, braking in cars:
            street.car(canvas, x, y, heading, paint, braking=braking, lights=1.0)
        street.signal(canvas, self.STOP_X - 0.4, LANE_M + 3.4, 0.0, ours)
        street.signal(canvas, -self.STOP_X + 0.4, -LANE_M - 3.4, 0.0, ours)
        street.signal(canvas, -LANE_M - 3.4, self.STOP_X - 0.4, math.pi / 2, cross)
        street.signal(canvas, LANE_M + 3.4, -self.STOP_X + 0.4, math.pi / 2, cross)
        near = gfx.ramp(u, 10.5, 10.8)
        street.ring(canvas, -2.9, LANE_M / 2, 1.2 + 3.4 * gfx.ease_out(gfx.ramp(u, 10.5, 11.5)), RED, near * (1 - gfx.ramp(u, 11.0, 11.6)), width=0.2)
        canvas.restore()
        lamp = camera.project(-LANE_M - 3.4, self.STOP_X - 0.4)
        gfx.chip(canvas, "Their light is red", lamp[0] - 30, lamp[1] - 62, 26, FG, (30, 34, 42),
                 alpha=gfx.window(u, 9.5, 12.2, 0.3), align="right", weight="demi", edge=RED)
        ours_at = camera.project(self.STOP_X - 0.4, LANE_M + 3.4)
        gfx.chip(canvas, "Our light is green", ours_at[0] - 40, ours_at[1] + 66, 26, FG, (30, 34, 42),
                 alpha=gfx.window(u, self.GREEN_AT + 0.2, 12.2, 0.3), align="center", weight="demi", edge=(80, 226, 140))


class Crowd:
    """39 s to 50 s: beside a crowded event, a pedestrian steps out between parked cars, and the car yields."""

    START = 39.0
    SCALE = 20.0
    DRIVE = [(0.0, 13.9), (4.4, 13.9), (6.4, 0.0), (8.3, 0.0), (11.5, 8.0)]
    CROSSING_X = 80.5
    SEEN_AT = 4.25

    def __init__(self):
        rng = random.Random(31)
        self.parked = [(x, rng.choice(street.PAINTS)) for x in (8, 14.4, 21, 34, 40.6, 47, 53.6, 60, 66.5, 73, 87.5, 94, 107, 113.4, 126, 133)]
        self.people = street.crowd(4, 210, 22, 9.5, 130, 26) + street.crowd(8, 34, -30, 7.0, 190, 2.2)
        self.strings = [[(20 + 22 * k, 9.0), (31 + 22 * k, 20 + 3 * math.sin(k)), (20 + 22 * (k + 1), 31.0)] for k in range(6)]
        self.tents = [(34 + 31 * k, 30.5, rng.choice(((150, 86, 70), (70, 110, 140), (146, 122, 66)))) for k in range(4)]

        def base(canvas):
            street_base(canvas, rng, -60, 230, bottom="plaza", parking="bottom")
            canvas.drawRect(skia.Rect.MakeLTRB(14, 9.1, 160, 46), fill((34, 37, 45)))
            for x in range(14, 161, 6):
                canvas.drawLine(x, 9.1, x, 46, stroke((40, 44, 53), 0.12, cap="butt"))
            for y in range(10, 46, 6):
                canvas.drawLine(14, y, 160, y, stroke((40, 44, 53), 0.12, cap="butt"))
            street.block(canvas, -60, 10.5, 68, 22, rng)
            street.block(canvas, 166, 10.5, 70, 22, rng)
            for x, y, paint in self.tents:
                gfx.rounded_rect(canvas, x + 0.8, y + 1.0, 16, 9, 0.8, fill((6, 7, 9), 0.5, blur=0.8))
                gfx.rounded_rect(canvas, x, y, 16, 9, 0.8, fill(paint))
                for stripe in range(1, 4):
                    canvas.drawLine(x + stripe * 4, y + 0.4, x + stripe * 4, y + 8.6, stroke(gfx.mix(paint, FG, 0.35), 0.5, 0.5, cap="butt"))
            for x in range(18, 160, 13):
                street.tree(canvas, x, 7.3, 1.2, rng)

        self.picture = street.record(base)

    def draw(self, canvas, t):
        u = t - self.START
        car_x = street.motion(u, self.DRIVE)
        walker_y = 6.9 - 2.0 * max(0.0, u - 2.9)
        seen = gfx.ramp(u, self.SEEN_AT, self.SEEN_AT + 0.25)
        camera = follow(car_x, self.SCALE, lead=0.17, height=10.0, anchor_y=gfx.H / 2 + 60)
        canvas.save()
        camera.apply(canvas)
        canvas.drawPicture(self.picture)
        canvas.drawRect(skia.Rect.MakeLTRB(-200, -80, 400, 90), fill((8, 10, 22), 0.30))
        street.light_pool(canvas, 86, 24, 70, rgb=(255, 190, 120), strength=0.16)
        street.sight(canvas, car_x, LANE_M / 2, 0.0, 34.0, spread=SIGHT_SPREAD)
        for x, paint in self.parked:
            street.car(canvas, x, LANE_M + 1.25, 0.0, paint)
        for index, (x, y, heading, paint, phase) in enumerate(self.people):
            sway_x = 0.35 * math.sin(u * 0.9 + phase)
            sway_y = 0.35 * math.cos(u * 0.7 + phase * 1.7)
            street.person(canvas, x + sway_x, y + sway_y, heading + 0.4 * math.sin(u * 0.6 + phase), paint, stride=u * 3 + phase, size=CROWD_SIZE)
        for string in self.strings:
            path = skia.Path()
            path.moveTo(*string[0])
            path.quadTo(*string[1], *string[2])
            canvas.drawPath(path, stroke((90, 84, 76), 0.08, 0.8))
            measure = skia.PathMeasure(path, False)
            for step in range(15):
                position = measure.getPosTan(measure.getLength() * (step + 0.5) / 15)[0]
                twinkle = 0.75 + 0.25 * math.sin(u * 3 + step * 1.9 + string[0][0])
                canvas.drawCircle(position.x(), position.y(), 1.5, gfx.radial((position.x(), position.y()), 1.5,
                                  [((255, 214, 150), 0.9 * twinkle), ((255, 190, 110), 0.0)], blend=skia.BlendMode.kPlus))
                canvas.drawCircle(position.x(), position.y(), 0.16, fill((255, 240, 214)))
        street.car(canvas, 150 - 12.0 * (u + 2.2), -LANE_M / 2, math.pi, (118, 128, 148), lights=0.6)
        street.ring(canvas, self.CROSSING_X, walker_y, 1.5 + 0.25 * math.sin(u * 7), RED, seen * gfx.window(u, self.SEEN_AT, 7.4, 0.3))
        street.person(canvas, self.CROSSING_X, walker_y, -math.pi / 2, (236, 226, 190), stride=u * 9, size=WALKER_SIZE)
        street.beams(canvas, car_x, LANE_M / 2, 0.0, strength=0.5, reach=26)
        street.car(canvas, car_x, LANE_M / 2, 0.0, ORANGE, braking=street.slowing(u, self.DRIVE), lights=0.7)
        canvas.restore()
