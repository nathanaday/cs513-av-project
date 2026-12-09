"""The illustrative city map: the search for the quickest route, and the hazards along it."""
import heapq
import math
import random

import skia

from . import gfx
from .gfx import BG, BLUE, FG, MUTED, ORANGE, RED, TEAL, WARN, fill, stroke
from .street import record

LAND = (21, 24, 30)
LOT = (29, 33, 41)
ROADS = ((45, 51, 62), (62, 69, 84), (78, 86, 104))
PARK = (24, 40, 34)
COLUMNS, ROWS = 16, 10
STEP_X, STEP_Y = 162.0, 142.0
LEFT, TOP = -260.0, -60.0
ORIGIN, DESTINATION = (3, 6), (12, 2)
# Road classes: local streets, arterials, and one expressway across town.
SPEEDS_KMH = (30.0, 50.0, 70.0)
WIDTHS = (7.0, 13.0, 18.0)
EXPRESSWAY_ROW = 3
METERS_PER_UNIT = 3.0
# Shares of the quickest route's length at which the three hazards of the opening sit.
HAZARD_SHARES = (0.27, 0.52, 0.76)


class CityMap:
    def __init__(self):
        rng = random.Random(7)
        self.nodes = {}
        for i in range(COLUMNS):
            for j in range(ROWS):
                wobble = 0.0 if i % 3 == 0 or j % 3 == 0 else 16.0
                self.nodes[(i, j)] = (LEFT + i * STEP_X + rng.uniform(-wobble, wobble),
                                      TOP + j * STEP_Y + rng.uniform(-wobble, wobble))
        self.edges = {}
        for (i, j) in self.nodes:
            across = 2 if j == EXPRESSWAY_ROW else int(j % 3 == 0)
            for other, grade in (((i + 1, j), across), ((i, j + 1), int(i % 3 == 0))):
                if other not in self.nodes:
                    continue
                if not grade and rng.random() < 0.13:
                    continue
                self.edges[((i, j), other)] = grade
        self.parks = {(6, 4), (7, 4), (10, 7), (1, 1)}
        self.neighbors = {node: [] for node in self.nodes}
        for (a, b), grade in self.edges.items():
            minutes = self.minutes(a, b, grade)
            self.neighbors[a].append((b, minutes))
            self.neighbors[b].append((a, minutes))
        self.reach, parents = self.search({})
        self.route = self.walk(parents)
        self.route_points = [self.nodes[node] for node in self.route]
        self.route_lengths = gfx.lengths(self.route_points)
        self.route_minutes = self.reach[DESTINATION]
        self.hazards = [gfx.along(self.route_points, share * self.route_lengths[-1], self.route_lengths)[:2]
                        for share in HAZARD_SHARES]
        slow = {}
        for a, b in zip(self.route, self.route[1:]):
            middle = ((self.nodes[a][0] + self.nodes[b][0]) / 2, (self.nodes[a][1] + self.nodes[b][1]) / 2)
            if any(math.dist(middle, hazard) < 130 for hazard in self.hazards):
                slow[frozenset((a, b))] = 9.0
        other_reach, other_parents = self.search(slow)
        self.detour = self.walk(other_parents)
        self.detour_points = [self.nodes[node] for node in self.detour]
        self.detour_lengths = gfx.lengths(self.detour_points)
        self.detour_minutes = sum(self.minutes(a, b, self.grade(a, b)) for a, b in zip(self.detour, self.detour[1:]))
        self.picture = record(self.draw_base)

    def grade(self, a, b):
        return self.edges.get((a, b), self.edges.get((b, a)))

    def minutes(self, a, b, grade):
        meters = math.dist(self.nodes[a], self.nodes[b]) * METERS_PER_UNIT
        return meters / (SPEEDS_KMH[grade] / 3.6) / 60

    def search(self, slow):
        """Dijkstra from the origin. `slow` multiplies the time of some edges."""
        reach = {ORIGIN: 0.0}
        parents = {}
        queue = [(0.0, ORIGIN)]
        while queue:
            time, node = heapq.heappop(queue)
            if time > reach.get(node, math.inf):
                continue
            for other, minutes in self.neighbors[node]:
                arrival = time + minutes * slow.get(frozenset((node, other)), 1.0)
                if arrival < reach.get(other, math.inf):
                    reach[other] = arrival
                    parents[other] = node
                    heapq.heappush(queue, (arrival, other))
        return reach, parents

    def walk(self, parents):
        path = [DESTINATION]
        while path[-1] != ORIGIN:
            path.append(parents[path[-1]])
        return path[::-1]

    def draw_base(self, canvas):
        rng = random.Random(11)
        for i in range(COLUMNS - 1):
            for j in range(ROWS - 1):
                corners = [self.nodes[(i, j)], self.nodes[(i + 1, j)], self.nodes[(i + 1, j + 1)], self.nodes[(i, j + 1)]]
                if (i, j) in self.parks:
                    canvas.drawPath(gfx.polyline(inset(corners, 0.09), True), fill(PARK))
                    for _ in range(26):
                        u, v = rng.uniform(0.14, 0.86), rng.uniform(0.14, 0.86)
                        canvas.drawCircle(*bilinear(corners, u, v), rng.uniform(4, 7.5), fill((36, 62, 50), 0.9))
                    continue
                columns, rows = rng.choice(((2, 2), (3, 2), (2, 1), (3, 1), (4, 2)))
                for column in range(columns):
                    for row in range(rows):
                        if rng.random() < 0.08:
                            continue
                        u0, u1 = 0.09 + 0.82 * column / columns, 0.09 + 0.82 * (column + 1) / columns - 0.035
                        v0, v1 = 0.11 + 0.78 * row / rows, 0.11 + 0.78 * (row + 1) / rows - 0.045
                        lot = [bilinear(corners, u0, v0), bilinear(corners, u1, v0), bilinear(corners, u1, v1), bilinear(corners, u0, v1)]
                        canvas.drawPath(gfx.polyline(lot, True), fill(gfx.mix(LOT, (38, 43, 53), rng.random())))
        for level in (0, 1, 2):
            for (a, b), grade in self.edges.items():
                if grade == level:
                    canvas.drawLine(*self.nodes[a], *self.nodes[b], stroke(ROADS[level], WIDTHS[level]))
        for (a, b), grade in self.edges.items():
            if grade == 1:
                canvas.drawLine(*self.nodes[a], *self.nodes[b], stroke((84, 92, 108), 1.2, 0.8, dash=(10, 12), cap="butt"))
            if grade == 2:
                canvas.drawLine(*self.nodes[a], *self.nodes[b], stroke(LAND, 2.2, 0.9, cap="butt"))

    def draw_search(self, canvas, front, alpha):
        """The network explored so far: every stretch of road the search has reached by `front` minutes."""
        if alpha <= 0:
            return
        tips = []
        path = skia.Path()
        for (a, b) in self.edges:
            if self.reach[a] > self.reach[b]:
                a, b = b, a
            if front <= self.reach[a]:
                continue
            share = gfx.clamp((front - self.reach[a]) / max(1e-6, self.reach[b] - self.reach[a]))
            (ax, ay), (bx, by) = self.nodes[a], self.nodes[b]
            end = (gfx.lerp(ax, bx, share), gfx.lerp(ay, by, share))
            path.moveTo(ax, ay)
            path.lineTo(*end)
            if share < 1:
                tips.append(end)
        canvas.drawPath(path, stroke(ORANGE, 9, 0.16 * alpha, blur=5))
        canvas.drawPath(path, stroke(ORANGE, 2.6, 0.55 * alpha))
        for x, y in tips:
            canvas.drawCircle(x, y, 9, gfx.radial((x, y), 9, [((255, 214, 170), 0.9 * alpha), (ORANGE, 0.0)], blend=skia.BlendMode.kPlus))

    def draw_route(self, canvas, points, cumulative, share, rgb, alpha=1.0, width=8.0, dash=None):
        piece = gfx.part(points, 0.0, cumulative[-1] * share, cumulative)
        if len(piece) < 2 or alpha <= 0:
            return
        path = gfx.polyline(piece)
        canvas.drawPath(path, stroke(rgb, width * 2.6, 0.22 * alpha, blur=9))
        canvas.drawPath(path, stroke(BG, width + 5, 0.75 * alpha))
        canvas.drawPath(path, stroke(rgb, width, alpha, dash=dash))

    def pin(self, canvas, node, name, grow, flag=False, below=True):
        if grow <= 0:
            return
        x, y = self.nodes[node]
        size = gfx.pop(grow)
        canvas.drawCircle(x, y, 26 * size, fill(BG, 0.55, blur=6))
        canvas.drawCircle(x, y, 15 * size, fill(FG))
        canvas.drawCircle(x, y, 9.5 * size, fill(BG))
        if flag:
            canvas.drawCircle(x, y, 5 * size, fill(FG))
        gfx.chip(canvas, name, x, y + (46 if below else -46), 24, FG, (30, 34, 42), alpha=gfx.clamp(grow), align="center", weight="demi")

    def badge(self, canvas, x, y, kind, grow, rgb):
        """A hazard marker on a stem above a point of the route."""
        if grow <= 0:
            return
        size = gfx.pop(grow)
        top = y - 78 * size
        canvas.drawLine(x, y, x, top, stroke(rgb, 3, 0.9))
        canvas.drawCircle(x, y, 8 * size, fill(rgb))
        canvas.drawCircle(x, y, 22, stroke(rgb, 2.5, 0.5 * (1 - gfx.clamp(grow - 1)), blur=1))
        canvas.drawCircle(x, top, 40 * size, fill((0, 0, 0), 0.45, blur=8))
        canvas.drawCircle(x, top, 34 * size, fill((27, 30, 38)))
        canvas.drawCircle(x, top, 34 * size, stroke(rgb, 3.5))
        canvas.save()
        canvas.translate(x, top)
        canvas.scale(size, size)
        ICONS[kind](canvas, rgb)
        canvas.restore()

    def draw(self, canvas, t):
        """`t` is the time in seconds since the start of the video."""
        closing = t >= 40
        local = t - 50 if closing else t
        zoom = 1.0 + (0.035 * gfx.ramp(local, 0, 10) if closing else 0.05 * gfx.ramp(t, 0, 9))
        if not closing and t > 7.0:
            zoom += 1.1 * gfx.ease_in(gfx.ramp(t, 7.0, 8.4))
        focus = gfx.along(self.route_points, 0.16 * self.route_lengths[-1], self.route_lengths)[:2]
        pull = gfx.ease_in(gfx.ramp(t, 7.0, 8.4)) if not closing else 0.0
        center = (gfx.lerp(gfx.W / 2, focus[0], pull), gfx.lerp(gfx.H / 2 + 20, focus[1], pull))
        canvas.save()
        canvas.translate(gfx.W / 2, gfx.H / 2 + 20)
        canvas.scale(zoom, zoom)
        canvas.translate(-center[0], -center[1])
        canvas.drawPicture(self.picture)
        if closing:
            self.draw_closing(canvas, local)
        else:
            self.draw_opening(canvas, t)
        canvas.restore()

    def draw_opening(self, canvas, t):
        front = self.route_minutes * 1.04 * gfx.ramp(t, 2.0, 5.2) ** 0.9
        self.draw_search(canvas, front, 1 - gfx.glide(t, 5.3, 6.6))
        drawn = gfx.glide(t, 5.0, 6.7)
        self.draw_route(canvas, self.route_points, self.route_lengths, drawn, ORANGE)
        self.pin(canvas, ORIGIN, "Origin", gfx.ramp(t, 0.7, 1.2))
        self.pin(canvas, DESTINATION, "Destination", gfx.ramp(t, 1.1, 1.6), flag=True, below=False)
        if t > 6.2:
            share = 0.16 * gfx.glide(t, 6.2, 8.2)
            x, y, heading = gfx.along(self.route_points, share * self.route_lengths[-1], self.route_lengths)
            marker(canvas, x, y, heading, ORANGE, gfx.ramp(t, 6.2, 6.6))
        middle = gfx.along(self.route_points, 0.56 * self.route_lengths[-1], self.route_lengths)
        gfx.chip(canvas, f"Quickest route  ·  {self.route_minutes:.0f} min", middle[0], middle[1] - 44, 25, FG, (30, 34, 42),
                 alpha=gfx.window(t, 6.0, 7.6, 0.35), align="center", weight="demi", edge=ORANGE)

    def draw_closing(self, canvas, local):
        dim = 1 - 0.45 * gfx.glide(local, 5.2, 6.4)
        self.draw_route(canvas, self.route_points, self.route_lengths, 1.0, ORANGE, alpha=dim)
        self.draw_route(canvas, self.detour_points, self.detour_lengths, gfx.glide(local, 5.2, 7.6), BLUE)
        self.pin(canvas, ORIGIN, "Origin", 1.0)
        self.pin(canvas, DESTINATION, "Destination", 1.0, flag=True, below=False)
        for index, (kind, rgb) in enumerate((("sun", WARN), ("signal", RED), ("walker", TEAL))):
            self.badge(canvas, *self.hazards[index], kind, gfx.ramp(local, 0.7 + 0.8 * index, 1.2 + 0.8 * index), rgb)
        quick = gfx.along(self.route_points, 0.40 * self.route_lengths[-1], self.route_lengths)
        gfx.chip(canvas, f"Quickest  ·  {self.route_minutes:.0f} min", quick[0], quick[1] + 42, 25, FG, (30, 34, 42),
                 alpha=gfx.ramp(local, 3.2, 3.7), align="center", weight="demi", edge=ORANGE)
        other = gfx.along(self.detour_points, 0.62 * self.detour_lengths[-1], self.detour_lengths)
        gfx.chip(canvas, f"Around the hazards  ·  {self.detour_minutes:.0f} min", other[0], other[1] + 42, 25, FG, (30, 34, 42),
                 alpha=gfx.ramp(local, 7.4, 7.9), align="center", weight="demi", edge=BLUE)


def bilinear(corners, u, v):
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = corners
    top = (gfx.lerp(ax, bx, u), gfx.lerp(ay, by, u))
    bottom = (gfx.lerp(dx, cx, u), gfx.lerp(dy, cy, u))
    return gfx.lerp(top[0], bottom[0], v), gfx.lerp(top[1], bottom[1], v)


def inset(corners, share):
    return [bilinear(corners, u, v) for u, v in ((share, share), (1 - share, share), (1 - share, 1 - share), (share, 1 - share))]


def marker(canvas, x, y, heading, rgb, grow):
    """The car on the map: a bright arrowhead."""
    if grow <= 0:
        return
    size = 17 * gfx.pop(grow)
    canvas.drawCircle(x, y, size * 1.9, gfx.radial((x, y), size * 1.9, [(rgb, 0.55), (rgb, 0.0)], blend=skia.BlendMode.kPlus))
    canvas.save()
    canvas.translate(x, y)
    canvas.rotate(math.degrees(heading))
    canvas.drawPath(gfx.polyline([(size, 0), (-size * 0.75, -size * 0.72), (-size * 0.35, 0), (-size * 0.75, size * 0.72)], True), fill(FG))
    canvas.restore()


def sun_icon(canvas, rgb):
    canvas.drawCircle(0, 0, 8.5, fill(rgb))
    for index in range(8):
        angle = index * math.tau / 8
        canvas.drawLine(13 * math.cos(angle), 13 * math.sin(angle), 19 * math.cos(angle), 19 * math.sin(angle), stroke(rgb, 3.2))


def signal_icon(canvas, rgb):
    gfx.rounded_rect(canvas, -9, -20, 18, 40, 7, stroke(rgb, 3))
    for index, lit in enumerate((1.0, 0.35, 0.35)):
        canvas.drawCircle(0, -11.5 + index * 11.5, 3.8, fill(rgb, lit))


def walker_icon(canvas, rgb):
    canvas.drawCircle(1, -15, 4.6, fill(rgb))
    paint = stroke(rgb, 3.6)
    canvas.drawPath(gfx.polyline([(1, -8), (-1, 4), (-7, 18)]), paint)
    canvas.drawPath(gfx.polyline([(-1, 4), (6, 10), (8, 19)]), paint)
    canvas.drawPath(gfx.polyline([(-9, 0), (0, -6), (8, -1), (11, 4)]), paint)


ICONS = {"sun": sun_icon, "signal": signal_icon, "walker": walker_icon}
