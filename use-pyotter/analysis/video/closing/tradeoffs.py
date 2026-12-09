"""The four simplifications of the study, shown together and then as a marker of which one is on screen."""
import math

import skia

from intro import gfx
from intro.gfx import BLUE, FG, GRID, MUTED, ORANGE, TEAL, fill, stroke

SIGHT = (158, 197, 244)
SUNLIT = (255, 218, 140)
PLATE = (24, 27, 34)
TOPICS = (("Perception", "A sight zone, not a camera"), ("Visibility", "Estimates, not sensor data"),
          ("Penalty weights", "Set by hand"), ("Hazard forecasts", "Designed, not measured"))
CARD_WIDTH, CARD_HEIGHT, CARD_GAP, CARD_TOP = 396.0, 460.0, 48.0, 360.0


def sight_icon(canvas, alpha, t):
    reach = 62 + 4 * math.sin(t * 2.0)
    canvas.drawCircle(0, 0, reach, fill(SIGHT, 0.14 * alpha))
    canvas.drawCircle(0, 0, reach, stroke(SIGHT, 2.5, alpha))
    gfx.rounded_rect(canvas, -15, -7, 30, 14, 4, fill(ORANGE, alpha))
    for x, y in ((38, -24), (-30, 36)):
        canvas.drawCircle(x, y, 6, fill(TEAL, alpha))
    canvas.drawCircle(84, 40, 6, fill(MUTED, 0.6 * alpha))


def weather_icon(canvas, alpha, t):
    canvas.drawCircle(-18, -14, 24, fill(SUNLIT, alpha))
    for ray in range(8):
        angle = ray * math.pi / 4 + t * 0.2
        canvas.drawLine(-18 + 32 * math.cos(angle), -14 + 32 * math.sin(angle), -18 + 42 * math.cos(angle), -14 + 42 * math.sin(angle),
                        stroke(SUNLIT, 3.5, alpha))
    for row in range(3):
        y = 22 + row * 16
        canvas.drawLine(-58 + row * 10, y, 62 - row * 14, y, stroke(MUTED, 6, 0.85 * alpha))


def dial_icon(canvas, alpha, t):
    box = skia.Rect.MakeLTRB(-58, -58, 58, 58)
    canvas.drawArc(box, 135, 270, False, stroke(GRID, 9, alpha))
    canvas.drawArc(box, 135, 170, False, stroke(BLUE, 9, alpha))
    angle = math.radians(135 + 170 + 6 * math.sin(t * 1.7))
    canvas.drawLine(0, 0, 42 * math.cos(angle), 42 * math.sin(angle), stroke(FG, 5, alpha))
    canvas.drawCircle(0, 0, 8, fill(FG, alpha))


def forecast_icon(canvas, alpha, t):
    for row, (width, rgb) in enumerate(((120, TEAL), (84, SUNLIT), (104, TEAL), (60, (236, 94, 94)))):
        y = -36 + row * 24
        canvas.drawLine(-60, y, 60, y, stroke(GRID, 9, alpha))
        canvas.drawLine(-60, y, -60 + width, y, stroke(rgb, 9, alpha))


ICONS = (sight_icon, weather_icon, dial_icon, forecast_icon)


def marker(canvas, active, alpha):
    """Which of the four simplifications the scene is about, at the top right of the frame."""
    if alpha <= 0:
        return
    x = 1824.0
    for index in reversed(range(len(TOPICS))):
        name = TOPICS[index][0]
        on = index == active
        width = gfx.text_width(name, 21, "demi" if on else "regular")
        gfx.text(canvas, name, x - width, 78, 21, FG if on else MUTED, "demi" if on else "regular", alpha=alpha * (1.0 if on else 0.7))
        if on:
            canvas.drawLine(x - width, 92, x, 92, stroke(ORANGE, 3, alpha, cap="butt"))
        x -= width + 34


class Tradeoffs:
    def draw(self, canvas, t, begin, end):
        for index, ((name, what), icon) in enumerate(zip(TOPICS, ICONS)):
            start = begin + 0.25 + index * 0.45
            shown = gfx.ease_out(gfx.ramp(t, start, start + 0.55))
            if shown <= 0:
                continue
            x = 96 + index * (CARD_WIDTH + CARD_GAP)
            y = CARD_TOP + 22 * (1 - shown)
            gfx.rounded_rect(canvas, x, y, CARD_WIDTH, CARD_HEIGHT, 22, fill(PLATE, shown))
            gfx.rounded_rect(canvas, x, y, CARD_WIDTH, CARD_HEIGHT, 22, stroke(GRID, 1.5, shown))
            gfx.text(canvas, str(index + 1), x + 34, y + 62, 34, MUTED, "demi", alpha=shown)
            canvas.save()
            canvas.translate(x + CARD_WIDTH / 2, y + 186)
            canvas.scale(1.25, 1.25)
            icon(canvas, shown, t)
            canvas.restore()
            gfx.text(canvas, name, x + CARD_WIDTH / 2, y + 352, 38, FG, "demi", "center", shown)
            gfx.text(canvas, what, x + CARD_WIDTH / 2, y + 398, 25, MUTED, align="center", alpha=shown)
