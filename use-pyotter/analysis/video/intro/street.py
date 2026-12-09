"""Top-down street pieces, drawn in meters: roads, buildings, cars, pedestrians, signals and lights."""
import math
import random

import skia

from . import gfx
from .gfx import BG, FG, ORANGE, RED, fill, stroke

GROUND = (22, 25, 31)
SIDEWALK = (37, 41, 50)
ASPHALT = (27, 30, 37)
MARKING = (150, 155, 165)
ROOF = (43, 48, 58)
ROOF_EDGE = (62, 68, 81)
GRASS = (24, 37, 33)
LEAF = (38, 66, 53)
HEADLIGHT = (255, 236, 200)
LAMP = (255, 196, 120)
SKIN = (233, 196, 160)
CLOTHES = [(121, 163, 220), (220, 150, 120), (160, 200, 150), (205, 180, 110), (190, 150, 210), (150, 200, 205)]
PAINTS = [(126, 134, 150), (96, 108, 130), (150, 150, 146), (88, 96, 108), (140, 122, 110)]

LANE_M = 3.5
CAR_LENGTH_M = 4.6
CAR_WIDTH_M = 1.9


class Camera:
    """Maps world meters to the screen: `center` lands on `anchor`, at `scale` pixels per meter."""

    def __init__(self, center, scale, anchor=(gfx.W / 2, gfx.H / 2)):
        self.center = center
        self.scale = scale
        self.anchor = anchor

    def apply(self, canvas):
        canvas.translate(*self.anchor)
        canvas.scale(self.scale, self.scale)
        canvas.translate(-self.center[0], -self.center[1])

    def project(self, x, y):
        return (self.anchor[0] + (x - self.center[0]) * self.scale,
                self.anchor[1] + (y - self.center[1]) * self.scale)

    def bounds(self, margin=10.0):
        """The world rectangle on screen, with a margin in meters."""
        half_width = gfx.W / self.scale
        half_height = gfx.H / self.scale
        return (self.center[0] - half_width - margin, self.center[1] - half_height - margin,
                self.center[0] + half_width + margin, self.center[1] + half_height + margin)


def record(draw, bounds=(-5000, -5000, 5000, 5000)):
    """Record static drawing once, to replay under any camera."""
    recorder = skia.PictureRecorder()
    draw(recorder.beginRecording(skia.Rect(*bounds)))
    return recorder.finishRecordingAsPicture()


def road(canvas, points, width, curb=0.35, sidewalk=2.6):
    """Asphalt with a sidewalk on both sides."""
    path = gfx.polyline(points)
    if sidewalk:
        canvas.drawPath(path, stroke(SIDEWALK, width + 2 * sidewalk, cap="butt"))
    canvas.drawPath(path, stroke((52, 57, 68), width + 2 * curb, cap="butt"))
    canvas.drawPath(path, stroke(ASPHALT, width, cap="butt"))


def dashes(canvas, points, alpha=0.55, width=0.16, dash=(3.0, 6.0), rgb=MARKING):
    canvas.drawPath(gfx.polyline(points), stroke(rgb, width, alpha, dash=dash, cap="butt"))


def line(canvas, points, alpha=0.7, width=0.16, rgb=MARKING):
    canvas.drawPath(gfx.polyline(points), stroke(rgb, width, alpha, cap="butt"))


def crosswalk(canvas, x, y, span, depth=3.2, vertical=True, alpha=0.6):
    """Stripes across a road `span` wide. `vertical` means walkers cross along y."""
    count = int(span / 1.1)
    for index in range(count):
        offset = -span / 2 + (index + 0.5) * span / count
        if vertical:
            canvas.drawRect(skia.Rect.MakeXYWH(x - depth / 2, y + offset - 0.28, depth, 0.56), fill(MARKING, alpha))
        else:
            canvas.drawRect(skia.Rect.MakeXYWH(x + offset - 0.28, y - depth / 2, 0.56, depth), fill(MARKING, alpha))


def building(canvas, x, y, width, height, rng, tone=0.0, shadow=(1.2, 1.6)):
    """A roof seen from above, with a parapet line and a few roof units."""
    base = gfx.mix(ROOF, (58, 63, 76), tone)
    gfx.rounded_rect(canvas, x + shadow[0], y + shadow[1], width, height, 0.6, fill((8, 9, 12), 0.55, blur=0.9))
    gfx.rounded_rect(canvas, x, y, width, height, 0.6, fill(base))
    shade = gfx.linear((x, y), (x + width, y + height), [((255, 255, 255), 0.07), ((0, 0, 0), 0.10)])
    gfx.rounded_rect(canvas, x, y, width, height, 0.6, shade)
    gfx.rounded_rect(canvas, x + 0.7, y + 0.7, width - 1.4, height - 1.4, 0.3, stroke(ROOF_EDGE, 0.14, 0.8))
    for _ in range(rng.randint(1, 3)):
        unit_w, unit_h = rng.uniform(1.4, 3.2), rng.uniform(1.2, 2.4)
        if width < unit_w + 4 or height < unit_h + 4:
            continue
        unit_x = x + rng.uniform(1.6, width - unit_w - 1.6)
        unit_y = y + rng.uniform(1.6, height - unit_h - 1.6)
        gfx.rounded_rect(canvas, unit_x + 0.3, unit_y + 0.4, unit_w, unit_h, 0.2, fill((10, 11, 14), 0.5))
        gfx.rounded_rect(canvas, unit_x, unit_y, unit_w, unit_h, 0.2, fill(gfx.mix(base, (90, 96, 110), 0.5)))


def block(canvas, x, y, width, height, rng, gap=1.6):
    """Fill a lot with a row of buildings of varied size."""
    cursor = x
    while cursor < x + width - 6:
        lot = min(rng.uniform(11, 24), x + width - cursor)
        if x + width - (cursor + lot) < 8:
            lot = x + width - cursor
        depth = height * rng.uniform(0.72, 1.0)
        top = y + (height - depth) * rng.choice((0.0, 1.0))
        building(canvas, cursor, top, lot - gap, depth, rng, tone=rng.uniform(0, 0.6))
        cursor += lot


def tree(canvas, x, y, radius, rng, shadow=(0.9, 1.2)):
    canvas.drawCircle(x + shadow[0], y + shadow[1], radius, fill((8, 9, 12), 0.5, blur=0.6))
    canvas.drawCircle(x, y, radius, fill(LEAF))
    for _ in range(4):
        angle, reach = rng.uniform(0, math.tau), rng.uniform(0.2, 0.55) * radius
        tint = gfx.mix(LEAF, (70, 110, 84), rng.uniform(0.2, 0.7))
        canvas.drawCircle(x + reach * math.cos(angle), y + reach * math.sin(angle), radius * rng.uniform(0.4, 0.6), fill(tint, 0.8))


def light_pool(canvas, x, y, radius, rgb=LAMP, strength=0.22):
    canvas.drawCircle(x, y, radius, gfx.radial((x, y), radius, [(rgb, strength), (rgb, strength * 0.35), (rgb, 0.0)],
                                               blend=skia.BlendMode.kPlus))


def beams(canvas, x, y, heading, strength=1.0, reach=34.0, length=CAR_LENGTH_M):
    """Headlight glow on the road ahead of a car."""
    if strength <= 0:
        return
    canvas.save()
    canvas.translate(x, y)
    canvas.rotate(math.degrees(heading))
    path = skia.Path()
    front = length / 2 - 0.2
    path.moveTo(front, -0.75)
    path.lineTo(front + reach, -reach * 0.30)
    path.quadTo(front + reach * 1.12, 0, front + reach, reach * 0.30)
    path.lineTo(front, 0.75)
    path.close()
    paint = gfx.radial((front, 0), reach * 1.05, [(HEADLIGHT, 0.34 * strength), (HEADLIGHT, 0.12 * strength), (HEADLIGHT, 0.0)],
                       blend=skia.BlendMode.kPlus)
    paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 0.9))
    canvas.drawPath(path, paint)
    canvas.restore()


def car(canvas, x, y, heading, rgb=ORANGE, braking=0.0, lights=0.0, length=CAR_LENGTH_M, width=CAR_WIDTH_M,
        alpha=1.0, hazard=0.0):
    """A car seen from above, its front toward `heading` (radians)."""
    canvas.save()
    canvas.translate(x, y)
    canvas.rotate(math.degrees(heading))
    if alpha < 1:
        canvas.saveLayerAlpha(skia.Rect.MakeXYWH(-length, -length, 2 * length, 2 * length), int(255 * alpha))
    half_length, half_width = length / 2, width / 2
    gfx.rounded_rect(canvas, -half_length + 0.35, -half_width + 0.45, length, width, 0.7, fill((5, 6, 8), 0.6, blur=0.45))
    gfx.rounded_rect(canvas, -half_length, -half_width, length, width, 0.62, fill(rgb))
    sheen = gfx.linear((0, -half_width), (0, half_width), [((255, 255, 255), 0.22), ((255, 255, 255), 0.0), ((0, 0, 0), 0.22)])
    gfx.rounded_rect(canvas, -half_length, -half_width, length, width, 0.62, sheen)
    glass = gfx.mix(rgb, (12, 14, 18), 0.86)
    gfx.rounded_rect(canvas, -half_length * 0.56, -half_width * 0.82, length * 0.60, width * 0.82, 0.42, fill(glass))
    gfx.rounded_rect(canvas, -half_length * 0.32, -half_width * 0.70, length * 0.30, width * 0.70, 0.3,
                     fill(gfx.mix(rgb, (255, 255, 255), 0.12)))
    for side in (-1, 1):
        lamp_y = side * half_width * 0.62
        canvas.drawOval(skia.Rect.MakeXYWH(half_length - 0.42, lamp_y - 0.26, 0.34, 0.52),
                        fill(gfx.mix((205, 208, 214), HEADLIGHT, lights)))
        tail = gfx.mix((120, 34, 34), (255, 70, 60), max(braking, hazard))
        canvas.drawOval(skia.Rect.MakeXYWH(-half_length + 0.06, lamp_y - 0.30, 0.30, 0.60), fill(tail))
        if lights > 0:
            canvas.drawCircle(half_length - 0.2, lamp_y, 0.9, gfx.radial((half_length - 0.2, lamp_y), 0.9,
                              [(HEADLIGHT, 0.8 * lights), (HEADLIGHT, 0.0)], blend=skia.BlendMode.kPlus))
        glow = max(braking, hazard)
        if glow > 0:
            canvas.drawCircle(-half_length, lamp_y, 1.5, gfx.radial((-half_length, lamp_y), 1.5,
                              [((255, 60, 50), 0.75 * glow), ((255, 60, 50), 0.0)], blend=skia.BlendMode.kPlus))
    if alpha < 1:
        canvas.restore()
    canvas.restore()


def person(canvas, x, y, heading, rgb, stride=0.0, size=1.0, alpha=1.0):
    """A walker seen from above: shoulders, head, and feet that swing with `stride`."""
    canvas.save()
    canvas.translate(x, y)
    canvas.rotate(math.degrees(heading))
    canvas.scale(size, size)
    canvas.drawOval(skia.Rect.MakeXYWH(-0.22, -0.34, 0.64, 0.84), fill((5, 6, 8), 0.5 * alpha, blur=0.12))
    swing = 0.24 * math.sin(stride)
    for side in (-1, 1):
        canvas.drawOval(skia.Rect.MakeXYWH(side * swing - 0.13, side * 0.14 - 0.08, 0.30, 0.16), fill((30, 32, 38), alpha))
    canvas.drawOval(skia.Rect.MakeXYWH(-0.17, -0.31, 0.34, 0.62), fill(rgb, alpha))
    canvas.drawCircle(0.02, 0, 0.145, fill(SKIN, alpha))
    canvas.restore()


def signal(canvas, x, y, heading, state, glow=1.0):
    """A traffic light head lying beside the road. `state` is red, yellow or green."""
    lamps = {"red": (255, 82, 72), "yellow": (255, 196, 70), "green": (80, 226, 140)}
    canvas.save()
    canvas.translate(x, y)
    canvas.rotate(math.degrees(heading))
    gfx.rounded_rect(canvas, -1.75, -0.62, 3.5, 1.24, 0.5, fill((9, 10, 13)))
    gfx.rounded_rect(canvas, -1.75, -0.62, 3.5, 1.24, 0.5, stroke((70, 76, 90), 0.1))
    for index, name in enumerate(("red", "yellow", "green")):
        center = -1.1 + index * 1.1
        lit = name == state
        canvas.drawCircle(center, 0, 0.4, fill(lamps[name] if lit else gfx.mix(lamps[name], BG, 0.82)))
        if lit:
            canvas.drawCircle(center, 0, 2.6, gfx.radial((center, 0), 2.6, [(lamps[name], 0.7 * glow), (lamps[name], 0.0)],
                                                         blend=skia.BlendMode.kPlus))
    canvas.restore()


def stop_glow(canvas, x0, y0, x1, y1, state, strength=1.0):
    """Tint a stop line with the color of its light."""
    lamps = {"red": (255, 82, 72), "yellow": (255, 196, 70), "green": (80, 226, 140)}
    canvas.drawLine(x0, y0, x1, y1, stroke(lamps[state], 1.6, 0.35 * strength, blur=1.0, cap="butt"))
    canvas.drawLine(x0, y0, x1, y1, stroke(gfx.mix(lamps[state], FG, 0.2), 0.32, 0.95, cap="butt"))


def sight(canvas, x, y, heading, reach, rgb=ORANGE, spread=0.30, alpha=1.0, length=CAR_LENGTH_M):
    """The stretch of road a car can see: a fan from its front out to `reach` meters."""
    if reach <= 0 or alpha <= 0:
        return
    canvas.save()
    canvas.translate(x + math.cos(heading) * length / 2, y + math.sin(heading) * length / 2)
    canvas.rotate(math.degrees(heading))
    path = skia.Path()
    path.moveTo(0, 0)
    path.arcTo(skia.Rect.MakeLTRB(-reach, -reach, reach, reach), -math.degrees(spread), 2 * math.degrees(spread), False)
    path.close()
    canvas.drawPath(path, gfx.radial((0, 0), reach, [(rgb, 0.30 * alpha), (rgb, 0.16 * alpha), (rgb, 0.05 * alpha)]))
    edge = skia.Path()
    edge.addArc(skia.Rect.MakeLTRB(-reach, -reach, reach, reach), -math.degrees(spread), 2 * math.degrees(spread))
    canvas.drawPath(edge, stroke(rgb, 0.22, 0.9 * alpha))
    for side in (-1, 1):
        canvas.drawLine(0, 0, reach * math.cos(spread), side * reach * math.sin(spread), stroke(rgb, 0.1, 0.35 * alpha))
    canvas.restore()


def ring(canvas, x, y, radius, rgb=RED, alpha=1.0, width=0.18):
    """A marker around something the car has noticed."""
    if alpha <= 0:
        return
    canvas.drawCircle(x, y, radius, stroke(rgb, width * 2.4, 0.35 * alpha, blur=0.35))
    canvas.drawCircle(x, y, radius, stroke(rgb, width, alpha))


def crowd(seed, count, x, y, width, height):
    """People standing in a rectangle, as (x, y, heading, color, phase) tuples."""
    rng = random.Random(seed)
    people = []
    for _ in range(count):
        people.append((x + rng.random() * width, y + rng.random() * height, rng.uniform(0, math.tau),
                       rng.choice(CLOTHES), rng.uniform(0, math.tau)))
    return people


def motion(t, stops):
    """Position along a straight drive given (time, speed in m/s) keys, integrating linear speed changes."""
    distance = 0.0
    for (t0, v0), (t1, v1) in zip(stops, stops[1:]):
        if t <= t0:
            break
        span = min(t, t1) - t0
        slope = (v1 - v0) / (t1 - t0)
        distance += v0 * span + 0.5 * slope * span * span
    if t > stops[-1][0]:
        distance += stops[-1][1] * (t - stops[-1][0])
    return distance


def speed(t, stops):
    if t <= stops[0][0]:
        return stops[0][1]
    for (t0, v0), (t1, v1) in zip(stops, stops[1:]):
        if t <= t1:
            return gfx.lerp(v0, v1, (t - t0) / (t1 - t0))
    return stops[-1][1]


def slowing(t, stops, step=0.1):
    """How hard the car is braking at `t`, from 0 to 1, for its brake lights."""
    change = (speed(t + step, stops) - speed(t, stops)) / step
    return gfx.clamp(-change / 3.0)
