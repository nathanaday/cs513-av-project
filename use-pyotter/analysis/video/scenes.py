"""Animated scenes for the final video, in manim (Community v0.22).

    docker run --rm --user $(id -u):$(id -g) -v DIR:/manim manimcommunity/manim:stable \
        manim -r 1920,1080 --fps 30 --disable_caching scenes.py STLScene ForecastScene FleetScene CostScene RouteScene SafetyScene RobustScene TimeScene ScatterScene

DIR holds this file and data.json (from export_anim_data.py).
"""
import json
import math
from pathlib import Path

import numpy as np
from manim import *

D = json.loads((Path(__file__).parent / "data.json").read_text())
BG, FG, MUTED, GRID = "#111318", "#ECEAE4", "#8B9099", "#2C313A"
NAIVE, RISK, WARN = "#F08A4B", "#5B8DEF", "#E8C547"
config.background_color = BG
Text.set_default(font="DejaVu Sans", color=FG)
MathTex.set_default(color=FG)


def title(s, sub=None):
    t = Text(s, font_size=46, weight=BOLD).to_corner(UL, buff=0.6)
    g = VGroup(t)
    if sub:
        g.add(Text(sub, font_size=26, color=MUTED).next_to(t, DOWN, aligned_edge=LEFT, buff=0.2))
    return g


class STLScene(Scene):
    """Robustness of phi_4 on the two evening runs (real telemetry, pyotter's STL)."""

    def construct(self):
        head = title("How close did a run come to its limit?",
                     "Town03, evening, seed 3: the same hazards for both drivers")
        self.play(FadeIn(head, shift=0.2 * DOWN), run_time=1)
        formula = MathTex(r"\varphi_4 = \mathbf{G}\,\mathbf{F}_{[0,\,0.5\,\mathrm{s}]}\,(a \ge -3.4)", font_size=42)
        formula.next_to(head, DOWN, aligned_edge=LEFT, buff=0.3)
        self.play(Write(formula), run_time=1.5)
        # Plotted as a + 8 on [0, 12], so that the time axis runs along the bottom.
        ax0 = Axes(x_range=[0, 280, 50], y_range=[0, 12, 2], x_length=11.2, y_length=3.2, tips=False,
                   axis_config={"color": GRID, "font_size": 22},
                   x_axis_config={"include_numbers": True, "decimal_number_config": {"num_decimal_places": 0, "color": MUTED}}
                   ).shift(0.05 * DOWN + 0.2 * RIGHT)
        ax = type("Shifted", (), {"c2p": staticmethod(lambda t, y: ax0.c2p(t, y + 8))})
        yticks = VGroup(*[MathTex(str(v), font_size=26, color=MUTED).next_to(ax.c2p(0, v), LEFT, buff=0.15) for v in (-8, -4, 0, 4)])
        labels = VGroup(Text("time (s)", font_size=22, color=MUTED).next_to(ax0.x_axis.get_right(), DOWN, buff=0.45).shift(0.3 * LEFT),
                        Text("acceleration (m/s²)", font_size=22, color=MUTED).rotate(PI / 2).next_to(yticks, LEFT, buff=0.2), yticks)
        self.play(Create(ax0), FadeIn(labels), run_time=1)
        limit = DashedLine(ax.c2p(0, -3.4), ax.c2p(280, -3.4), color=FG, stroke_width=2)
        limit_lbl = MathTex("-3.4", font_size=30).next_to(limit, RIGHT, buff=0.15)
        self.play(Create(limit), FadeIn(limit_lbl), run_time=0.8)

        def curve(t, y, color, width, opacity):
            pts = [ax.c2p(tt, min(4, max(-8, yy))) for tt, yy in zip(t, y)]
            return VMobject(stroke_color=color, stroke_width=width, stroke_opacity=opacity).set_points_as_corners(pts)

        marks = {}
        for mode, color in (("naive", NAIVE), ("risk-aware", RISK)):
            r = D["robustness"][mode]
            raw = curve(r["t"], r["a"], color, 1.2, 0.35)
            sus = curve(r["t"], r["sustained"], color, 3, 1)
            if mode == "risk-aware":
                self.play(*[m.animate.set_opacity(0.22) for m in marks["naive"][:2]], run_time=0.6)
            self.play(Create(raw), run_time=2.2, rate_func=linear)
            note = Text("F[0, 0.5 s]: it must recover within half a second, so one-tick spikes do not count", font_size=21, color=MUTED)
            note.next_to(formula, RIGHT, buff=0.6)
            if mode == "naive":
                self.play(FadeIn(note), run_time=0.5)
            self.play(Create(sus), run_time=2.2, rate_func=linear)
            if mode == "naive":
                self.play(FadeOut(note), run_time=0.4)
            p = ax.c2p(r["t_worst"], max(-8, r["a_worst"]))
            dot = Dot(p, radius=0.11, color=color)
            arrow = DoubleArrow(ax.c2p(r["t_worst"], -3.4), p, buff=0, color=FG, stroke_width=3,
                                max_tip_length_to_length_ratio=0.25)
            verdict = "failed" if r["rho"] < 0 else "held"
            lbl = MathTex(rf"\rho = {r['rho']:+.2f}\ \text{{({verdict})}}", font_size=38, color=color)
            lbl.next_to(dot, RIGHT, buff=0.3).shift(0.3 * (DOWN if r["rho"] < 0 else UP))
            lbl.add_background_rectangle(color=BG, opacity=0.85, buff=0.08)
            self.play(GrowFromCenter(dot), GrowArrow(arrow), Write(lbl), run_time=1.2)
            marks[mode] = [raw, sus, dot, arrow, lbl]
            self.wait(1.2)
        rule = MathTex(r"\rho(\mathbf{G}\,\psi) = \min_t \rho(\psi, t)\qquad \rho > 0:\ \text{held, with that much room}"
                       r"\qquad \rho < 0:\ \text{failed, by that much}", font_size=30, color=FG).move_to([0, -2.45, 0])
        self.play(FadeOut(labels[0]), FadeIn(rule, shift=0.2 * UP), run_time=1)
        self.wait(2)


class CostScene(Scene):
    """The risk-aware cost, built term by term, and the speed factor."""

    def construct(self):
        head = title("The risk-aware planner")
        self.play(FadeIn(head), run_time=0.8)
        c = MathTex(r"\text{cost}(r, v)", "=", r"T(r, v)", "+", r"2", r"\cdot", r"P(r, v)", font_size=58).shift(1.9 * UP)
        c[6].set_color(RISK)
        self.play(Write(c[0:3]), run_time=1.2)
        self.play(Write(c[3:]), run_time=1.2)
        tag_t = Text("planned time: traffic, lights, bends, starts and stops", font_size=24, color=MUTED)
        tag_t.next_to(c[2], DOWN, buff=0.35).shift(1.2 * LEFT)
        tag_p = Text("predicted penalty", font_size=24, color=RISK).next_to(c[6], DOWN, buff=0.35)
        self.play(FadeIn(tag_t), FadeIn(tag_p), run_time=0.8)
        p = MathTex(r"P(r, v)", "=", r"\sum_i", r"h(\ell_i)", r"\cdot", r"\Big(0.25 + \big(\tfrac{v_i}{30\,\mathrm{km/h}}\big)^2\Big)",
                    r"\cdot", r"\Delta t_i", font_size=50).shift(0.15 * DOWN)
        p[0].set_color(RISK)
        self.play(FadeOut(tag_t), FadeOut(tag_p), Write(p), run_time=2)
        boxes = [(p[3], "hazard score of the lane:\nforecast rates × severity,\nraised by glare, rain, fog", LEFT),
                 (p[5], "speed factor", DOWN), (p[7], "seconds spent\non the lane", RIGHT)]
        notes = VGroup()
        for part, txt, side in boxes:
            sr = SurroundingRectangle(part, color=WARN, buff=0.1, corner_radius=0.08)
            n = Text(txt, font_size=22, color=WARN, line_spacing=0.8)
            n.next_to(sr, DOWN, buff=0.25)
            self.play(Create(sr), FadeIn(n), run_time=0.7)
            self.wait(0.6)
            notes.add(sr, n)
        self.play(FadeOut(notes), run_time=0.5)
        self.play(FadeOut(c), p.animate.move_to([0, 1.9, 0]), run_time=0.8)
        ax = Axes(x_range=[0, 50, 10], y_range=[0, 3, 1], x_length=5.6, y_length=2.6, tips=False,
                  axis_config={"color": GRID, "include_numbers": True, "font_size": 20,
                               "decimal_number_config": {"num_decimal_places": 0, "color": MUTED}}).move_to([-2.6, -0.4, 0])
        f = ax.plot(lambda v: 0.25 + (v / 30) ** 2, x_range=[0, 50], color=RISK, stroke_width=4)
        xl = Text("v (km/h)", font_size=20, color=MUTED).next_to(ax.x_axis, DOWN, buff=0.35)
        self.play(Create(ax), FadeIn(xl), run_time=0.8)
        self.play(Create(f), run_time=1.5)
        d0 = Dot(ax.c2p(0, 0.25), color=WARN)
        n0 = Text("0.25: crawling through\ndanger is never free", font_size=24, color=FG, line_spacing=0.8).next_to(ax, RIGHT, buff=0.6).shift(0.6 * UP)
        n1 = Text("(v/30)²: stopping distance grows\nwith the square of speed", font_size=24, color=FG, line_spacing=0.8).next_to(n0, DOWN, aligned_edge=LEFT, buff=0.4)
        self.play(GrowFromCenter(d0), FadeIn(n0), run_time=0.8)
        self.play(FadeIn(n1), run_time=0.8)
        self.wait(1)
        search = Text("Search: Dijkstra over (lane, speed) choices: the exact least-cost plan, for the model",
                      font_size=26, color=FG).move_to([0, -2.2, 0])
        self.play(FadeOut(VGroup(ax, f, xl, d0, n0, n1)), p.animate.move_to([0, -0.15, 0]), FadeIn(c), FadeIn(search, shift=0.2 * UP), run_time=1)
        self.wait(2)


class RouteScene(Scene):
    """Town01 at night: the runner junction, and the two routes the planner picks."""

    def construct(self):
        town = D["town01"]
        xs = [x for pts in town["lanes"].values() for x, _ in pts]
        ys = [y for pts in town["lanes"].values() for _, y in pts]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        s = 4.4 / (max(ys) - min(ys))
        to = lambda x, y: np.array([(x - cx) * s + 3.3, -(y - cy) * s - 0.4, 0])
        head = title("Same night, two routes", "Town01: a red-light runner about every 3 s at one junction")
        self.play(FadeIn(head), run_time=0.8)
        roads = VGroup(*[VMobject(stroke_color="#3A404A", stroke_width=5).set_points_as_corners([to(*p) for p in pts])
                         for pts in town["lanes"].values()])
        self.play(Create(roads), run_time=1.8, lag_ratio=0.01)
        hot = to(*town["hot_center"])
        ring = Circle(radius=0.38, color=NAIVE, stroke_width=5).move_to(hot)
        glow = Dot(hot, radius=0.16, color=NAIVE)
        self.play(GrowFromCenter(glow), Create(ring), run_time=0.8)
        self.play(ring.animate.scale(1.35).set_stroke(opacity=0.3), rate_func=there_and_back, run_time=1)

        def path(mode):
            pts = []
            for st in town[mode]:
                lane = town["lanes"][st["segment"]]
                pts += [to(*p) for p in lane]
            return pts

        info = {"naive": ("Naive: quickest at the limits", "141 s · penalty 416"),
                "risk-aware": ("Risk-aware: time + 2 × penalty", "168 s · penalty 12")}
        y0 = 1.25
        for mode, color in (("naive", NAIVE), ("risk-aware", RISK)):
            pts = path(mode)
            line = VMobject(stroke_color=color, stroke_width=9).set_points_as_corners(pts)
            if mode == "naive":
                a, b = Dot(pts[0], radius=0.14, color=FG), Dot(pts[-1], radius=0.14, color=FG)
                la = Text("A", font_size=28, weight=BOLD).next_to(a, UP, buff=0.12)
                lb = Text("B", font_size=28, weight=BOLD).next_to(b, RIGHT, buff=0.15)
                self.play(FadeIn(a), FadeIn(b), FadeIn(la), FadeIn(lb), run_time=0.6)
            t1 = Text(info[mode][0], font_size=30, color=color, weight=BOLD).move_to([-4.2, y0, 0], aligned_edge=LEFT).to_edge(LEFT, buff=0.7)
            t2 = Text(info[mode][1], font_size=40, color=FG).next_to(t1, DOWN, aligned_edge=LEFT, buff=0.2)
            self.play(Create(line), FadeIn(t1), run_time=2.4, rate_func=linear)
            self.play(Write(t2), run_time=0.8)
            slow = [st for st in town[mode] if st["speed"] < 49]
            if slow:
                note = Text(f"{len(slow)} lanes slowed to about 33 km/h near crossings", font_size=22, color=MUTED)
                note.next_to(t2, DOWN, aligned_edge=LEFT, buff=0.2)
                self.play(FadeIn(note), run_time=0.6)
            y0 -= 1.85
            self.wait(1)
        diff = Text("27 s longer, penalty 416 → 12", font_size=30, color=WARN).to_edge(LEFT, buff=0.7).shift(2.35 * DOWN)
        self.play(FadeIn(diff, shift=0.2 * UP), run_time=0.8)
        self.wait(2)


class SafetyScene(Scene):
    """Close calls and STL satisfaction on the 132 paired runs."""

    def construct(self):
        head = title("Safer where the routes differ", "11 of 13 scenarios · 132 paired runs")
        self.play(FadeIn(head), run_time=0.8)
        base = -1.55
        h = lambda v: 3.2 * v / 1.47
        bars = VGroup()
        for i, (name, v, color) in enumerate((("Naive", 1.47, NAIVE), ("Risk-aware", 0.51, RISK))):
            x = -5.3 + 2.2 * i
            bar = Rectangle(width=1.5, height=h(v), fill_color=color, fill_opacity=1, stroke_width=0)
            bar.move_to([x, base + h(v) / 2, 0])
            val = DecimalNumber(0, num_decimal_places=2, font_size=48).next_to(bar, UP, buff=0.15)
            lbl = Text(name, font_size=26).move_to([x, base - 0.35, 0])
            val.add_updater(lambda m, b=bar: m.next_to(b, UP, buff=0.15))
            bars.add(VGroup(bar, val, lbl))
            self.play(GrowFromEdge(bar, DOWN), ChangeDecimalToValue(val, v), FadeIn(lbl), run_time=1.2)
        cap = Text("close calls per run", font_size=24, color=MUTED).move_to([-4.2, base - 0.85, 0])
        self.play(FadeIn(cap), run_time=0.4)
        self.wait(0.8)
        right = VGroup()
        y = 1.4
        for label, a, b in (("All seven STL requirements held", 34, 67), ("φ₂: 2 m gap to road users held", 83, 95)):
            t = Text(label, font_size=28, weight=BOLD).move_to([0.2, y, 0], aligned_edge=LEFT)
            self.play(FadeIn(t), run_time=0.5)
            for k, (v, color) in enumerate(((a, NAIVE), (b, RISK))):
                yy = y - 0.6 - 0.55 * k
                bar = Rectangle(width=max(0.01, 5.2 * v / 100), height=0.42, fill_color=color, fill_opacity=1, stroke_width=0)
                bar.move_to([0.2, yy, 0], aligned_edge=LEFT)
                num = Integer(0, font_size=34, unit=r"\%").next_to(bar, RIGHT, buff=0.2)
                num.add_updater(lambda m, bb=bar: m.next_to(bb, RIGHT, buff=0.2))
                self.play(GrowFromEdge(bar, LEFT), ChangeDecimalToValue(num, v), run_time=0.9)
                right.add(bar, num)
            y -= 1.9
        coll = Text("Collisions: 3 naive, 1 risk-aware", font_size=26, color=MUTED).move_to([0.2, -2.25, 0], aligned_edge=LEFT)
        self.play(FadeIn(coll), run_time=0.6)
        self.wait(2.5)


class TimeScene(Scene):
    """The cost in time, with its interval."""

    def construct(self):
        head = title("The cost in time", "risk-aware minus naive trip time · same 132 pairs")
        self.play(FadeIn(head), run_time=0.8)
        nl = NumberLine(x_range=[-10, 30, 5], length=11, color=GRID, include_numbers=True, font_size=28,
                        decimal_number_config={"color": MUTED, "num_decimal_places": 0}).shift(0.6 * DOWN)
        self.play(Create(nl), run_time=1)
        zero = DashedLine(nl.n2p(0) + 1.1 * DOWN, nl.n2p(0) + 1.4 * UP, color=MUTED)
        self.play(Create(zero), run_time=0.5)
        dot = Dot(nl.n2p(8), radius=0.18, color=FG)
        big = Text("+8 s", font_size=110, weight=BOLD).next_to(nl.n2p(8), UP, buff=1.4)
        self.play(GrowFromCenter(dot), Write(big), run_time=1)
        bar = Line(nl.n2p(8), nl.n2p(8), color=RISK, stroke_width=16)
        self.add(bar)
        self.bring_to_front(dot)
        self.play(bar.animate.put_start_and_end_on(nl.n2p(-2), nl.n2p(20)), run_time=1.4)
        l1 = Text("−2", font_size=30, color=RISK).next_to(nl.n2p(-2), UP, buff=0.35)
        l2 = Text("+20", font_size=30, color=RISK).next_to(nl.n2p(20), UP, buff=0.35)
        self.play(FadeIn(l1), FadeIn(l2), run_time=0.5)
        msg = Text("95% interval includes zero: no clear cost in time", font_size=32).next_to(nl, DOWN, buff=1.0)
        self.play(FadeIn(msg, shift=0.2 * UP), run_time=0.8)
        self.wait(2.5)


class ScatterScene(Scene):
    """Predicted penalty against close calls, one dot per route."""

    def construct(self):
        head = title("Did the planner predict the risk?", "one dot per route · mean close calls over 12 seeds")
        self.play(FadeIn(head), run_time=0.8)
        ax = Axes(x_range=[0.5, 3.1, 1], y_range=[0, 3.6, 1], x_length=7.8, y_length=3.6, tips=False,
                  axis_config={"color": GRID, "font_size": 22},
                  y_axis_config={"include_numbers": True, "decimal_number_config": {"num_decimal_places": 0, "color": MUTED}}
                  ).to_edge(LEFT, buff=1.0).shift(0.15 * UP)
        ticks = VGroup(*[Text(str(10 ** k), font_size=22, color=MUTED).next_to(ax.c2p(k, 0), DOWN, buff=0.25) for k in (1, 2, 3)])
        xl = Text("predicted penalty (log scale)", font_size=22, color=MUTED).next_to(ax.x_axis, DOWN, buff=0.55)
        yl = Text("close calls per run", font_size=22, color=MUTED).rotate(PI / 2).next_to(ax.y_axis, LEFT, buff=0.45)
        self.play(Create(ax), FadeIn(ticks), FadeIn(xl), FadeIn(yl), run_time=1)
        pos = lambda p: ax.c2p(math.log10(p["penalty"]), p["cc"])
        by = {}
        for p in D["scatter"]:
            by.setdefault(p["scenario"], {})[p["mode"]] = p
        anims = []
        for scen, pair in sorted(by.items()):
            group = VGroup()
            if len(pair) == 2 and pair["naive"]["penalty"] != pair["risk-aware"]["penalty"]:
                group.add(Line(pos(pair["naive"]), pos(pair["risk-aware"]), color="#4A505A", stroke_width=3))
            for mode, p in pair.items():
                same = len(pair) == 2 and pair["naive"]["penalty"] == pair["risk-aware"]["penalty"]
                group.add(Dot(pos(p), radius=0.1, color=MUTED if same else (NAIVE if mode == "naive" else RISK)))
            anims.append(FadeIn(group, scale=0.5))
        self.play(LaggedStart(*anims, lag_ratio=0.18), run_time=3.5)
        stats = VGroup(
            VGroup(Text("11 of 12", font_size=54, weight=BOLD),
                   Text("scenarios: the higher-penalty\nroute had more close calls", font_size=22, color=MUTED, line_spacing=0.8)),
            VGroup(Text("58%", font_size=54, weight=BOLD),
                   Text("of close calls on the riskiest\nquarter of each route", font_size=22, color=MUTED, line_spacing=0.8)),
            VGroup(Text("10× → 1.8×", font_size=54, weight=BOLD, color=WARN),
                   Text("ten times the penalty, only\n1.8 times the close calls", font_size=22, color=MUTED, line_spacing=0.8)))
        for g in stats:
            g.arrange(DOWN, aligned_edge=LEFT, buff=0.12)
        stats.arrange(DOWN, aligned_edge=LEFT, buff=0.4).scale(0.9).to_edge(RIGHT, buff=0.5).shift(0.15 * DOWN)
        self.play(FadeIn(stats[0], shift=0.2 * LEFT), run_time=0.8)
        self.wait(1.5)
        self.play(FadeIn(stats[1], shift=0.2 * LEFT), run_time=0.8)
        self.wait(1.5)
        xs = np.array([p["penalty"] for p in D["scatter"]])
        ys = np.array([p["cc"] for p in D["scatter"]])
        k = float((ys * xs ** 0.25).sum() / (xs ** 0.5).sum())
        fit = ax.plot(lambda lx: k * (10 ** lx) ** 0.25, x_range=[0.55, 3.05], color=WARN, stroke_width=4)
        self.play(Create(fit), FadeIn(stats[2], shift=0.2 * LEFT), run_time=1.5)
        runners = [p for p in D["scatter"] if p["runner"] and p["mode"] == "naive"]
        if runners:
            ring = SurroundingRectangle(VGroup(*[Dot(pos(p)) for p in runners]), color=NAIVE, buff=0.25, corner_radius=0.2)
            rl = Text("runner routes", font_size=24, color=NAIVE).next_to(ring, UP, buff=0.12).align_to(ring, RIGHT)
            rl.add_background_rectangle(color=BG, opacity=0.9, buff=0.06)
            self.play(Create(ring), FadeIn(rl), run_time=1)
        self.wait(2.5)


def town01_frame(height=4.4, center=(3.3, -0.4)):
    """A map transform for town01: world (x, y) in metres to scene coordinates, north up."""
    town = D["town01"]
    xs = [x for pts in town["lanes"].values() for x, _ in pts]
    ys = [y for pts in town["lanes"].values() for _, y in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    s = height / (max(ys) - min(ys))
    return lambda x, y: np.array([(x - cx) * s + center[0], -(y - cy) * s + center[1], 0])


class ForecastScene(Scene):
    """The town01 night forecast (rates per lane), then what seed 1 actually rolled from it."""

    def construct(self):
        town, roll = D["town01"], D["roll"]
        to = town01_frame(center=(3.9, -0.4))
        head = title("A forecast says what is likely", "Town01 at night · a rate per second, for every lane")
        self.play(FadeIn(head), run_time=0.8)
        roads = VGroup(*[VMobject(stroke_color="#3A404A", stroke_width=5).set_points_as_corners([to(*p) for p in pts])
                         for pts in town["lanes"].values()])
        self.play(Create(roads), run_time=1.5, lag_ratio=0.01)
        top = max(town["ped_rate"].values()) or 1.0
        tinted = VGroup(*[VMobject(stroke_color=RISK, stroke_width=5, stroke_opacity=0.25 + 0.75 * town["ped_rate"][sid] / top)
                          .set_points_as_corners([to(*p) for p in pts]) for sid, pts in town["lanes"].items()])
        t1 = Text("Pedestrians: rare tonight", font_size=34, color=RISK, weight=BOLD).to_edge(LEFT, buff=0.7).shift(1.3 * UP)
        self.play(FadeIn(tinted), FadeIn(t1), run_time=1)
        hot = to(*town["hot_center"])
        ring = Circle(radius=0.38, color=NAIVE, stroke_width=5).move_to(hot)
        t2 = Text("One junction: a car runs\nthe red about every 3 s", font_size=34, color=NAIVE, weight=BOLD,
                  line_spacing=0.8).next_to(t1, DOWN, aligned_edge=LEFT, buff=0.5)
        self.play(Create(ring), FadeIn(t2), run_time=0.8)
        self.play(ring.animate.scale(1.35).set_stroke(opacity=0.3), rate_func=there_and_back, run_time=1)
        self.wait(1.5)

        head2 = title("A seed rolls what actually happens", f"seed {roll['seed']}: who appears, where, and when")
        self.play(FadeOut(t1), FadeOut(t2), FadeOut(tinted), ReplacementTransform(head, head2), run_time=0.8)
        t = ValueTracker(0)
        events = roll["events"]
        life = 40.0

        def flashes():
            now, g = t.get_value(), VGroup()
            for e in events:
                age = now - e["t"]
                if 0 <= age < life:
                    runner = e["hazard"] == "red_light_runner"
                    g.add(Dot(to(*e["xy"]), radius=0.1 if runner else 0.13, color=NAIVE if runner else RISK,
                              fill_opacity=1 - age / life))
            return g

        def counts():
            now = t.get_value()
            n_run = sum(e["t"] <= now and e["hazard"] == "red_light_runner" for e in events)
            n_ped = sum(e["t"] <= now and e["hazard"] == "pedestrian" for e in events)
            g = VGroup(Text(f"t = {now:3.0f} s", font_size=30, color=MUTED),
                       Text(f"{n_run} red-light runners", font_size=34, color=NAIVE, weight=BOLD),
                       Text(f"{n_ped} pedestrians", font_size=34, color=RISK, weight=BOLD))
            return g.arrange(DOWN, aligned_edge=LEFT, buff=0.3).to_edge(LEFT, buff=0.7).shift(0.6 * UP)

        dots, panel = always_redraw(flashes), always_redraw(counts)
        self.add(dots, panel)
        self.play(t.animate.set_value(roll["duration_s"]), run_time=8, rate_func=linear)
        self.remove(dots)
        same = Text("Same forecast + same seed\n= the same roll, and both\ndrivers face exactly this day.", font_size=30,
                    color=WARN, line_spacing=0.8).to_edge(LEFT, buff=0.7).shift(1.6 * DOWN)
        self.play(FadeIn(same, shift=0.2 * UP), run_time=0.8)
        self.wait(2.5)


class RobustScene(Scene):
    """Braking robustness on the paired runs: by how much each run held or failed."""

    def construct(self):
        pairs = D["braking_pairs"]
        n = len(pairs)
        head = title("Robustness says by how much",
                     f"braking requirement φ4 · {n} paired runs where the roads differed")
        self.play(FadeIn(head), run_time=0.8)
        lo, hi = -4.0, 3.0
        line = NumberLine(x_range=[lo, hi, 1], length=9.6, color=GRID, include_numbers=True, font_size=26,
                          decimal_number_config={"num_decimal_places": 0, "color": MUTED}).shift(0.55 * RIGHT + 0.55 * DOWN)
        unit = Text("m/s²", font_size=24, color=MUTED).next_to(line, RIGHT, buff=0.25)
        zero = DashedLine(line.n2p(0) + 0.1 * DOWN, line.n2p(0) + 2.6 * UP, color=MUTED, dash_length=0.12)
        fl = Text("← failed", font_size=26, color=MUTED).next_to(line.n2p(0), DOWN, buff=0.6).shift(0.85 * LEFT)
        hl = Text("held →", font_size=26, color=MUTED).next_to(line.n2p(0), DOWN, buff=0.6).shift(0.75 * RIGHT)
        self.play(Create(line), FadeIn(unit), Create(zero), FadeIn(fl), FadeIn(hl), run_time=1)
        rng = np.random.default_rng(0)
        rows = {"naive": 2.0, "risk-aware": 0.9}  # height above the axis
        stats = {}
        for k, (mode, color) in enumerate((("naive", NAIVE), ("risk-aware", RISK))):
            vals = np.array([p[k] for p in pairs])
            y = rows[mode]
            dots = VGroup(*[Dot(line.n2p(float(np.clip(v, lo, hi))) + (y + rng.uniform(-0.3, 0.3)) * UP,
                                radius=0.055, color=color, fill_opacity=0.8) for v in vals])
            name = Text("Naive" if mode == "naive" else "Risk-aware", font_size=28, color=color, weight=BOLD)
            name.next_to(line.n2p(lo) + y * UP, LEFT, buff=0.35)
            self.play(FadeIn(name), LaggedStart(*[FadeIn(d, scale=0.3) for d in dots], lag_ratio=0.01), run_time=1.6)
            med = float(np.median(vals))
            mark = Line(line.n2p(med) + (y - 0.4) * UP, line.n2p(med) + (y + 0.4) * UP, color=FG, stroke_width=6)
            lab = Text(f"median {med:+.2f}", font_size=26, weight=BOLD)
            lab.next_to(mark, RIGHT, buff=0.12).shift(0.42 * UP).add_background_rectangle(color=BG, opacity=0.85, buff=0.05)
            self.play(Create(mark), FadeIn(lab), run_time=0.7)
            stats[mode] = vals
            self.wait(0.6)
        more = int(sum(b > a for a, b in pairs))
        held = (int((stats["naive"] >= 0).sum()), int((stats["risk-aware"] >= 0).sum()))
        note = Text(f"Risk-aware had more room in {more} of {n} pairs  ·  held in {held[0]} → {held[1]} runs",
                    font_size=28, color=WARN).next_to(line, DOWN, buff=1.05)
        self.play(FadeIn(note, shift=0.2 * UP), run_time=0.8)
        self.wait(2.5)


class FleetScene(Scene):
    """All 312 runs at once, fast-forwarded: one small map per scenario, 12 naive and 12 risk-aware cars on each,
    a ring wherever a car had a close call."""

    def construct(self):
        fleet = D["fleet"]
        scen = fleet["scenarios"]
        same = set(fleet["same_roads"])
        head = title("Every run, fast-forwarded",
                     "13 scenarios × 12 seeds × 2 drivers = 312 runs · a ring marks a close call")
        self.play(FadeIn(head), run_time=0.8)
        cols, rows = 5, 3
        x0, x1, y0, y1 = -6.95, 6.95, -2.62, 2.12
        cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
        tiles, roads, cars, rings, counters, labels = VGroup(), VGroup(), [], [], [], {}
        for k, (name, runs) in enumerate(scen.items()):
            c, r = k % cols, k // cols
            cx, cy = x0 + cw * (c + 0.5), y1 - ch * (r + 0.5)
            box = RoundedRectangle(width=cw - 0.12, height=ch - 0.1, corner_radius=0.08, stroke_color=GRID,
                                   stroke_width=2, fill_color="#16191E", fill_opacity=1).move_to([cx, cy, 0])
            short = name.split("-", 1)[1]
            lab = Text(short, font_size=18, color=MUTED if name in same else FG).move_to(
                [cx - cw / 2 + 0.14, cy + ch / 2 - 0.2, 0], aligned_edge=LEFT)
            pts = np.array([(x, -y) for run in runs for _, x, y in run["path"]])
            (mx, my), (Mx, My) = pts.min(axis=0), pts.max(axis=0)
            mw, mh = cw - 0.5, ch - 0.62
            s = min(mw / max(Mx - mx, 1), mh / max(My - my, 1))
            mcx, mcy = cx, cy - 0.05
            to = lambda x, y, s=s, mx=mx, my=my, Mx=Mx, My=My, mcx=mcx, mcy=mcy: np.array(
                [mcx + (x - (mx + Mx) / 2) * s, mcy + (-y - (my + My) / 2) * s, 0])
            for mode, color in (("naive", NAIVE), ("risk-aware", RISK)):
                first = next(run for run in runs if run["mode"] == mode)
                roads.add(VMobject(stroke_color=color, stroke_width=3, stroke_opacity=0.35)
                          .set_points_as_corners([to(x, y) for _, x, y in first["path"]]))
            tally = {}
            for mode, color in (("naive", NAIVE), ("risk-aware", RISK)):
                for run in runs:
                    if run["mode"] != mode:
                        continue
                    ts = np.array([p[0] for p in run["path"]])
                    xy = np.array([to(x, y)[:2] for _, x, y in run["path"]])
                    dot = Dot(xy[0].tolist() + [0], radius=0.045, color=color)
                    cars.append((dot, ts, xy))
                    for t_c, level in run["calls"]:
                        at = np.array([np.interp(t_c, ts, xy[:, 0]), np.interp(t_c, ts, xy[:, 1]), 0])
                        ring = Circle(radius=0.06, color=WARN if level != "beyond_braking" else "#FF5A5A",
                                      stroke_width=3).move_to(at).set_stroke(opacity=0)
                        rings.append((ring, t_c, at))
                    tally.setdefault(mode, []).extend(t_c for t_c, _ in run["calls"])
            counters.append((tally, cx + cw / 2 - 0.14, cy - ch / 2 + 0.2))
            labels[name] = VGroup(box, lab)
            tiles.add(VGroup(box, lab))
        self.play(FadeIn(tiles, lag_ratio=0.05), run_time=1)
        self.play(Create(roads), run_time=1.4)
        dots = VGroup(*[d for d, _, _ in cars])
        ring_group = VGroup(*[r for r, _, _ in rings])
        self.add(ring_group, dots)
        T = ValueTracker(0)
        life = 14.0

        def move(_):
            t = T.get_value()
            for d, ts, xy in cars:
                d.move_to([np.interp(t, ts, xy[:, 0]), np.interp(t, ts, xy[:, 1]), 0])
            for ring, t_c, at in rings:
                age = t - t_c
                if 0 <= age < life:
                    ring.set_width(0.12 + 0.5 * age / life).move_to(at).set_stroke(opacity=1 - age / life)
                else:
                    ring.set_stroke(opacity=0)

        dots.add_updater(move)
        cache = {}

        def tally_text(i, tally, x, y):
            def make():
                t = T.get_value()
                n = sum(tc <= t for tc in tally.get("naive", []))
                m = sum(tc <= t for tc in tally.get("risk-aware", []))
                key = (i, n, m)
                if key not in cache:
                    g = VGroup(Text(str(n), font_size=20, color=NAIVE, weight=BOLD),
                               Text(str(m), font_size=20, color=RISK, weight=BOLD)).arrange(RIGHT, buff=0.18)
                    cache[key] = g.move_to([x, y, 0], aligned_edge=RIGHT)
                return cache[key].copy()
            return always_redraw(make)

        tallies = VGroup(*[tally_text(i, *c) for i, c in enumerate(counters)])
        clocks = {}

        def clock():
            s = int(T.get_value())
            if s not in clocks:
                clocks[s] = Text(f"t = {s} s", font_size=30, color=FG).move_to([x0 + cw * 3 + 0.35, y0 + ch * 0.62, 0], aligned_edge=LEFT)
            return clocks[s].copy()

        clk = always_redraw(clock)
        key = VGroup(Text("close calls so far:", font_size=20, color=MUTED),
                     Text("naive", font_size=20, color=NAIVE, weight=BOLD),
                     Text("risk-aware", font_size=20, color=RISK, weight=BOLD)).arrange(RIGHT, buff=0.18)
        key.move_to([x0 + cw * 3 + 0.35, y0 + ch * 0.88, 0], aligned_edge=LEFT)
        self.add(tallies, clk, key)
        end = max(p[0] for runs in scen.values() for run in runs for p in run["path"][-1:])
        self.play(T.animate.set_value(end + 2), run_time=24, rate_func=linear)
        dots.clear_updaters()
        dim = [labels[n] for n in scen if n in same]
        note = Text("2 of 13: the same road for both.\nThe other 11: 132 paired runs.", font_size=24, color=WARN,
                    line_spacing=0.8).move_to([x0 + cw * 3 + 0.35, y0 + ch * 0.25, 0], aligned_edge=LEFT)
        self.play(*[m.animate.set_opacity(0.35) for m in dim], FadeIn(note), run_time=1)
        self.wait(2)
