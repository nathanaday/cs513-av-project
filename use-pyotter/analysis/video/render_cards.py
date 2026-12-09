"""Render the card walls for part 6: one card of the study library, then a pull back to every card of its kind.

    uv run --no-project --python 3.12 --with skia-python --with pillow python render_cards.py
    uv run --no-project --python 3.12 --with skia-python --with pillow python render_cards.py --clip runs --still 0 3 9

Writes feedback/part6-cards-{forecasts,rolls,runs}.mp4. The cards are the PNG files beside the library's files:
forecasts/ and spawns/ under CARDS, and telemetry/ under TELEMETRY (which also needs routes/ under CARDS).
"""
import argparse
import glob
import gzip
import json
import math
from pathlib import Path

import skia

import reel
from intro import gfx
from intro.gfx import BG, BLUE, FG, GRID, MUTED, ORANGE

ROOT = Path(__file__).resolve().parent
CARDS = ROOT.parent.parent / "runs" / "v1"
TELEMETRY = ROOT / "assets" / "library" / "v1"
THUMBS = ROOT / "assets" / "thumbs"
OUT = ROOT / "feedback"

SEEDS = range(1, 13)
MODES = ("naive", "risk-aware")
HERO = "town10-morning-sun"
HERO_SEED = 10
CARD = (252, 252, 251)
LEFT, RIGHT = 96.0, 1824.0
LABELS = 336.0
# The close-up fills this much of the frame before the pull back.
CLOSE = (70.0, 50.0, 1850.0, 1000.0)
HOLD_S, ZOOM_S = 1.5, 3.2
DURATION_S = {"forecasts": 10.0, "rolls": 10.0, "runs": 12.0}
SAMPLING = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)


def scenario_names(cards):
    return sorted(Path(path).name.split(".")[0] for path in glob.glob(str(cards / "forecasts" / "*.png")))


def town(name):
    return name.split("-")[0].capitalize()


def story(name):
    return " ".join(name.split("-")[1:]).capitalize().replace(" low vis", ", low visibility")


def one(pattern):
    matches = sorted(glob.glob(str(pattern)))
    if not matches:
        raise FileNotFoundError(pattern)
    return matches[-1]


def same_route(cards, name):
    """Whether the two drivers of a scenario were given the same road."""
    roads = []
    for mode in MODES:
        with gzip.open(one(cards / "routes" / f"{name}-{mode}.*.json.gz"), "rt") as file:
            roads.append([step["segment_id"] for step in json.load(file)["steps"]])
    return roads[0] == roads[1]


def thumbnail(path, width):
    """A copy of a card `width` pixels wide, made once and kept under assets/thumbs."""
    path = Path(path)
    made = THUMBS / str(width) / f"{path.parent.name}-{path.name}"
    if not made.exists():
        from PIL import Image
        made.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as image:
            height = max(1, round(image.height * width / image.width))
            image.convert("RGB").resize((width, height), Image.LANCZOS).save(made)
    return made


def load(path):
    image = skia.Image.open(str(path))
    return image.withDefaultMipmaps() if hasattr(image, "withDefaultMipmaps") else image


class Tile:
    """One card at its place on the wall, with copies of its picture at a few sizes."""

    def __init__(self, path, x, y, width, height, sizes, accent=None, group=None):
        self.path, self.rect, self.accent, self.group = path, (x, y, width, height), accent, group
        self.sizes = sizes
        self.levels = []

    def prepare(self):
        for size in self.sizes:
            if size is None:
                self.levels.append(load(self.path))
            else:
                self.levels.append(load(thumbnail(self.path, size)))

    def picture(self, shown_width):
        for image in self.levels:
            if image.width() >= shown_width:
                return image
        return self.levels[-1]


class Wall:
    """A wall of cards and a camera that starts close on one of them and pulls back to all."""

    def __init__(self, tiles, hero, section, title, under, close_up, credit, row_labels=(), column_labels=(), legend=(),
                 noun="cards", later=None):
        self.tiles, self.hero = tiles, hero
        self.section, self.title, self.under, self.close_up, self.credit = section, title, under, close_up, credit
        self.row_labels, self.column_labels, self.legend, self.noun, self.later = row_labels, column_labels, legend, noun, later
        for tile in tiles:
            tile.prepare()
        x, y, width, height = hero.rect
        left, top, right, bottom = CLOSE
        scale = min((right - left) / width, (bottom - top) / height)
        view_width = gfx.W / scale
        center_x, center_y = (left + right) / 2, (top + bottom) / 2
        self.close = (x + width / 2 - center_x / scale, y + height / 2 - center_y / scale, view_width)

    def view(self, t):
        """The corner and width of the part of the wall in frame at `t`."""
        x0, y0, w0 = self.close
        drift = 1 - 0.035 * (1 - gfx.ramp(t, 0.0, HOLD_S))
        pulled = gfx.ease(gfx.ramp(t, HOLD_S, HOLD_S + ZOOM_S))
        width = math.exp(gfx.lerp(math.log(w0 * drift), math.log(gfx.W), pulled))
        share = (width - w0) / (gfx.W - w0)
        center_x = gfx.lerp(x0 + w0 / 2, gfx.W / 2, share)
        center_y = gfx.lerp(y0 + w0 * gfx.H / gfx.W / 2, gfx.H / 2, share)
        return center_x - width / 2, center_y - width * gfx.H / gfx.W / 2, width

    def draw(self, canvas, t):
        canvas.clear(gfx.color(BG))
        view_x, view_y, view_width = self.view(t)
        scale = gfx.W / view_width
        settled = gfx.ramp(t, HOLD_S + ZOOM_S - 0.9, HOLD_S + ZOOM_S - 0.1)
        dimmed = gfx.glide(t, self.later["at"], self.later["at"] + 0.8) if self.later else 0.0
        in_frame = 0
        for tile in self.tiles:
            x, y, width, height = tile.rect
            left, top = (x - view_x) * scale, (y - view_y) * scale
            shown_width, shown_height = width * scale, height * scale
            if left > gfx.W or top > gfx.H or left + shown_width < 0 or top + shown_height < 0:
                continue
            if 0 <= left + shown_width / 2 <= gfx.W and 0 <= top + shown_height / 2 <= gfx.H:
                in_frame += 1
            alpha = 1 - 0.78 * dimmed if self.later and tile.group in self.later["dim"] else 1.0
            radius = min(14.0, 0.04 * shown_width)
            gfx.rounded_rect(canvas, left, top, shown_width, shown_height, radius, gfx.fill(CARD, alpha))
            image = tile.picture(shown_width)
            fit = min(shown_width / image.width(), shown_height / image.height())
            drawn_width, drawn_height = image.width() * fit, image.height() * fit
            inset = 0.985 if tile.accent is None else 0.94
            target = skia.Rect.MakeXYWH(left + (shown_width - drawn_width * inset) / 2, top + (shown_height - drawn_height * inset) / 2,
                                        drawn_width * inset, drawn_height * inset)
            canvas.drawImageRect(image, target, SAMPLING, skia.Paint(AntiAlias=True, Alphaf=alpha))
            if tile.accent is not None:
                bar = min(12.0, max(2.5, 0.05 * shown_height))
                canvas.save()
                canvas.clipRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(left, top, shown_width, shown_height), radius, radius), True)
                canvas.drawRect(skia.Rect.MakeXYWH(left, top, shown_width, bar), gfx.fill(tile.accent, alpha))
                canvas.restore()
        counting = gfx.ramp(t, HOLD_S + 0.1, HOLD_S + 0.7)
        if counting > 0:
            canvas.drawCircle(1700, 96, 340, gfx.radial((1700, 96), 340, [(BG, 0.94 * counting), (BG, 0.8 * counting), (BG, 0.0)]))
        clear = gfx.ramp(t, HOLD_S + ZOOM_S - 2.0, HOLD_S + ZOOM_S - 1.3)
        if clear > 0:
            top = gfx.linear((0, 0), (0, 232), [(BG, 0.97 * clear), (BG, 0.92 * clear), (BG, 0.0)], [0.0, 0.82, 1.0])
            canvas.drawRect(skia.Rect.MakeWH(gfx.W, 232), top)
        self.labels(canvas, t, settled, dimmed)
        self.heading(canvas, t, in_frame, dimmed)

    def labels(self, canvas, t, settled, dimmed):
        for words, x, y, size, align, group in self.row_labels + self.column_labels:
            alpha = settled * (1 - 0.6 * dimmed if self.later and group in self.later["dim"] else 1.0)
            gfx.text(canvas, words, x, y, size, MUTED if size < 20 else FG, "medium", align, alpha)

    def heading(self, canvas, t, in_frame, dimmed):
        closing = 1 - gfx.ramp(t, HOLD_S - 0.1, HOLD_S + 0.5)
        gfx.chip(canvas, self.close_up, LEFT, gfx.H - 44, 26, FG, (24, 27, 34), alpha=gfx.ramp(t, 0.3, 0.8) * closing, weight="demi",
                 edge=GRID)
        arrived = gfx.ease_out(gfx.ramp(t, HOLD_S + ZOOM_S - 1.3, HOLD_S + ZOOM_S - 0.5))
        slide = 14 * (1 - arrived)
        title, under = self.title, self.under
        if self.later:
            swap = gfx.ramp(t, self.later["at"], self.later["at"] + 0.3)
            back = gfx.ramp(t, self.later["at"] + 0.3, self.later["at"] + 0.8)
            if swap >= 1:
                title, under = self.later["title"], self.later["under"]
            arrived *= (1 - swap) if swap < 1 else back
        gfx.label(canvas, self.section, LEFT, 72, 18, MUTED, gfx.ramp(t, HOLD_S + ZOOM_S - 1.3, HOLD_S + ZOOM_S - 0.8))
        gfx.text(canvas, title, LEFT + slide, 134, 54, FG, "demi", alpha=arrived)
        gfx.text(canvas, under, LEFT + slide, 180, 28, MUTED, alpha=arrived)
        counted = gfx.ramp(t, HOLD_S + 0.2, HOLD_S + 0.8)
        count = self.later["count"] if self.later and dimmed > 0.5 else in_frame
        noun = self.later["noun"] if self.later and dimmed > 0.5 else self.noun
        flip = abs(2 * dimmed - 1) if self.later and 0 < dimmed < 1 else 1.0
        width = gfx.text(canvas, noun, RIGHT, 134, 30, MUTED, "medium", "right", counted * flip)
        gfx.text(canvas, str(count), RIGHT - width - 16, 134, 76, FG, "demi", "right", counted * flip)
        x = RIGHT
        for rgb, name in reversed(self.legend):
            x -= gfx.text(canvas, name, x, 180, 24, MUTED, align="right", alpha=arrived if not self.later else counted * gfx.ramp(
                t, HOLD_S + ZOOM_S - 1.0, HOLD_S + ZOOM_S - 0.4))
            canvas.drawRect(skia.Rect.MakeXYWH(x - 28, 162, 18, 18), gfx.fill(rgb, counted * gfx.ramp(t, HOLD_S + ZOOM_S - 1.0, HOLD_S + ZOOM_S - 0.4)))
            x -= 56
        gfx.text(canvas, self.credit, LEFT, gfx.H - 22, 18, MUTED, alpha=0.85 * gfx.ramp(t, HOLD_S + ZOOM_S - 0.6, HOLD_S + ZOOM_S))


def forecasts(cards, telemetry):
    names = scenario_names(cards)
    towns = sorted({town(name) for name in names})
    label_width, gap, columns = 150.0, 22.0, 5
    width = (RIGHT - LEFT - label_width - (columns - 1) * gap) / columns
    height = width * 988 / 2535
    pitch = height + 76
    top = 258.0 + (760 - (len(towns) * pitch - 42)) / 2
    tiles, rows, under = [], [], []
    for row, place in enumerate(towns):
        y = top + row * pitch
        rows.append((place, LEFT, y + height / 2 + 9, 28, "left", None))
        for column, name in enumerate(n for n in names if town(n) == place):
            x = LEFT + label_width + column * (width + gap)
            tiles.append(Tile(one(cards / "forecasts" / f"{name}.*.png"), x, y, width, height, (1280, None) if name == HERO else (1280,)))
            under.append((story(name), x + 2, y + height + 30, 21, "left", None))
    hero = next(tile for tile in tiles if Path(tile.path).name.startswith(HERO + "."))
    return Wall(tiles, hero, "Results", f"{len(names)} scenarios across {len(towns)} towns", "Each card is the hazard forecast of one scenario",
                f"The hazard forecast of one scenario: {town(HERO)}, {story(HERO).lower()}", "Study data: every forecast card (otter-usc/otter-library)",
                rows, under, noun="forecasts")


def name_column(names, top, pitch, height):
    return [(f"{town(name)} · {story(name)}", LEFT, top + row * pitch + height / 2 + 6, 18, "left", name) for row, name in enumerate(names)]


def rolls(cards, telemetry):
    names = scenario_names(cards)
    label_width, gap = LABELS, 7.0
    width = (RIGHT - LEFT - label_width - (len(SEEDS) - 1) * gap) / len(SEEDS)
    height = width * 1248 / 2535
    pitch = height + gap
    top = 244.0 + (780 - len(names) * pitch) / 2
    tiles = []
    for row, name in enumerate(names):
        for column, seed in enumerate(SEEDS):
            near = abs(row - names.index(HERO)) <= 1 and abs(seed - HERO_SEED) <= 1
            sizes = (360, 1440, None) if (name, seed) == (HERO, HERO_SEED) else (360, 1440) if near else (360,)
            tiles.append(Tile(one(cards / "spawns" / f"{name}-seed{seed}.*.png"), LEFT + label_width + column * (width + gap),
                              top + row * pitch, width, height, sizes))
    hero = tiles[names.index(HERO) * len(SEEDS) + HERO_SEED - 1]
    seeds = [(f"seed {seed}", LEFT + label_width + column * (width + gap) + width / 2, top - 14, 17, "center", None)
             for column, seed in enumerate(SEEDS)]
    return Wall(tiles, hero, "Results", f"{len(SEEDS)} seeded rolls of each scenario", "Each roll fixes who appears, where, and when",
                f"One roll of that forecast: seed {HERO_SEED}", "Study data: every roll card (otter-usc/otter-library)",
                name_column(names, top, pitch, height), seeds, noun="rolls")


def runs(cards, telemetry):
    names = scenario_names(cards)
    label_width, inner, outer = LABELS, 3.0, 9.0
    height = 54.0
    width = height * 1430 / 1507
    pitch = height + 6
    top = 244.0
    span = len(SEEDS) * (2 * width + inner) + (len(SEEDS) - 1) * outer
    start = LEFT + label_width + (RIGHT - LEFT - label_width - span) / 2
    shared = {name for name in names if same_route(cards, name)}
    tiles, hero = [], None
    for row, name in enumerate(names):
        for column, seed in enumerate(SEEDS):
            for side, mode in enumerate(MODES):
                x = start + column * (2 * width + inner + outer) + side * (width + inner)
                first = (name, seed, mode) == (HERO, HERO_SEED, "naive")
                near = abs(row - names.index(HERO)) <= 1 and abs(seed - HERO_SEED) <= 1
                sizes = (200, 800, None) if first else (200, 800) if near else (200,)
                path = one(telemetry / "telemetry" / f"{name}-seed{seed}-{mode}.*" / "*-telemetry.png")
                tile = Tile(path, x, top + row * pitch, width, height, sizes, ORANGE if mode == "naive" else BLUE, name)
                tiles.append(tile)
                hero = tile if first else hero
    seeds = [(f"seed {seed}", start + column * (2 * width + inner + outer) + width + inner / 2, top - 14, 17, "center", None)
             for column, seed in enumerate(SEEDS)]
    paired = len(names) - len(shared)
    later = {"at": 7.4, "dim": shared, "count": paired * len(SEEDS), "noun": "pairs",
             "title": f"{paired * len(SEEDS)} pairs took different roads",
             "under": f"In {paired} of {len(names)} scenarios the risk-aware driver chose another road"}
    return Wall(tiles, hero, "Results", f"{len(tiles)} runs: both drivers on every roll", "Each card is the telemetry of one drive",
                f"The telemetry of one drive: seed {HERO_SEED}, naive driver", "Study data: every telemetry card (otter-usc/otter-library)",
                name_column(names, top, pitch, height), seeds, [(ORANGE, "naive"), (BLUE, "risk-aware")], noun="runs", later=later)


CLIPS = {"forecasts": forecasts, "rolls": rolls, "runs": runs}


def frames(clip, cards, telemetry):
    return CLIPS[clip](Path(cards), Path(telemetry)).draw


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--clip", choices=sorted(CLIPS), nargs="+", default=sorted(CLIPS))
    parser.add_argument("--cards", type=Path, default=CARDS, help="the library folder with forecasts/, spawns/ and routes/")
    parser.add_argument("--telemetry", type=Path, default=TELEMETRY, help="the library folder with telemetry/")
    parser.add_argument("--still", type=float, nargs="+", metavar="SECONDS", help="write these frames as PNG files instead")
    parser.add_argument("--workers", type=int, default=None)
    options = parser.parse_args()
    for clip in options.clip:
        arguments = (clip, str(options.cards), str(options.telemetry))
        if options.still:
            reel.stills("render_cards", "frames", arguments, options.still, ROOT / "stills", f"cards-{clip}")
        else:
            reel.build("render_cards", "frames", arguments, 0.0, DURATION_S[clip], OUT / f"part6-cards-{clip}.mp4", options.workers)
