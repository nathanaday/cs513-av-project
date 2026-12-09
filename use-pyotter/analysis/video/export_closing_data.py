"""Export the study data the closing animation draws, as one gzipped JSON file.

    uv run --project use-pyotter python export_closing_data.py LIBRARY_V1 TELEMETRY_V1

LIBRARY_V1 holds forecasts/ and routes/. TELEMETRY_V1 holds telemetry/ with every evaluation, and the
telemetry of the drives named below. The output is closing-data.json.gz next to this file.
"""
import glob
import gzip
import json
import math
import statistics
import sys
from pathlib import Path

import yaml

LIBRARY = Path(sys.argv[1])
TELEMETRY = Path(sys.argv[2]) / "telemetry"
HERE = Path(__file__).resolve().parent
OUT = HERE / "closing-data.json.gz"
STUDY = HERE.parent.parent / "study.yaml"

MODES = ("naive", "risk-aware")
# Scenarios the study drove twice, hours apart on different machines. The first is drawn.
REPEATED = ("town01-jaywalk-street-seed1-naive", "town01-jaywalk-street-seed1-risk-aware",
            "town01-jaywalk-street-seed10-naive", "town01-night-runners-seed1-naive")
# A drive that turns into a low sun, and the stretch of it where its sight shrinks.
SIGHT_DRIVE = "town03-evening-sun-seed3-naive"
SIGHT_FORECAST = "town03-evening-sun"
SIGHT_WINDOW_S = (103.0, 121.0)
SIGHT_MARGIN_M = 95.0
# One drive of each condition, for the sight range the driver had in it.
CONDITIONS = (("Clear day", "town03-rain-tips-seed3-naive"), ("Clear night", "town10-night-jaywalkers-seed1-naive"),
              ("Night with rain and fog", "town10-night-jaywalkers-low-vis-seed1-naive"),
              ("Facing a low sun", "town03-evening-sun-seed3-naive"))
# The scenario where both drivers were given one road and only the speeds differ.
SPEED_ONLY = "town03-market-crowd"


def read_json(path):
    path = str(path)
    with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as file:
        return json.load(file)


def paths(pattern):
    matches = sorted(glob.glob(str(pattern)))
    if not matches:
        raise FileNotFoundError(pattern)
    return matches


def rounded(values, digits=2):
    return [round(float(value), digits) for value in values]


def telemetry_of(name):
    return [read_json(path) for path in paths(TELEMETRY / f"{name}.*" / "*-telemetry.json.gz")]


def evaluation_of(name):
    """The study's evaluation of a scenario: the latest one that grades close calls."""
    graded = [row for row in map(read_json, paths(TELEMETRY / f"{name}.*" / "*-evaluation.json")) if "close_calls" in row]
    return graded[-1]


def close_calls(evaluation):
    return sum(1 for call in evaluation["close_calls"] if not call["false_alarm"])


def route_of(name, mode):
    return read_json(paths(LIBRARY / "routes" / f"{name}-{mode}.*.json.gz")[-1])


def export_repeat():
    pairs = []
    for name in REPEATED:
        first, second = telemetry_of(name)
        a, b = first["signals"], second["signals"]
        count = min(len(a["time_s"]), len(b["time_s"]))
        apart = [math.hypot(a["x"][i] - b["x"][i], a["y"][i] - b["y"][i]) for i in range(count)]
        pairs.append({"name": name, "arrived_s": [round(a["time_s"][-1], 2), round(b["time_s"][-1], 2)],
                      "hosts": [first["provenance"]["host"], second["provenance"]["host"]],
                      "median_apart_m": round(statistics.median(apart), 2), "most_apart_m": round(max(apart), 2)})
    drawn = []
    for run in telemetry_of(REPEATED[0]):
        signals = run["signals"]
        drawn.append({"time_s": rounded(signals["time_s"][::2]), "speed_kmh": rounded([v * 3.6 for v in signals["speed_mps"][::2]], 1)})
    return {"name": REPEATED[0], "runs": drawn, "pairs": pairs}


def export_sight():
    run = telemetry_of(SIGHT_DRIVE)[-1]
    signals = run["signals"]
    start_s, end_s = SIGHT_WINDOW_S
    keep = [i for i, t in enumerate(signals["time_s"]) if start_s <= t <= end_s]
    car = {key: rounded([signals[key][i] for i in keep]) for key in ("time_s", "x", "y", "yaw_deg", "detection_range_m")}
    car["speed_kmh"] = rounded([signals["speed_mps"][i] * 3.6 for i in keep], 1)
    low_x, high_x = min(car["x"]) - SIGHT_MARGIN_M, max(car["x"]) + SIGHT_MARGIN_M
    low_y, high_y = min(car["y"]) - SIGHT_MARGIN_M, max(car["y"]) + SIGHT_MARGIN_M
    forecast = read_json(paths(LIBRARY / "forecasts" / f"{SIGHT_FORECAST}.*.json.gz")[-1])
    lanes = []
    for segment in forecast["segments"].values():
        points = [[round(p["x"], 2), round(p["y"], 2)] for p in segment["centerline"]]
        if any(low_x <= x <= high_x and low_y <= y <= high_y for x, y in points):
            lanes.append(points)
    users = []
    for user in run["road_users"]:
        rows = [(t, x, y) for t, x, y in zip(user["time_s"], user["x"], user["y"])
                if start_s - 1 <= t <= end_s + 1 and low_x <= x <= high_x and low_y <= y <= high_y]
        if len(rows) > 1:
            users.append({"kind": user["kind"], "t": rounded([r[0] for r in rows]), "x": rounded([r[1] for r in rows]),
                          "y": rounded([r[2] for r in rows])})
    driver = run["driver"]
    return {"name": SIGHT_DRIVE, "car": car, "lanes": lanes, "users": users, "time_of_day_h": forecast["time_of_day_h"],
            "sun_glare": round(run["conditions"]["sun_glare"], 3),
            "model": {"range_m": driver["detection_range_m"], "least_m": driver["min_detection_range_m"]}}


def export_conditions():
    rows = []
    for label, name in CONDITIONS:
        ranges = telemetry_of(name)[-1]["signals"]["detection_range_m"]
        rows.append({"label": label, "drive": name, "range_m": round(min(ranges), 1)})
    return rows


def export_runs():
    names = sorted(Path(path).name.split(".")[0] for path in glob.glob(str(LIBRARY / "forecasts" / "*.json.gz")))
    study = yaml.safe_load(STUDY.read_text())
    scenarios = []
    for name in names:
        roads = [[step["segment_id"] for step in route_of(name, mode)["steps"]] for mode in MODES]
        seeds = []
        for seed in study["seeds"]:
            row = {"seed": seed}
            for mode in MODES:
                graded = evaluation_of(f"{name}-seed{seed}-{mode}")
                row[mode] = {"satisfied": graded["satisfied"], "close_calls": close_calls(graded),
                             "collisions": graded["collisions"], "duration_s": round(graded["duration_s"], 2)}
            seeds.append(row)
        scenarios.append({"name": name, "same_road": roads[0] == roads[1], "seeds": seeds})
    paired = [row for scenario in scenarios if not scenario["same_road"] for row in scenario["seeds"]]
    extra = [row["risk-aware"]["duration_s"] - row["naive"]["duration_s"] for row in paired]
    summary = {"runs": sum(len(s["seeds"]) for s in scenarios) * len(MODES), "scenarios": len(scenarios), "pairs": len(paired),
               "scenarios_paired": sum(1 for s in scenarios if not s["same_road"]), "extra_s": round(statistics.mean(extra), 2)}
    for mode in MODES:
        summary[mode] = {"close_calls": round(statistics.mean(row[mode]["close_calls"] for row in paired), 3),
                         "satisfied": round(statistics.mean(row[mode]["satisfied"] for row in paired), 4)}
    return {"scenarios": scenarios, "summary": summary,
            "planner": {"risk_scale": study["planner"]["risk_scale"], "hazard_weights": study["planner"]["hazard_weights"]}}


def export_speed_only(runs):
    scenario = next(s for s in runs["scenarios"] if s["name"] == SPEED_ONLY)
    if not scenario["same_road"]:
        raise ValueError(f"{SPEED_ONLY} no longer gives both drivers one road")
    steps = {}
    for mode in MODES:
        steps[mode] = [{"length_m": round(step["end_offset_m"] - step["start_offset_m"], 2), "speed_kmh": step["target_speed_kmh"]}
                       for step in route_of(SPEED_ONLY, mode)["steps"]]
    rows = scenario["seeds"]
    return {"name": SPEED_ONLY, "steps": steps,
            "close_calls": {mode: [row[mode]["close_calls"] for row in rows] for mode in MODES},
            "mean_close_calls": {mode: round(statistics.mean(row[mode]["close_calls"] for row in rows), 2) for mode in MODES},
            "extra_s": round(statistics.mean(row["risk-aware"]["duration_s"] - row["naive"]["duration_s"] for row in rows), 1)}


runs = export_runs()
data = {"repeat": export_repeat(), "sight": export_sight(), "conditions": export_conditions(), "runs": runs,
        "speed_only": export_speed_only(runs)}
with gzip.open(OUT, "wt") as file:
    json.dump(data, file, separators=(",", ":"))
print("wrote", OUT, f"{OUT.stat().st_size / 1024:.0f} KB")
print(" summary", data["runs"]["summary"])
print(" planner", data["runs"]["planner"])
for pair in data["repeat"]["pairs"]:
    print(" repeat", pair)
print(" conditions", data["conditions"])
print(" speed only", {key: data["speed_only"][key] for key in ("close_calls", "mean_close_calls", "extra_s")})
print(" sight", len(data["sight"]["lanes"]), "lanes", len(data["sight"]["users"]), "road users", data["sight"]["model"], data["sight"]["sun_glare"])
