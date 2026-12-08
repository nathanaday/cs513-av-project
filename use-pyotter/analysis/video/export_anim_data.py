"""Export the data the manim scenes draw, as one JSON file.

    PYTHONPATH=<repo> uv run python export_anim_data.py LIBRARY_V1 FORECAST_DIR ISSUE29_OUT OUT.json SPAWNS

LIBRARY_V1 holds routes/ and telemetry/ (the study's library), FORECAST_DIR the town01-night-runners forecast,
SPAWNS the town01-night-runners-seed1 spawns file (from the otter-library dataset).
"""
import csv
import collections
import glob
import gzip
import json
import sys

from pyotter.core.utilities.stl import signal, eventually

LIB, FORECASTS, A29, OUT, SPAWNS = sys.argv[1:6]


def jload(path):
    with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as f:
        return json.load(f)


data = {}

# 1. Robustness of the braking requirement, G F[0,0.5] (a >= -3.4), on the two evening runs, by pyotter's STL code.
inner = eventually(signal("a") >= -3.4, 0.0, 0.5)
rob = {}
for mode in ("naive", "risk-aware"):
    folder = glob.glob(f"{LIB}/telemetry/town03-evening-sun-seed3-{mode}.*")[0]
    s = jload(glob.glob(f"{folder}/*-telemetry.json.gz")[0])["signals"]
    t, a = s["time_s"], [float(x) for x in s["acceleration_mps2"]]
    margin = inner.robustness({"time_s": t, "a": a})
    i = min(range(len(t)), key=lambda k: margin[k])
    step = 2  # 10 Hz is plenty to draw
    rob[mode] = {"t": t[::step], "a": a[::step], "sustained": [m - 3.4 for m in margin[::step]],
                 "rho": margin[i], "t_worst": t[i], "a_worst": margin[i] - 3.4}
data["robustness"] = rob

# 2. Town01 lanes, the runner junction, and the two night-runners routes.
forecast = jload(glob.glob(f"{FORECASTS}/town01-night-runners.*.json.gz")[0])
lanes, runner, ped, full = {}, [], {}, {}
for sid, seg in forecast["segments"].items():
    pts = [(p["x"], p["y"]) for p in seg["centerline"]]
    full[sid] = pts
    lanes[sid] = pts[:: max(1, len(pts) // 12)] + [pts[-1]]
    ped[sid] = sum(h["probability"] for h in seg["hazard_probabilities"] if h["hazard_id"] == "pedestrian")
    rate = sum(h["probability"] for h in seg["hazard_probabilities"] if h["hazard_id"] == "red_light_runner")
    if rate > 0:
        runner.append((rate, sid))
hot = max(runner)[1]
data["town01"] = {"lanes": lanes, "ped_rate": ped, "hot": [sid for r, sid in runner if r > 0.5 * max(runner)[0]], "hot_center": lanes[hot][len(lanes[hot]) // 2]}
for mode in ("naive", "risk-aware"):
    route = jload(glob.glob(f"{LIB}/routes/town01-night-runners-{mode}.*.json.gz")[0])
    data["town01"][mode] = [{"segment": st["segment_id"], "speed": st["target_speed_kmh"], "penalty": st["predicted_penalty"]}
                            for st in route["steps"]]



def at_offset(pts, d):
    """The point d metres along a polyline."""
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        if d <= L and L > 0:
            return (x0 + (x1 - x0) * d / L, y0 + (y1 - y0) * d / L)
        d -= L
    return pts[-1]


# 2b. What seed 1 rolled from that forecast: each hazard event, where and when.
spawns = jload(SPAWNS)
data["roll"] = {"seed": spawns["seed"], "duration_s": spawns["duration_s"],
                "events": [{"hazard": e["hazard_id"], "t": e["start_s"],
                            "xy": at_offset(full[e["position"]["segment_id"]], e["position"]["offset_m"])}
                           for e in spawns["events"] if e["position"]["segment_id"] in full]}

# 3. Scatter: predicted penalty vs mean close calls per run, per route.
cc = collections.defaultdict(list)
for r in csv.DictReader(open(f"{A29}/runs.csv")):
    cc[(r["scenario"], r["mode"])].append(int(r["cc"]))
pts = []
for r in csv.DictReader(open(f"{A29}/routes.csv")):
    scen = r["route"][: -len("-" + r["mode"])]
    v = cc[(scen, r["mode"])]
    pts.append({"scenario": scen, "mode": r["mode"], "penalty": float(r["penalty"]),
                "runner": float(r["penalty_runner"]) > 0.5 * float(r["penalty"]), "cc": sum(v) / len(v)})
data["scatter"] = pts

# 4. Braking robustness (m/s^2) for the paired runs where the two drivers took different roads.
SAME_ROADS = {"town03-market-crowd", "town05-quiet-noon"}
runs = collections.defaultdict(dict)
for r in csv.DictReader(open(f"{A29}/runs.csv")):
    if r["scenario"] not in SAME_ROADS:
        runs[(r["scenario"], r["seed"])][r["mode"]] = float(r["margin_braking_comfort"]) * 3.4
data["braking_pairs"] = [(v["naive"], v["risk-aware"]) for v in runs.values() if len(v) == 2]

# 5. The fleet: every run of the study, its path at 1 Hz and its close calls, for the all-runs animation.
fleet = collections.defaultdict(list)
for r in csv.DictReader(open(f"{A29}/runs.csv")):
    folder = glob.glob(f"{LIB}/telemetry/{r['scenario']}-seed{r['seed']}-{r['mode']}.*")[0]
    sig = jload(f"{folder}/{r['run']}-telemetry.json.gz")["signals"]
    step = max(1, round(1.0 / (sig["time_s"][1] - sig["time_s"][0])))
    path = [(round(t, 2), round(x, 1), round(y, 1)) for t, x, y in
            list(zip(sig["time_s"], sig["x"], sig["y"]))[::step]]
    calls = [(float(c.split(":")[0]), c.split(":")[2]) for c in r["cc_times"].split()]
    fleet[r["scenario"]].append({"mode": r["mode"], "seed": int(r["seed"]), "path": path, "calls": calls})
data["fleet"] = {"same_roads": sorted(SAME_ROADS), "scenarios": dict(sorted(fleet.items()))}

json.dump(data, open(OUT, "w"))
print("wrote", OUT, {k: len(v) for k, v in data.items()}, "rho", {m: round(v["rho"], 3) for m, v in rob.items()})
