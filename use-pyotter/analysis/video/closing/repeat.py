"""Making runs repeatable: what is fixed before a drive, and one scenario of the study driven twice."""
import skia

from intro import gfx
from intro.gfx import FG, GREEN, GRID, MUTED, ORANGE, fill, stroke

LOCKS = (("One seed for the whole world", "Pedestrians, traffic cars, and signal timing all draw from it"),
         ("Traffic follows turns drawn in advance", "No traffic car picks its route during the run"),
         ("Pedestrians cross on scripted paths", "Each walk is drawn by the seed, not decided during the run"),
         ("A fixed time step", "The simulator advances 20 steps per second"))
CHART = (1010.0, 416.0, 1800.0, 700.0)
TOP_KMH = 60.0


class Repeat:
    def __init__(self, data):
        repeat = data["repeat"]
        self.runs = repeat["runs"]
        self.last_s = max(run["time_s"][-1] for run in self.runs)
        drawn = repeat["pairs"][0]
        self.apart_s = abs(drawn["arrived_s"][0] - drawn["arrived_s"][1])
        self.apart_m = drawn["most_apart_m"]
        self.pairs = len(repeat["pairs"])
        self.widest_s = max(abs(pair["arrived_s"][0] - pair["arrived_s"][1]) for pair in repeat["pairs"])
        self.span_s = 50.0 * -(-self.last_s // 50)
        self.paths = [gfx.polyline([self.place(t, v) for t, v in zip(run["time_s"], run["speed_kmh"])]) for run in self.runs]

    def place(self, time_s, kmh):
        left, top, right, bottom = CHART
        return left + (right - left) * time_s / self.span_s, bottom - (bottom - top) * kmh / TOP_KMH

    def locks(self, canvas, t, at):
        gfx.label(canvas, "Fixed before every drive", 96, 300, 19, MUTED, gfx.ramp(t, at(0.34), at(0.38)))
        for row, (name, what) in enumerate(LOCKS):
            start = at(0.38 + row * 0.11)
            shown = gfx.ease_out(gfx.ramp(t, start, start + 0.5))
            if shown <= 0:
                continue
            y = 378 + row * 128 + 12 * (1 - shown)
            canvas.drawCircle(128, y + 6, 30, fill((30, 34, 43), shown))
            canvas.drawCircle(128, y + 6, 30, stroke(GRID, 2, shown))
            gfx.check(canvas, 128, y + 6, 30, GREEN, shown, gfx.ramp(t, start + 0.2, start + 0.6))
            gfx.text(canvas, name, 186, y, 36, FG, "demi", alpha=shown)
            gfx.text(canvas, what, 186, y + 40, 24, MUTED, alpha=shown)

    def chart(self, canvas, t, at):
        left, top, right, bottom = CHART
        shown = gfx.ramp(t, at(0.02), at(0.02) + 0.5)
        gfx.text(canvas, "One scenario, driven twice", left - 70, 300, 38, FG, "demi", alpha=shown)
        gfx.text(canvas, "Hours apart, on two machines of the cluster", left - 70, 340, 25, MUTED, alpha=shown)
        for kmh in (0, 20, 40, 60):
            y = self.place(0, kmh)[1]
            canvas.drawLine(left, y, right, y, stroke(GRID, 1.5, shown))
            gfx.text(canvas, str(kmh), left - 16, y + 8, 22, MUTED, align="right", alpha=shown)
        gfx.text(canvas, "km/h", left - 16, top - 22, 20, MUTED, align="right", alpha=shown)
        for seconds in range(0, int(self.span_s) + 1, 50):
            x = self.place(seconds, 0)[0]
            canvas.drawLine(x, bottom, x, bottom + 8, stroke(GRID, 1.5, shown))
            gfx.text(canvas, f"{seconds} s", x, bottom + 36, 22, MUTED, align="center", alpha=shown)
        drawn = gfx.ease(gfx.ramp(t, at(0.06), at(0.34)))
        canvas.save()
        canvas.clipRect(skia.Rect.MakeLTRB(left - 4, top - 30, left + (right - left) * drawn, bottom + 4))
        canvas.drawPath(self.paths[0], stroke(ORANGE, 9.0, 0.5))
        canvas.drawPath(self.paths[1], stroke(FG, 2.4))
        canvas.restore()
        for rgb, width, name, x in ((ORANGE, 9, "first run", left), (FG, 2.4, "second run", left + 190)):
            canvas.drawLine(x, 762, x + 40, 772, stroke(rgb, width, shown * (0.5 if width > 5 else 1.0), cap="butt"))
            gfx.text(canvas, name, x + 54, 780, 24, MUTED, alpha=shown)
        told = gfx.ease_out(gfx.ramp(t, at(0.36), at(0.36) + 0.5))
        plate = (30, 34, 42)
        width = gfx.chip(canvas, f"Arrived {self.apart_s:.2f} s apart", left, 848, 27, FG, plate, alpha=told, weight="demi", edge=GREEN)
        gfx.chip(canvas, f"Never more than {self.apart_m:.1f} m apart", left + width + 18, 848, 27, FG, plate, alpha=told, weight="demi",
                 edge=GREEN)
        words = ("no", "one", "two", "three", "four", "five", "six")[self.pairs].capitalize()
        gfx.text(canvas, f"{words} scenarios were driven twice. Every pair arrived within {self.widest_s:.1f} s.", left, 924, 25, MUTED,
                 alpha=gfx.ramp(t, at(0.8), at(0.8) + 0.5))

    def draw(self, canvas, t, begin, end):
        def at(share):
            return begin + share * (end - begin)

        self.chart(canvas, t, at)
        self.locks(canvas, t, at)
