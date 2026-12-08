"""Render the video's slides to 1920x1080 PNGs with headless Chromium.

    python3 build_slides.py OUT_DIR ISSUE29_OUT_DIR ROUTE_CARD_DIR

The bottom 170 px of every slide stay empty for the burned-in subtitles.
"""
import collections
import csv
import math
import os
import subprocess
import sys
from pathlib import Path

OUT, A29, CARDS = (Path(p).resolve() for p in sys.argv[1:4])
IMAGES = Path(__file__).resolve().parents[2] / "images"
CHROME = next(Path.home().glob(".cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
NAIVE, RISK, INK, MUTED, PAPER = "#F08A4B", "#5B8DEF", "#ECEAE4", "#9AA0A9", "#111318"
WARN = "#E8C547"

CSS = f"""
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">
<style>
html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:{PAPER};color:{INK};
  font-family:Inter,'Liberation Sans',sans-serif}}
.s{{box-sizing:border-box;width:1920px;height:910px;padding:70px 110px 0;display:flex;flex-direction:column;gap:36px}}
h1{{margin:0;font-family:'Space Grotesk',Inter,sans-serif;font-size:64px;line-height:1.1;font-weight:700}}
h2{{margin:0;font-size:30px;font-weight:500;color:{MUTED}}}
.k{{font-size:15px;letter-spacing:.14em;text-transform:uppercase;color:{MUTED};font-weight:600}}
.row{{display:flex;gap:56px;align-items:flex-start;min-height:0;flex:1}}
img{{display:block}} .fig{{border-radius:12px;box-shadow:0 0 0 2px #2C313A}}
.c{{justify-content:center}} .naive{{color:{NAIVE}}} .risk{{color:{RISK}}}
</style>"""


def page(name, body):
    html = OUT / f"{name}.html"
    html.write_text(f"<!doctype html><html><head><meta charset='utf-8'>{CSS}</head><body>{body}</body></html>")
    subprocess.run([str(CHROME), "--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=1920,1080",
                    "--virtual-time-budget=4000", f"--screenshot={OUT / (name + '.png')}", html.as_uri()],
                   check=True, capture_output=True)
    print("wrote", name)


def page_steps(name, body, n):
    """Write NAME-1 ... NAME-n: in step k, elements of class h(k+1) and later are hidden (they keep their space)."""
    for k in range(1, n + 1):
        hide = "".join(f".h{j}{{visibility:hidden}}" for j in range(k + 1, n + 1))
        page(f"{name}-{k}", f"<style>{hide}</style>" + body)


def img(path):
    return Path(path).resolve().as_uri()


OUT.mkdir(parents=True, exist_ok=True)

page("s02a-title", f"""<div class="s" style="justify-content:center;gap:28px">
<div class="k">CSCI 513 · Final project</div>
<h1 style="font-size:96px">Planning around<br>forecast risk</h1>
<h2>Can a forecast of hazards make a self-driving car's route safer?</h2>
<div style="font-size:28px;margin-top:24px">Nathan · Illy · Jeslyn · Rachel · Yonsoo · Tomo</div></div>""")

page("s02b-question", f"""<div class="s" style="justify-content:center;gap:40px">
<div class="k">Our question</div>
<h1 style="font-size:72px;font-weight:600;max-width:1550px">If a car knows <span class="risk">where danger is likely</span>,
can it choose a safer route and safer speeds <span class="risk">without losing much time</span>?</h1>
<div style="display:flex;gap:28px;font-size:30px;color:{MUTED};margin-top:20px">
<span>forecast</span><span>→</span><span>plan</span><span>→</span><span>drive in CARLA</span><span>→</span><span>312 runs</span></div></div>""")

modules = "".join(f"<div style='display:flex;gap:20px;align-items:baseline'><b style='font-size:34px;min-width:30px'>{i}</b>"
                  f"<div><div style='font-size:34px;font-weight:600'>{n}</div><div style='font-size:24px;color:{MUTED}'>{d}</div></div></div>"
                  for i, (n, d) in enumerate([("World Generator", "map → forecast: hazard chances per lane, weather, time of day"),
                                             ("Planner", "forecast → route: lanes and a target speed on each"),
                                             ("Scenario Generator", "forecast + seed → who appears, where, when"),
                                             ("Driver", "drives route + roll in CARLA → telemetry at 20 Hz"),
                                             ("Safety Evaluation", "telemetry → 7 requirements and close calls")], 1))
page("s03a-pipeline", f"""<div class="s"><div class="row" style="gap:80px">
<img src="{img(IMAGES / 'data-flow.png')}" style="height:840px;border-radius:12px">
<div style="display:flex;flex-direction:column;gap:30px;padding-top:30px"><h1>Five modules,<br>one file each</h1>{modules}</div>
</div></div>""")

# Forecast card is 2534x988 px; the runner junction sits near (2385, 298) in the card.
w = 1700
scale = w / 2534
page("s03b-forecast", f"""<div class="s"><div><h1>A forecast says what is likely</h1>
<h2>town01-night-runners: chance per second, per lane</h2></div>
<div style="position:relative;width:{w}px">
<img class="fig" src="{img(IMAGES / 'card-forecast.png')}" style="width:{w}px">
<div style="position:absolute;left:{2385 * scale - 55}px;top:{298 * scale - 55}px;width:110px;height:110px;border:6px solid {NAIVE};border-radius:50%"></div>
<div style="position:absolute;left:{2385 * scale - 330}px;top:{298 * scale + 70}px;font-size:28px;font-weight:700;color:{NAIVE};background:{PAPER};padding:4px 10px">a runner ≈ every 3 s</div>
</div></div>""")

page("s03c-spawns", f"""<div class="s"><div><h1>A seed rolls what actually happens</h1>
<h2>Both drivers face the same roll. The planner never sees it.</h2></div>
<img class="fig" src="{img(IMAGES / 'card-spawns.png')}" style="width:1700px"></div>""")

naive_card = next(CARDS.glob("town01-night-runners-naive.*.png"))
risk_card = next(CARDS.glob("town01-night-runners-risk-aware.*.png"))
page("s04a-routes", f"""<div class="s" style="gap:24px"><h1>Same night, two routes</h1>
<div class="row" style="gap:48px">
<div><div style="font-size:30px;font-weight:700" class="naive">Naive · 141 s · penalty 416</div>
<img src="{img(naive_card)}" style="height:690px;margin-top:12px;border:3px solid {NAIVE};border-radius:8px"></div>
<div><div style="font-size:30px;font-weight:700" class="risk">Risk-aware · 168 s · penalty 12</div>
<img src="{img(risk_card)}" style="height:690px;margin-top:12px;border:3px solid {RISK};border-radius:8px"></div>
<div style="display:flex;flex-direction:column;gap:22px;font-size:30px;padding-top:60px;max-width:520px">
<div><b class="naive">Naive</b>: quickest trip at the speed limits, straight through the runner junction.</div>
<div><b class="risk">Risk-aware</b>: around the block. 27 s longer, penalty down from 416 to 12.</div></div>
</div></div>""")

page("s04b-cost", f"""<div class="s" style="justify-content:center;gap:56px">
<div class="k">Risk-aware planner</div>
<div style="font-size:66px;font-weight:600">cost = planned time + 2 × <span class="risk">predicted penalty</span></div>
<div style="font-size:50px">penalty per second = <b>hazard score</b> × (0.25 + (v / 30 km/h)²)</div>
<div style="display:flex;gap:90px;font-size:28px;color:{MUTED}">
<div style="max-width:560px"><b style="color:{INK}">hazard score</b>: pedestrians and red-light runners from the forecast, made worse by glare, rain or fog</div>
<div style="max-width:440px"><b style="color:{INK}">(v / 30)²</b>: a faster car has less time to react</div>
<div style="max-width:420px"><b style="color:{INK}">0.25</b>: never zero, so crawling through danger is not free</div></div></div>""")

page("s05b-telemetry", f"""<div class="s"><div><h1>Every run, 20 times a second</h1>
<h2>speed, pedals, acceleration, the gap to every road user, any contact</h2></div>
<div style="width:1700px;height:640px;overflow:hidden;border-radius:8px">
<img class="fig" src="{img(IMAGES / 'card-telemetry.png')}" style="width:1700px;margin-top:-90px"></div></div>""")

reqs = ["No collision", "≥ 2 m from pedestrians", "≥ 5 m to what is ahead", "Braking ≤ 3.4 m/s²",
        "Acceleration < 3 m/s²", "No speeding", "No entering on red"]
req_html = "".join(f"<div style='font-size:32px;display:flex;gap:18px'><b style='min-width:28px'>{i}</b>{r}</div>"
                   for i, r in enumerate(reqs, 1))
levels = "".join(f"<div style='display:flex;align-items:center;gap:22px'><div style='width:340px;height:22px;background:#2C313A;border-radius:11px'>"
                 f"<div style='width:{w_}px;height:22px;background:{NAIVE};border-radius:11px'></div></div>"
                 f"<div style='font-size:32px;font-weight:600'>{n}</div></div>"
                 for n, w_ in [("Yield", 110), ("Hard stop", 230), ("Beyond braking", 340)])
page("s05c-v1", f"""<div class="s c"><h1>The Safety Evaluation</h1>
<div class="row" style="gap:120px">
<div style="display:flex;flex-direction:column;gap:18px"><div class="k">7 requirements, in signal temporal logic</div>{req_html}</div>
<div style="display:flex;flex-direction:column;gap:30px"><div class="k">Close calls: how hard the car had to brake</div>{levels}
<div style="font-size:28px;color:{MUTED};max-width:640px;margin-top:20px">It never sees the planner's penalty. It measures only what happened.</div></div>
</div></div>""")

towns = collections.OrderedDict()
for r in csv.DictReader(open(A29 / "routes.csv")):
    scen = r["route"].rsplit("-naive", 1)[0].rsplit("-risk-aware", 1)[0]
    towns.setdefault(scen.split("-")[0], set()).add(scen)
SAME_ROAD = {"town03-market-crowd", "town05-quiet-noon"}
cols = "".join(f"<div style='display:flex;flex-direction:column;gap:14px;flex:1'><div style='font-size:34px;font-weight:700'>{t.title()}</div>"
               + "".join(f"<div style='font-size:29px;padding:14px 18px;background:#1A1D23;border:2px solid #2C313A;border-radius:10px;"
                         f"color:{MUTED if s in SAME_ROAD else INK}'>{s.split('-', 1)[1]}"
                         f"{' <span style=font-size:22px>(same road)</span>' if s in SAME_ROAD else ''}</div>" for s in sorted(ss))
               + "</div>" for t, ss in towns.items())
page("s06a-study", f"""<div class="s"><div><h1>13 scenarios × 12 seeds × 2 drivers = 312 runs</h1>
<h2>Each has a quick road, a detour, and a story the forecast sets up. Driven on USC's Discovery cluster.</h2></div>
<div class="row" style="gap:36px;flex:0 0 auto">{cols}</div>
<div style="font-size:28px;color:{MUTED}">In 11 of 13 the two drivers took different roads: 11 × 12 = 132 paired runs.</div></div>""")

# Results: close calls per run and the trip-time difference, from the locked study.
bar_max = 380
page("s06b-results", f"""<div class="s"><h1>Where the drivers took different roads</h1>
<h2>11 of 13 scenarios · 132 pairs of runs</h2>
<div class="row" style="gap:150px;align-items:flex-end">
<div style="display:flex;flex-direction:column;gap:20px"><div class="k">Close calls per run</div>
<div style="display:flex;gap:70px;align-items:flex-end;margin-top:10px">
<div style="display:flex;flex-direction:column;align-items:center;gap:12px"><div style="font-size:56px;font-weight:700">1.47</div>
<div style="width:190px;height:{bar_max}px;background:{NAIVE}"></div><div style="font-size:30px">Naive</div></div>
<div style="display:flex;flex-direction:column;align-items:center;gap:12px"><div style="font-size:56px;font-weight:700">0.51</div>
<div style="width:190px;height:{bar_max * 0.51 / 1.47:.0f}px;background:{RISK}"></div><div style="font-size:30px">Risk-aware</div></div>
</div></div>
<div style="display:flex;flex-direction:column;gap:20px;width:820px"><div class="k">Trip time, risk-aware minus naive</div>
<div style="font-size:110px;font-weight:700">+8 s</div>
<div style="position:relative;height:130px;margin-top:10px">
<div style="position:absolute;left:0;right:0;top:60px;height:3px;background:#4A505A"></div>
<div style="position:absolute;left:{(0 + 10) / 40 * 820}px;top:10px;height:110px;border-left:3px dashed {MUTED}"></div>
<div style="position:absolute;left:{(-2 + 10) / 40 * 820}px;width:{22 / 40 * 820}px;top:52px;height:18px;background:{RISK};border-radius:9px"></div>
<div style="position:absolute;left:{(8 + 10) / 40 * 820 - 18}px;top:43px;width:36px;height:36px;border-radius:50%;background:{INK}"></div>
<div style="position:absolute;left:{(-2 + 10) / 40 * 820 - 20}px;top:84px;font-size:26px">−2</div>
<div style="position:absolute;left:{(20 + 10) / 40 * 820 - 20}px;top:84px;font-size:26px">+20</div>
<div style="position:absolute;left:{(0 + 10) / 40 * 820 - 8}px;top:-22px;font-size:24px;color:{MUTED}">0</div></div>
<div style="font-size:28px;color:{MUTED}">95% interval includes zero</div></div>
</div></div>""")

# Scatter: predicted penalty (log) vs mean close calls per run, one dot per route, pairs joined.
cc = collections.defaultdict(list)
for r in csv.DictReader(open(A29 / "runs.csv")):
    cc[(r["scenario"], r["mode"])].append(int(r["cc"]))
pts = {}
for r in csv.DictReader(open(A29 / "routes.csv")):
    scen = r["route"][: -len("-" + r["mode"])]
    pts[(scen, r["mode"])] = (float(r["penalty"]), sum(cc[(scen, r["mode"])]) / len(cc[(scen, r["mode"])]))
W, H, L, T = 1200, 640, 90, 20
px = lambda p: L + (math.log10(p) - 0.5) / 2.6 * (W - L - 30)
py = lambda c: T + (1 - c / 3.6) * (H - T - 70)
svg = [f"<line x1='{L}' y1='{py(0)}' x2='{W - 20}' y2='{py(0)}' stroke='#4A505A' stroke-width='2'/>",
       f"<line x1='{L}' y1='{T}' x2='{L}' y2='{py(0)}' stroke='#4A505A' stroke-width='2'/>"]
for v in (10, 100, 1000):
    svg.append(f"<text x='{px(v)}' y='{py(0) + 36}' font-size='24' text-anchor='middle' fill='{MUTED}'>{v}</text>")
for c in (0, 1, 2, 3):
    svg.append(f"<text x='{L - 16}' y='{py(c) + 8}' font-size='24' text-anchor='end' fill='{MUTED}'>{c}</text>")
for scen in sorted({s for s, _ in pts}):
    a, b = pts.get((scen, "naive")), pts.get((scen, "risk-aware"))
    if a and b:
        svg.append(f"<line x1='{px(a[0])}' y1='{py(a[1])}' x2='{px(b[0])}' y2='{py(b[1])}' stroke='#4A505A' stroke-width='3'/>")
for (scen, mode), (p, c) in pts.items():
    svg.append(f"<circle cx='{px(p)}' cy='{py(c)}' r='11' fill='{NAIVE if mode == 'naive' else RISK}'/>")
svg.append(f"<ellipse cx='{px(620)}' cy='{py(0.85)}' rx='150' ry='120' fill='none' stroke='{NAIVE}' stroke-width='3' stroke-dasharray='8 8'/>")
svg.append(f"<text x='{px(620)}' y='{py(0.85) - 134}' font-size='26' font-weight='700' text-anchor='middle' fill='{NAIVE}'>red-light-runner routes</text>")
svg.append(f"<text x='{(L + W) / 2}' y='{H - 4}' font-size='26' text-anchor='middle' fill='{MUTED}'>predicted penalty (log scale)</text>")
page("s07-prediction", f"""<div class="s" style="gap:20px"><h1>Did the planner predict the risk?</h1>
<div class="row" style="gap:70px">
<div style="display:flex;flex-direction:column;gap:6px"><div class="k">close calls per run, mean over 12 seeds</div>
<svg width="{W}" height="{H}" font-family="Inter,Liberation Sans,sans-serif">{''.join(svg)}</svg></div>
<div style="display:flex;flex-direction:column;gap:34px;padding-top:50px;max-width:440px">
<div><div style="font-size:64px;font-weight:700">11 of 12</div><div style="font-size:26px;color:{MUTED}">scenarios: the higher-penalty route had more close calls</div></div>
<div><div style="font-size:64px;font-weight:700">58%</div><div style="font-size:26px;color:{MUTED}">of close calls on the riskiest quarter of each route</div></div>
<div><div style="font-size:64px;font-weight:700">10× → 1.8×</div><div style="font-size:26px;color:{MUTED}">ten times the penalty, only 1.8 times the close calls</div></div>
</div></div></div>""")

lims = [("The hazard weights are placeholders", "right order, wrong size; the runner weight is far too large"),
        ("The time model leaves things out", "yielding to pedestrians, slowing in low visibility: some plans a minute or more short"),
        ("A shared road is not fixed by slowing", "when both drivers used the same road, slowing alone did not help"),
        ("The planner plans once", "before the trip; 12 seeds per scenario")]
lim_html = "".join(f"<div style='display:flex;gap:26px'><b style='font-size:40px;min-width:40px'>{i}</b><div>"
                   f"<div style='font-size:40px;font-weight:600'>{a}</div><div style='font-size:28px;color:{MUTED}'>{b}</div></div></div>"
                   for i, (a, b) in enumerate(lims, 1))
page("s08-limits", f"""<div class="s"><h1>A first step</h1>
<div style="display:flex;flex-direction:column;gap:34px">{lim_html}</div>
<div style="font-size:30px;margin-top:10px"><b>Next:</b> learn the weights from close-call data, and replan as the forecast changes.</div></div>""")

page("s09-end", f"""<div class="s" style="justify-content:center;align-items:center;gap:30px;text-align:center">
<h1 style="font-size:84px">Thanks for watching</h1>
<div style="font-size:32px">Nathan · Illy · Jeslyn · Rachel · Yonsoo · Tomo</div>
<div style="font-size:30px;color:{MUTED};margin-top:30px">github.com/nathanaday/cs513-av-project</div>
<div style="font-size:30px;color:{MUTED}">dataset: otter-usc/otter-library</div></div>""")

# ---- Version 2: slides for the rubric's structure (motivation, problem, approach, results, conclusion). ----
MONO = "font-family:'JetBrains Mono','DejaVu Sans Mono',monospace"
three = lambda items: "".join(
    f"<div style='flex:1;background:#1A1D23;border:2px solid #2C313A;border-radius:14px;padding:30px 32px;display:flex;flex-direction:column;gap:14px'>"
    f"<div style='font-size:36px;font-weight:700'>{a}</div><div style='font-size:27px;color:{MUTED};line-height:1.4'>{b}</div></div>"
    for a, b in items)
page_steps("s01-motivation", f"""<div class="s c"><div class="k">Motivation</div><h1>Risk on the road is uneven, and partly predictable</h1>
<div class="row" style="gap:36px;flex:0 0 auto">{three([("Crowds", "Jaywalkers gather near markets and after events."),
                                                          ("Junctions", "Some intersections have drivers who run the red."),
                                                          ("Light", "Low sun blinds one street but not the next.")])}</div>
<div class="h2" style="font-size:36px;line-height:1.45;margin-top:10px">Route planners minimize <b>time</b>. Safety systems <b>react</b> in the moment.<br>
Can the <span class="risk" style="font-weight:700">route itself</span> be a safety decision, made before the trip?</div></div>""", 2)

row = lambda k, v, h="": (f"<div class='{h}' style='display:flex;gap:30px'><div style='min-width:210px;font-size:30px;font-weight:700'>{k}</div>"
                    f"<div style='font-size:30px;line-height:1.45'>{v}</div></div>")
page_steps("s02-problem", f"""<div class="s c" style="gap:30px"><div class="k">Problem definition</div><h1>Plan on a forecast, judged on what happens</h1>
<div style="display:flex;flex-direction:column;gap:24px">
{row("Given", "a road graph of lanes, an origin and a destination, and a forecast: per lane, the rate per second of pedestrians and red-light runners, plus traffic, weather and time of day", "h2")}
{row("Find", "a route r = (ℓ₁, …, ℓₙ) and a target speed vᵢ ≤ v_limit on each lane", "h3")}
{row("Assumptions", "the planner sees only the rates, never the realized events; one plan, made before departure; the car reacts only within 60 m of sight", "h4")}
{row("Objectives", "arrive quickly <b>and</b> satisfy seven safety requirements φ₁ … φ₇: two goals that conflict", "h5")}
</div></div>""", 5)

reqs2 = [("φ₁", "G (contact → v ≤ 0.5 m/s)", "no collision while moving"), ("φ₂", "G (moving → d_nearest ≥ 2 m)", "gap to any road user"),
         ("φ₃", "G (moving → d_ahead ≥ 5 m)", "gap ahead"), ("φ₄", "G F[0, 0.5 s] (a ≥ −3.4 m/s²)", "no sustained hard braking"),
         ("φ₅", "G F[0, 0.5 s] (a ≤ 3 m/s²)", "no sustained hard acceleration"), ("φ₆", "G (v ≤ v_limit + tolerance)", "no speeding"),
         ("φ₇", "G (red_entry = 0)", "no entry on red")]
req2_html = "".join(f"<div style='display:flex;gap:26px;align-items:baseline'><b style='font-size:30px;min-width:44px'>{a}</b>"
                    f"<span style='font-size:32px;{MONO};min-width:560px'>{b}</span><span style='font-size:26px;color:{MUTED}'>{c}</span></div>"
                    for a, b, c in reqs2)
page_steps("s02-stl", f"""<div class="s c" style="gap:26px"><div class="k">Safety, made precise: signal temporal logic</div>
<div class="row" style="flex:0 0 auto;gap:70px">
<div style="display:flex;flex-direction:column;gap:16px">{req2_html}</div>
<div class="h2" style="display:flex;flex-direction:column;gap:22px;max-width:640px;padding-top:6px">
<div style="font-size:30px;font-weight:700">Robustness</div>
<div style="font-size:34px;{MONO}">ρ(G (x ≥ c)) = min<sub>t</sub> (x(t) − c)</div>
<div style="font-size:28px;line-height:1.45">ρ &gt; 0: the requirement held, with that much room.<br>ρ &lt; 0: it failed, by that much.</div>
<div style="font-size:26px;color:{MUTED};line-height:1.45">G = always, F[0, 0.5 s] = within half a second: a one-tick spike is not a breach. Signals at 20 Hz.</div></div>
</div></div>""", 2)

page("s02-hard", f"""<div class="s c"><div class="k">Why this is hard</div><h1>Three things pull against each other</h1>
<div class="row" style="gap:36px;flex:0 0 auto">{three([("Uncertainty", "The planner acts on probabilities. The pedestrians and runners it meets are a random draw it never sees."),
                                                          ("Conflict", "Every detour or slower lane costs time. Safety is not free, so the trade-off must be priced."),
                                                          ("Closed loop", "A plan is only judged by driving it in a full simulator, with traffic and a reactive driver, many times.")])}</div></div>""")

page("s04b-cost", f"""<div class="s" style="gap:40px"><div class="k">Risk-aware planner</div>
<div style="font-size:58px;font-weight:600">cost(r, v) = planned time + 2 × <span class="risk">predicted penalty</span></div>
<div style="font-size:44px">penalty = Σᵢ <b>hazard</b>(ℓᵢ) × (0.25 + (vᵢ / 30 km/h)²) × timeᵢ</div>
<div style="display:flex;gap:70px;font-size:27px;color:{MUTED};line-height:1.4">
<div style="max-width:520px"><b style="color:{INK}">hazard</b>: forecast rates weighted by severity, raised by glare, rain or fog</div>
<div style="max-width:520px"><b style="color:{INK}">(v / 30)²</b>: stopping distance grows with the square of speed; <b style="color:{INK}">0.25</b>: never free</div>
<div style="max-width:520px"><b style="color:{INK}">planned time</b>: traffic, waits at lights, bends, starts and stops, fit to CARLA drives</div></div>
<div style="font-size:34px;background:#1A1D23;border:2px solid #2C313A;border-radius:14px;padding:26px 32px">
<b>Search:</b> Dijkstra's algorithm over (lane, speed) choices: the exact least-cost plan, for the model.</div></div>""")

levels2 = "".join(f"<div style='display:flex;align-items:center;gap:22px'><div style='width:300px;height:22px;background:#2C313A;border-radius:11px'>"
                  f"<div style='width:{w_}px;height:22px;background:{NAIVE};border-radius:11px'></div></div>"
                  f"<div style='font-size:30px;font-weight:600'>{n}</div></div>"
                  for n, w_ in [("Yield", 100), ("Hard stop", 200), ("Beyond braking", 300)])
page_steps("s05c-safety", f"""<div class="s c"><div class="k">Safety Evaluation</div><h1>The model predicts. The requirements judge.</h1>
<div class="row" style="flex:0 0 auto;gap:100px">
<div style="display:flex;flex-direction:column;gap:22px;max-width:760px">
<div style="font-size:32px;font-weight:700">Robustness of φ₁ … φ₇ on every run</div>
<div style="font-size:28px;color:{MUTED};line-height:1.45">computed from the recorded signals, never from the planner's penalty</div></div>
<div class="h2" style="display:flex;flex-direction:column;gap:26px"><div style="font-size:32px;font-weight:700">Close calls: how hard the car had to brake</div>{levels2}</div>
</div></div>""", 2)

pct_bar = lambda label, a, b: (
    f"<div style='display:flex;flex-direction:column;gap:12px'><div style='font-size:28px;font-weight:600'>{label}</div>"
    + "".join(f"<div style='display:flex;align-items:center;gap:18px'><div style='width:150px;font-size:24px;color:{MUTED}'>{n}</div>"
              f"<div style='width:{v * 6.2:.0f}px;height:44px;background:{c}'></div><div style='font-size:34px;font-weight:700'>{v}%</div></div>"
              for n, v, c in [("Naive", a, NAIVE), ("Risk-aware", b, RISK)]) + "</div>")
page("s06b-safety", f"""<div class="s"><div><h1>Safer where the routes differ</h1>
<h2>11 of 13 scenarios · 132 paired runs</h2></div>
<div class="row" style="gap:130px;align-items:flex-start">
<div style="display:flex;flex-direction:column;gap:18px"><div class="k">Close calls per run</div>
<div style="display:flex;gap:60px;align-items:flex-end;margin-top:10px">
<div style="display:flex;flex-direction:column;align-items:center;gap:10px"><div style="font-size:54px;font-weight:700">1.47</div>
<div style="width:170px;height:360px;background:{NAIVE}"></div><div style="font-size:28px">Naive</div></div>
<div style="display:flex;flex-direction:column;align-items:center;gap:10px"><div style="font-size:54px;font-weight:700">0.51</div>
<div style="width:170px;height:{360 * 0.51 / 1.47:.0f}px;background:{RISK}"></div><div style="font-size:28px">Risk-aware</div></div></div></div>
<div style="display:flex;flex-direction:column;gap:40px;padding-top:30px"><div class="k">STL requirements, share of runs where they held</div>
{pct_bar("All seven, φ₁ … φ₇", 34, 67)}{pct_bar("2 m gap to road users, φ₂", 83, 95)}
<div style="font-size:28px;color:{MUTED}">Collisions: 3 naive, 1 risk-aware</div></div>
</div></div>""")

page("s06c-time", f"""<div class="s" style="justify-content:center;gap:30px"><div class="k">The cost in time · same 132 pairs</div>
<div style="font-size:150px;font-weight:700">+8 s</div><div style="font-size:34px;color:{MUTED}">risk-aware minus naive trip time, on average</div>
<div style="position:relative;height:150px;width:1300px;margin-top:30px">
<div style="position:absolute;left:0;right:0;top:70px;height:4px;background:#4A505A"></div>
<div style="position:absolute;left:{10 / 40 * 1300}px;top:10px;height:130px;border-left:4px dashed {MUTED}"></div>
<div style="position:absolute;left:{8 / 40 * 1300}px;width:{22 / 40 * 1300}px;top:60px;height:24px;background:{RISK};border-radius:12px"></div>
<div style="position:absolute;left:{18 / 40 * 1300 - 24}px;top:48px;width:48px;height:48px;border-radius:50%;background:{INK}"></div>
<div style="position:absolute;left:{8 / 40 * 1300 - 22}px;top:104px;font-size:30px">−2 s</div>
<div style="position:absolute;left:{30 / 40 * 1300 - 30}px;top:104px;font-size:30px">+20 s</div>
<div style="position:absolute;left:{10 / 40 * 1300 - 10}px;top:-30px;font-size:28px;color:{MUTED}">0</div></div>
<div style="font-size:32px">The 95% interval includes zero.</div></div>""")

page_steps("s08-challenge", f"""<div class="s c" style="gap:30px"><div class="k">Challenges and conclusion</div>
<div class="row" style="flex:0 0 auto;gap:70px">
<div style="flex:1.15;display:flex;flex-direction:column;gap:16px"><div style="font-size:34px;font-weight:700">Hardest challenge: the time model</div>
<div style="font-size:27px;line-height:1.45">It misses yielding and low visibility: pedestrians cost the quick town10 roads 30–80 s a run that the plan never counted.</div>
<div class="h2" style="font-size:27px;line-height:1.45;color:{WARN}">Counted, naive would take the safer road in 4 of 5 town10 scenarios: part of the contrast there is this gap.</div>
<div class="h3" style="display:flex;flex-direction:column;gap:10px;margin-top:8px"><div style="font-size:30px;font-weight:700">Limitations</div>
<div style="font-size:26px;line-height:1.45">· Penalty weights set by hand to fit the scenarios, not measured<br>· Slowing on risky lanes without changing roads: no clear effect<br>
<span style="color:{MUTED}">· Time constants refit at 50 km/h change three routes: a sensitivity check</span></div></div></div>
<div class="h4" style="flex:1;display:flex;flex-direction:column;gap:16px"><div style="font-size:34px;font-weight:700">Contributions</div>
<div style="font-size:27px;line-height:1.5">· A pipeline that plans on hazard forecasts<br>· A risk-aware planner over lanes and speeds together<br>· A paired, STL-evaluated study of 312 CARLA runs</div></div>
</div>
<div class="h4" style="font-size:32px;background:#1A1D23;border:2px solid #2C313A;border-radius:14px;padding:24px 32px"><b>Takeaway:</b> a forecast lets a car choose a safer route before it leaves, often for only a few seconds more. The penalty ranks risk well, but is not yet calibrated.</div>
</div>""", 4)

page("s03-novel", f"""<div class="s c" style="gap:40px"><div class="k">What is new</div><h1>Three pieces, put together</h1>
<div class="row" style="gap:36px;flex:0 0 auto">{three([("Plan on a forecast", "Route planners minimize time. Ours plans on a probabilistic forecast of who will be on each lane."),
                                                          ("Lanes and speeds together", "One exact search chooses the road and the speed on every lane, against one cost."),
                                                          ("Judge it formally", "Every plan is driven in CARLA and judged by STL requirements, paired on the same roll of hazards.")])}</div></div>""")

drv = lambda color, name, rule, how: (
    f"<div style='flex:1;background:#1A1D23;border:2px solid #2C313A;border-top:8px solid {color};border-radius:14px;padding:36px 40px;"
    f"display:flex;flex-direction:column;gap:18px'><div style='font-size:46px;font-weight:700;color:{color}'>{name}</div>"
    f"<div style='font-size:36px;line-height:1.35'>{rule}</div><div style='font-size:28px;color:{MUTED};line-height:1.4'>{how}</div></div>")
page("s04-drivers", f"""<div class="s c" style="gap:40px"><div class="k">The planner's two modes = our two drivers</div>
<div class="row" style="gap:44px;flex:0 0 auto">
{drv(NAIVE, "Naive", "minimize planned time", "the quickest trip, at the speed limits")}
{drv(RISK, "Risk-aware", "minimize planned time + 2 × predicted penalty", "may take a detour, or slow down on risky lanes")}
</div></div>""")
