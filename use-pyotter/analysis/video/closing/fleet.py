"""The forecasts: rates the study wrote, and how a fleet could measure the same rates by logging events."""
from intro import gfx
from intro.gfx import FG, GRID, MUTED, TEAL, fill, stroke
from intro.town import SIDE_X, Town

from .tradeoffs import marker

STEPS = ((0.03, "We wrote the rates", "A chance for each hazard on each lane, chosen by us"),
         (0.40, "A fleet could measure them", "By logging the same events over months of driving"),
         (0.74, "A real hazard model is its own project", "Accurate rates for a real city need data we do not have"))
LOGGED_FROM, LOGGED_TO = 0.40, 0.74


class Fleet:
    def __init__(self, intro_data):
        self.town = Town(intro_data)
        events = []
        for roll in intro_data["forecast"]["rolls"]:
            events += [(event["t"], self.town.place(*event["xy"])) for event in roll["events"]]
        # Spread the events of the rolls evenly over the time they are shown, in the order they happened.
        events.sort(key=lambda event: event[0])
        self.events = [point for _, point in events]

    def logged(self, canvas, t, start, finish, alpha):
        """Events of the forecast's rolls, appearing where they happened, as a fleet would log them."""
        count = int(len(self.events) * gfx.ramp(t, start, finish))
        for index in range(count):
            x, y = self.events[index]
            age = (count - index) / 40.0
            if age < 1:
                canvas.drawCircle(x, y, 16 * (1 - age) + 4, fill(TEAL, 0.35 * (1 - age) * alpha))
            canvas.drawCircle(x, y, 3.2, fill((190, 250, 250), 0.85 * alpha))
        return count

    def draw(self, canvas, t, begin, end):
        def at(share):
            return begin + share * (end - begin)

        marker(canvas, 3, 1.0)
        town = self.town
        town.draw_roads(canvas, gfx.glide(t, begin, begin + 1.2))
        logging = gfx.ramp(t, at(LOGGED_FROM) - 0.4, at(LOGGED_FROM) + 0.4)
        town.draw_walkers(canvas, gfx.glide(t, at(0.03), at(0.03) + 1.0) * (1 - 0.7 * logging), t)
        count = self.logged(canvas, t, at(LOGGED_FROM), at(LOGGED_TO), logging)
        gfx.label(canvas, town.town, 112, 244 + town.size[1] + 44, 18, MUTED, gfx.ramp(t, begin + 0.6, begin + 1.1))
        caption = "Pedestrian rate per lane, as the study wrote it" if logging < 0.5 else f"{count} pedestrian events logged"
        gfx.text(canvas, caption, 112 + town.size[0], 244 + town.size[1] + 44, 22, MUTED, align="right",
                 alpha=abs(2 * logging - 1) * gfx.ramp(t, at(0.03), at(0.03) + 0.6))
        for row, (share, name, what) in enumerate(STEPS):
            shown = gfx.ease_out(gfx.ramp(t, at(share), at(share) + 0.5))
            if shown <= 0:
                continue
            y = 360 + row * 190 + 14 * (1 - shown)
            canvas.drawCircle(SIDE_X + 34, y - 8, 34, fill((30, 34, 43), shown))
            canvas.drawCircle(SIDE_X + 34, y - 8, 34, stroke(GRID, 2, shown))
            gfx.text(canvas, str(row + 1), SIDE_X + 34, y + 4, 34, FG, "demi", "center", shown)
            gfx.text(canvas, name, SIDE_X + 96, y, 38, FG, "demi", alpha=shown)
            for line_number, line in enumerate(gfx.wrap(what, 26, 690)):
                gfx.text(canvas, line, SIDE_X + 96, y + 42 + line_number * 34, 26, MUTED, alpha=shown)
