"""Drawing helpers shared by the intro scenes: color, easing, text, formulas and simple shapes."""
import math
from functools import lru_cache

import skia

W, H, FPS = 1920, 1080, 30

# The palette of the team's slides and animations.
BG = (17, 19, 24)
FG = (236, 234, 228)
MUTED = (139, 144, 153)
GRID = (44, 49, 58)
ORANGE = (240, 138, 75)
BLUE = (91, 141, 239)
WARN = (232, 197, 71)
RED = (236, 94, 94)
GREEN = (87, 199, 142)
TEAL = (79, 196, 201)

SANS = ("Avenir Next", "Helvetica Neue", "Inter", "DejaVu Sans")
SERIF = ("STIX Two Text", "Latin Modern Roman", "DejaVu Serif")
SYMBOLS = ("STIX Two Math", "Apple Symbols", "DejaVu Sans")
WEIGHTS = {"regular": 400, "medium": 500, "demi": 600, "bold": 700}


def clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def lerp(a, b, share):
    return a + (b - a) * share


def ramp(t, start, end):
    """Progress of `t` from `start` to `end`, held at 0 before and 1 after."""
    if end <= start:
        return 1.0 if t >= end else 0.0
    return clamp((t - start) / (end - start))


def ease(share):
    """Smooth start and stop."""
    share = clamp(share)
    return share * share * share * (share * (share * 6 - 15) + 10)


def ease_out(share):
    return 1 - (1 - clamp(share)) ** 3


def ease_in(share):
    return clamp(share) ** 3


def pop(share):
    """Grow past full size and settle, for markers that appear."""
    share = clamp(share)
    overshoot = 1.70158
    return 1 + (overshoot + 1) * (share - 1) ** 3 + overshoot * (share - 1) ** 2


def glide(t, start, end):
    return ease(ramp(t, start, end))


def window(t, start, end, fade=0.4):
    """Visibility of something shown from `start` to `end`, fading at both edges."""
    return clamp(min((t - start) / fade, (end - t) / fade))


def keyed(t, keys):
    """A value that eases between (time, value) keys."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t <= t1:
            return lerp(v0, v1, ease(ramp(t, t0, t1)))
    return keys[-1][1]


def color(rgb, alpha=1.0):
    return skia.ColorSetARGB(int(round(255 * clamp(alpha))), int(rgb[0]), int(rgb[1]), int(rgb[2]))


def mix(a, b, share):
    share = clamp(share)
    return tuple(lerp(x, y, share) for x, y in zip(a, b))


def fill(rgb, alpha=1.0, blur=0.0, blend=None):
    paint = skia.Paint(AntiAlias=True, Color=color(rgb, alpha))
    if blur:
        paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    if blend:
        paint.setBlendMode(blend)
    return paint


def stroke(rgb, width, alpha=1.0, dash=None, cap="round", blur=0.0, phase=0.0):
    caps = {"round": skia.Paint.kRound_Cap, "butt": skia.Paint.kButt_Cap, "square": skia.Paint.kSquare_Cap}
    paint = skia.Paint(AntiAlias=True, Color=color(rgb, alpha), Style=skia.Paint.kStroke_Style, StrokeWidth=width,
                       StrokeCap=caps[cap], StrokeJoin=skia.Paint.kRound_Join)
    if dash:
        paint.setPathEffect(skia.DashPathEffect.Make(list(dash), phase))
    if blur:
        paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    return paint


def radial(center, radius, stops, blend=None):
    """A paint that fades from the center outward through (rgb, alpha) stops."""
    colors = [color(rgb, alpha) for rgb, alpha in stops]
    paint = skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeRadial(center, radius, colors))
    if blend:
        paint.setBlendMode(blend)
    return paint


def linear(start, end, stops, positions=None):
    colors = [color(rgb, alpha) for rgb, alpha in stops]
    shader = skia.GradientShader.MakeLinear([start, end], colors, positions)
    return skia.Paint(AntiAlias=True, Shader=shader)


def polyline(points, closed=False):
    path = skia.Path()
    path.addPoly([(float(x), float(y)) for x, y in points], closed)
    return path


def rounded_rect(canvas, x, y, width, height, radius, paint):
    canvas.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x, y, width, height), radius, radius), paint)


# Polylines as lists of points, measured by distance.

def lengths(points):
    total = [0.0]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        total.append(total[-1] + math.hypot(x1 - x0, y1 - y0))
    return total


def along(points, distance, cumulative=None):
    """The point and heading (radians) `distance` along a polyline."""
    cumulative = cumulative or lengths(points)
    distance = clamp(distance, 0.0, cumulative[-1])
    for index in range(1, len(points)):
        if distance <= cumulative[index] or index == len(points) - 1:
            (x0, y0), (x1, y1) = points[index - 1], points[index]
            span = cumulative[index] - cumulative[index - 1]
            share = 0.0 if span == 0 else (distance - cumulative[index - 1]) / span
            return lerp(x0, x1, share), lerp(y0, y1, share), math.atan2(y1 - y0, x1 - x0)
    return points[-1][0], points[-1][1], 0.0


def part(points, start, end, cumulative=None):
    """The stretch of a polyline between two distances."""
    cumulative = cumulative or lengths(points)
    start = clamp(start, 0.0, cumulative[-1])
    end = clamp(end, 0.0, cumulative[-1])
    if end <= start:
        return []
    piece = [along(points, start, cumulative)[:2]]
    for point, distance in zip(points, cumulative):
        if start < distance < end:
            piece.append(point)
    piece.append(along(points, end, cumulative)[:2])
    return piece


# Text.

@lru_cache(None)
def typeface(families, weight=400, italic=False):
    manager = skia.FontMgr()
    slant = skia.FontStyle.kItalic_Slant if italic else skia.FontStyle.kUpright_Slant
    style = skia.FontStyle(weight, skia.FontStyle.kNormal_Width, slant)
    for family in families:
        if manager.matchFamily(family).count():
            return skia.Typeface(family, style)
    return skia.Typeface(None, style)


@lru_cache(None)
def font(families, size, weight=400, italic=False):
    made = skia.Font(typeface(families, weight, italic), size)
    made.setSubpixel(True)
    made.setEdging(skia.Font.Edging.kAntiAlias)
    return made


@lru_cache(4096)
def runs(string, families, size, weight, italic):
    """Split a string into (text, font, width) runs, using the symbol fonts for missing glyphs."""
    main = font(families, size, weight, italic)
    spare = font(SYMBOLS, size, 400, False)
    found = []
    for char in string:
        chosen = main if main.getTypeface().unicharToGlyph(ord(char)) or char == " " else spare
        if found and found[-1][1] is chosen:
            found[-1][0] += char
        else:
            found.append([char, chosen])
    return tuple((text, face, face.measureText(text)) for text, face in found)


def text_width(string, size, weight="regular", families=SANS, italic=False, tracking=0.0):
    width = sum(run[2] for run in runs(string, families, size, WEIGHTS[weight], italic))
    return width + tracking * max(0, len(string) - 1)


def text(canvas, string, x, y, size, rgb=FG, weight="regular", align="left", alpha=1.0, families=SANS,
         italic=False, tracking=0.0):
    """Draw one line with its baseline at `y`. Returns the line's width."""
    if alpha <= 0 or not string:
        return 0.0
    width = text_width(string, size, weight, families, italic, tracking)
    if align == "center":
        x -= width / 2
    elif align == "right":
        x -= width
    paint = fill(rgb, alpha)
    if tracking:
        for char in string:
            for piece, face, advance in runs(char, families, size, WEIGHTS[weight], italic):
                canvas.drawString(piece, x, y, face, paint)
                x += advance
            x += tracking
        return width
    for piece, face, advance in runs(string, families, size, WEIGHTS[weight], italic):
        canvas.drawString(piece, x, y, face, paint)
        x += advance
    return width


def label(canvas, string, x, y, size=17, rgb=MUTED, alpha=1.0, align="left"):
    """A small spaced-out uppercase label, as on the team's slides."""
    return text(canvas, string.upper(), x, y, size, rgb, "demi", align, alpha, tracking=size * 0.14)


def wrap(string, size, limit, weight="regular"):
    lines, current = [], ""
    for word in string.split():
        candidate = f"{current} {word}".strip()
        if current and text_width(candidate, size, weight) > limit:
            lines.append(current)
            current = word
        else:
            current = candidate
    return lines + [current] if current else lines


# Formulas. A formula is a list of (style, text) parts: B bold upright, I italic, R roman, _ subscript.

def formula_width(parts, size):
    width = 0.0
    for style, string in parts:
        scale = 0.62 if style == "_" else 1.0
        width += text_width(string, size * scale, "bold" if style == "B" else "regular", SERIF, style == "I")
    return width


def formula(canvas, parts, x, y, size, rgb=FG, alpha=1.0, align="left", accent=None):
    """Typeset a formula on the baseline `y`. Bold operators take the accent color if one is given."""
    if alpha <= 0:
        return 0.0
    width = formula_width(parts, size)
    if align == "center":
        x -= width / 2
    elif align == "right":
        x -= width
    for style, string in parts:
        scale = 0.62 if style == "_" else 1.0
        drop = size * 0.2 if style == "_" else 0.0
        tint = accent if accent and style == "B" else rgb
        x += text(canvas, string, x, y + drop, size * scale, tint, "bold" if style == "B" else "regular",
                  alpha=alpha, families=SERIF, italic=style == "I")
    return width


def check(canvas, x, y, size, rgb=GREEN, alpha=1.0, progress=1.0):
    """A check mark centered on (x, y), drawn up to `progress`."""
    points = [(x - 0.42 * size, y + 0.02 * size), (x - 0.12 * size, y + 0.32 * size), (x + 0.45 * size, y - 0.34 * size)]
    drawn = part(points, 0.0, lengths(points)[-1] * clamp(progress))
    if len(drawn) > 1:
        canvas.drawPath(polyline(drawn), stroke(rgb, size * 0.17, alpha))


def cross(canvas, x, y, size, rgb=RED, alpha=1.0):
    reach = 0.34 * size
    paint = stroke(rgb, size * 0.17, alpha)
    canvas.drawLine(x - reach, y - reach, x + reach, y + reach, paint)
    canvas.drawLine(x - reach, y + reach, x + reach, y - reach, paint)


def arrow(canvas, x0, y0, x1, y1, rgb, width=3.0, alpha=1.0, head=12.0, both=False):
    paint = stroke(rgb, width, alpha)
    canvas.drawLine(x0, y0, x1, y1, paint)
    angle = math.atan2(y1 - y0, x1 - x0)
    ends = [(x1, y1, angle)] + ([(x0, y0, angle + math.pi)] if both else [])
    for x, y, direction in ends:
        for side in (-1, 1):
            turn = direction + math.pi + side * 0.45
            canvas.drawLine(x, y, x + head * math.cos(turn), y + head * math.sin(turn), paint)


def chip(canvas, string, x, y, size=24, rgb=FG, back=GRID, alpha=1.0, align="left", weight="medium", edge=None):
    """Text on a rounded plate, vertically centered on `y`. Returns the plate's width."""
    if alpha <= 0:
        return 0.0
    pad = size * 0.62
    width = text_width(string, size, weight) + 2 * pad
    height = size * 1.75
    left = x - width / 2 if align == "center" else x - width if align == "right" else x
    rounded_rect(canvas, left, y - height / 2, width, height, height / 2, fill(back, alpha * 0.92))
    if edge:
        rounded_rect(canvas, left, y - height / 2, width, height, height / 2, stroke(edge, 1.5, alpha))
    text(canvas, string, left + pad, y + size * 0.35, size, rgb, weight, alpha=alpha)
    return width
