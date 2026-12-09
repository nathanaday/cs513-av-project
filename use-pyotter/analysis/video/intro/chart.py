"""A line chart whose axes can zoom, for the telemetry of the safety scenes."""
import math
from bisect import bisect_left, bisect_right

import skia

from . import gfx
from .gfx import FG, GRID, MUTED, RED, fill, stroke


def ticks(low, high, target=6):
    """Round values from `low` to `high`, about `target` of them."""
    span = high - low
    if span <= 0:
        return []
    raw = span / target
    power = 10 ** math.floor(math.log10(raw))
    step = min((1, 2, 5, 10), key=lambda factor: abs(factor * power - raw)) * power
    first = math.ceil(low / step - 1e-9) * step
    count = int((high - first) / step + 1e-9) + 1
    return [round(first + index * step, 10) for index in range(count)]


def number(value):
    return f"{value:g}".replace("-", "−")


class Chart:
    def __init__(self, left, top, right, bottom):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom
        self.x0, self.x1, self.y0, self.y1 = 0.0, 1.0, 0.0, 1.0

    def view(self, x0, x1, y0, y1):
        self.x0, self.x1, self.y0, self.y1 = x0, x1, y0, y1
        return self

    def px(self, x):
        return self.left + (x - self.x0) / (self.x1 - self.x0) * (self.right - self.left)

    def py(self, y):
        return self.bottom - (y - self.y0) / (self.y1 - self.y0) * (self.bottom - self.top)

    def clip(self, canvas, pad=3):
        canvas.save()
        canvas.clipRect(skia.Rect.MakeLTRB(self.left, self.top - pad, self.right, self.bottom + pad))

    def axes(self, canvas, alpha, y_unit, x_unit="time (s)", x_target=7, y_target=5):
        if alpha <= 0:
            return
        for value in ticks(self.y0, self.y1, y_target):
            y = self.py(value)
            canvas.drawLine(self.left, y, self.right, y, stroke(GRID, 1.5, alpha * (1.0 if value == 0 else 0.55), cap="butt"))
            gfx.text(canvas, number(value), self.left - 16, y + 8, 22, MUTED, align="right", alpha=alpha)
        canvas.drawLine(self.left, self.bottom, self.right, self.bottom, stroke((70, 76, 90), 2, alpha, cap="butt"))
        for value in ticks(self.x0, self.x1, x_target):
            x = self.px(value)
            canvas.drawLine(x, self.bottom, x, self.bottom + 8, stroke((70, 76, 90), 2, alpha, cap="butt"))
            gfx.text(canvas, number(value), x, self.bottom + 36, 22, MUTED, align="center", alpha=alpha)
        gfx.text(canvas, x_unit, self.right, self.bottom + 72, 22, MUTED, align="right", alpha=alpha)
        gfx.text(canvas, y_unit, self.left, self.top - 20, 22, MUTED, alpha=alpha)

    def trace(self, canvas, xs, ys, rgb, width=3.0, alpha=1.0, upto=None, shift=0.0, dash=None, dot=True, glow=True, cap=None):
        """Draw the samples in view, up to the x value `upto`. `shift` moves the trace along x.

        Samples at or above `cap` are left out and break the line: they stand for "nothing there".
        """
        if alpha <= 0:
            return None
        first = max(0, bisect_left(xs, self.x0 - shift) - 1)
        last = min(len(xs), bisect_right(xs, self.x1 - shift) + 1)
        if upto is not None:
            last = min(last, bisect_right(xs, upto - shift))
        if last - first < 2:
            return None
        points = [(self.px(xs[i] + shift), self.py(ys[i])) for i in range(first, last)]
        path = skia.Path()
        piece = []
        for index in range(first, last + 1):
            kept = index < last and (cap is None or ys[index] < cap)
            if kept:
                piece.append(points[index - first])
            elif piece:
                if len(piece) > 1:
                    path.addPoly(piece, False)
                piece = []
        self.clip(canvas)
        if glow:
            canvas.drawPath(path, stroke(rgb, width * 3, 0.16 * alpha, blur=5))
        canvas.drawPath(path, stroke(rgb, width, alpha, dash=dash, cap="butt" if dash else "round"))
        canvas.restore()
        end = points[-1]
        if dot and upto is not None and self.left <= end[0] <= self.right:
            y = gfx.clamp(end[1], self.top, self.bottom)
            canvas.drawCircle(end[0], y, 7, fill(rgb, alpha))
            canvas.drawCircle(end[0], y, 14, fill(rgb, 0.25 * alpha, blur=4))
        return end

    def limit(self, canvas, y, text, rgb=FG, alpha=1.0, above=True, align="right"):
        """A dashed threshold with its value written at one end."""
        if alpha <= 0 or not self.y0 <= y <= self.y1:
            return
        row = self.py(y)
        canvas.drawLine(self.left, row, self.right, row, stroke(rgb, 2.2, alpha, dash=(9, 7), cap="butt"))
        x = self.right - 14 if align == "right" else self.left + 14
        width = gfx.text_width(text, 23, "demi")
        base = row + (-14 if above else 34)
        plate = x - width - 8 if align == "right" else x - 8
        gfx.rounded_rect(canvas, plate, base - 25, width + 16, 34, 8, fill(gfx.BG, 0.8 * alpha))
        gfx.text(canvas, text, x, base, 23, rgb, "demi", align, alpha)

    def zone(self, canvas, y_from, y_to, alpha=1.0, rgb=RED):
        """Shade the values a requirement forbids."""
        if alpha <= 0:
            return
        top = self.py(gfx.clamp(max(y_from, y_to), self.y0, self.y1))
        bottom = self.py(gfx.clamp(min(y_from, y_to), self.y0, self.y1))
        if bottom - top < 1:
            return
        rect = skia.Rect.MakeLTRB(self.left, top, self.right, bottom)
        canvas.drawRect(rect, fill(rgb, 0.10 * alpha))
        canvas.save()
        canvas.clipRect(rect)
        step = 22
        start = int(self.left - (bottom - top)) // step * step
        for x in range(start, int(self.right) + step, step):
            canvas.drawLine(x, bottom, x + (bottom - top), top, stroke(rgb, 1.5, 0.22 * alpha, cap="butt"))
        canvas.restore()

    def band(self, canvas, x_from, x_to, rgb, alpha=1.0, strength=0.14):
        """Shade a stretch of time."""
        left = gfx.clamp(self.px(x_from), self.left, self.right)
        right = gfx.clamp(self.px(x_to), self.left, self.right)
        if alpha > 0 and right - left > 0.5:
            canvas.drawRect(skia.Rect.MakeLTRB(left, self.top, right, self.bottom), fill(rgb, strength * alpha))

    def marker(self, canvas, x, y, rgb, alpha=1.0, radius=8.0):
        if alpha <= 0 or not (self.x0 <= x <= self.x1):
            return
        point = (self.px(x), gfx.clamp(self.py(y), self.top, self.bottom))
        canvas.drawCircle(*point, radius * 2.2, fill(rgb, 0.25 * alpha, blur=5))
        canvas.drawCircle(*point, radius, fill(rgb, alpha))
        canvas.drawCircle(*point, radius, stroke(gfx.BG, 2.5, alpha))
