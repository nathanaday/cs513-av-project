"""Export the study data the intro animation draws, as one gzipped JSON file.

    PYTHONPATH=<repo> uv run --project use-pyotter python export_intro_data.py LIBRARY_V1 [TELEMETRY_DIR]

LIBRARY_V1 holds forecasts/, routes/, spawns/ and telemetry/ (the study's library). TELEMETRY_DIR
overrides where the telemetry is read from. The output is intro-data.json.gz next to this file.
"""
import glob
import gzip
import json
import math
import sys
from pathlib import Path

from pyotter.core.utilities.config import CONFIG
from pyotter.core.models.world_road_graph import WorldRoadGraph
from pyotter.core.utilities.stl import eventually, signal
from pyotter.core.utilities.sun import expected_visibility_loss, sun_position
from pyotter.modules.driver.driver import Driver
from pyotter.modules.driver.models.driving_scenario_telemetry import DrivingScenarioTelemetry

LIBRARY = Path(sys.argv[1])
TELEMETRY = Path(sys.argv[2]) if len(sys.argv) > 2 else LIBRARY / "telemetry"
OUT = Path(__file__).resolve().parent / "intro-data.json.gz"

FORECAST = "town10-morning-sun"
ROLL_SEEDS = (1, 2, 3)
# The drive the safety scenes evaluate. It keeps all seven requirements, and its closest
# pass is 2.30 m, the figure the narration uses.
DRIVE = "town03-bad-junctions-seed4-naive"
DRIVE_FORECAST = "town03-bad-junctions"
DRIVE_ROUTE = "town03-bad-junctions-naive"
# Excerpts of two other drives, each breaking one requirement.
MOVING_CONTACT = "town03-evening-sun-seed9-naive"
SUSTAINED_BRAKING = "town05-quiet-noon-seed9-naive"
REPLAY_WINDOW_S = (104.0, 127.0)
REPLAY_RADIUS_M = 45.0
LANE_MARGIN_M = 70.0


def read_json(path):
    path = str(path)
    with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as file:
        return json.load(file)


def one(pattern):
    matches = sorted(glob.glob(str(pattern)))
    if not matches:
        raise FileNotFoundError(pattern)
    return matches[0]


def rounded(values, digits=3):
    return [round(float(value), digits) for value in values]


def rate(segment, hazard_id):
    return sum(h["probability"] for h in segment["hazard_probabilities"] if h["hazard_id"] == hazard_id)


def centerline(segment):
    return [[round(p["x"], 2), round(p["y"], 2)] for p in segment["centerline"]]


def point_at(points, offset_m):
    """The point `offset_m` along a polyline."""
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        if length > 0 and offset_m <= length:
            share = offset_m / length
            return [round(x0 + (x1 - x0) * share, 2), round(y0 + (y1 - y0) * share, 2)]
        offset_m -= length
    return list(points[-1])


def export_forecast():
    path = one(LIBRARY / "forecasts" / f"{FORECAST}.*.json.gz")
    forecast = read_json(path)
    segments = forecast["segments"]
    visibility_loss = expected_visibility_loss(WorldRoadGraph.load(path))
    altitude_deg, azimuth_deg = sun_position(forecast["time_of_day_h"])
    lanes = {}
    for segment_id, segment in segments.items():
        lanes[segment_id] = {
            "points": centerline(segment),
            "junction": segment["junction_id"],
            "length_m": round(segment["length_m"], 2),
            "pedestrian_per_s": rate(segment, "pedestrian"),
            "runner_per_s": rate(segment, "red_light_runner"),
            "visibility_loss": round(visibility_loss[segment_id], 4),
        }
    junctions = {}
    for junction_id, junction in forecast["junctions"].items():
        runner_per_s = sum(lane["runner_per_s"] for lane in lanes.values() if str(lane["junction"]) == junction_id)
        junctions[junction_id] = {"x": round(junction["x"], 2), "y": round(junction["y"], 2),
                                  "runner_per_s": round(runner_per_s, 5)}
    routes = {}
    for mode in ("naive", "risk-aware"):
        route = read_json(one(LIBRARY / "routes" / f"{FORECAST}-{mode}.*.json.gz"))
        routes[mode] = [{"segment": step["segment_id"], "speed_kmh": step["target_speed_kmh"],
                         "start_m": round(step["start_offset_m"], 2), "end_m": round(step["end_offset_m"], 2)}
                        for step in route["steps"]]
    rolls = []
    for seed in ROLL_SEEDS:
        spawns = read_json(one(LIBRARY / "spawns" / f"{FORECAST}-seed{seed}.*.json.gz"))
        events = []
        for event in spawns["events"]:
            position = event["position"]
            xy = point_at(lanes[position["segment_id"]]["points"], position["offset_m"])
            events.append({"hazard": event["hazard_id"], "t": round(event["start_s"], 2), "xy": xy})
        rolls.append({"seed": seed, "events": events})
    return {"name": FORECAST, "map": forecast["map_name"], "time_of_day_h": forecast["time_of_day_h"],
            "conditions": forecast["conditions"], "sun": {"altitude_deg": round(altitude_deg, 2), "azimuth_deg": round(azimuth_deg, 2)},
            "lanes": lanes, "junctions": junctions, "routes": routes, "rolls": rolls}


def load_run(name):
    folder = one(TELEMETRY / f"{name}.*")
    telemetry = DrivingScenarioTelemetry.load(one(Path(folder) / "*-telemetry.json.gz"))
    stored = read_json(one(Path(folder) / "*-evaluation.json"))
    return telemetry, stored


def requirement_rows(telemetry, stored):
    """The stored evaluation of a run, checked against a fresh evaluation by pyotter."""
    fresh = Driver.evaluate(telemetry)
    rows = []
    for result, kept in zip(fresh.requirements, stored["requirements"]):
        if result.name != kept["name"] or abs(result.robustness - kept["robustness"]) > 1e-6:
            raise ValueError(f"{telemetry.scenario_name}: {result.name} no longer matches its stored evaluation")
        rows.append({key: kept[key] for key in
                     ("name", "formula", "unit", "limit", "robustness", "satisfied", "worst_time_s", "worst_value")})
    return rows


def sustained(trace, safety):
    """What each acceleration limit compares against: the best value in the next `sustained_s`."""
    window_s = CONFIG.driver.evaluation.sustained_s
    acceleration = signal("acceleration_mps2")
    braking = eventually(acceleration >= -safety.comfort_deceleration_mps2, 0.0, window_s).robustness(trace)
    speeding_up = eventually(acceleration <= safety.max_acceleration_mps2, 0.0, window_s).robustness(trace)
    return ([margin - safety.comfort_deceleration_mps2 for margin in braking],
            [safety.max_acceleration_mps2 - margin for margin in speeding_up])


def signal_entries(telemetry, forecast, route):
    """When the car entered each junction lane of its route that a traffic light controls."""
    lit = set(forecast["signal_lanes"])
    progress = telemetry.signals["progress_m"]
    times = telemetry.signals["time_s"]
    entries = []
    driven = 0.0
    for step in route["steps"]:
        if step["segment_id"] in lit:
            index = next((i for i, value in enumerate(progress) if value >= driven), None)
            if index is not None:
                entries.append(round(times[index], 2))
        driven += step["end_offset_m"] - step["start_offset_m"]
    return entries


def nearby_lanes(forecast, xs, ys):
    low_x, high_x = min(xs) - LANE_MARGIN_M, max(xs) + LANE_MARGIN_M
    low_y, high_y = min(ys) - LANE_MARGIN_M, max(ys) + LANE_MARGIN_M
    lanes = []
    for segment in forecast["segments"].values():
        points = centerline(segment)
        if any(low_x <= x <= high_x and low_y <= y <= high_y for x, y in points):
            lanes.append({"points": points, "junction": segment["junction_id"] is not None})
    return lanes


def replay_users(telemetry):
    """The road users that came near the car in the replay window, at the telemetry's own rate."""
    start_s, end_s = REPLAY_WINDOW_S
    times = telemetry.signals["time_s"]
    car = {round(t, 2): (x, y) for t, x, y in zip(times, telemetry.signals["x"], telemetry.signals["y"])}
    users = []
    for user in telemetry.to_dict()["road_users"]:
        rows = [(t, x, y, yaw) for t, x, y, yaw in zip(user["time_s"], user["x"], user["y"], user["yaw_deg"])
                if start_s <= t <= end_s]
        near = any(math.hypot(x - car[round(t, 2)][0], y - car[round(t, 2)][1]) <= REPLAY_RADIUS_M
                   for t, x, y, _ in rows if round(t, 2) in car)
        if not near:
            continue
        users.append({"kind": user["kind"], "t": rounded([r[0] for r in rows], 2), "x": rounded([r[1] for r in rows], 2),
                      "y": rounded([r[2] for r in rows], 2), "yaw": rounded([r[3] for r in rows], 1),
                      "half_length_m": user["detail"].get("half_length_m"), "half_width_m": user["detail"].get("half_width_m")})
    return users


def export_drive():
    telemetry, stored = load_run(DRIVE)
    trace = Driver.trace(telemetry)
    safety = telemetry.driver.safety
    held_braking, held_speeding_up = sustained(trace, safety)
    raw = telemetry.signals
    forecast = read_json(one(LIBRARY / "forecasts" / f"{DRIVE_FORECAST}.*.json.gz"))
    route = read_json(one(LIBRARY / "routes" / f"{DRIVE_ROUTE}.*.json.gz"))
    signals = {
        "time_s": rounded(raw["time_s"], 2),
        "x": rounded(raw["x"], 2), "y": rounded(raw["y"], 2), "yaw_deg": rounded(raw["yaw_deg"], 1),
        "speed_mps": rounded(raw["speed_mps"]),
        "speed_limit_mps": rounded(raw["speed_limit_mps"]),
        "acceleration_mps2": rounded(raw["acceleration_mps2"]),
        "held_braking_mps2": rounded(held_braking),
        "held_speeding_up_mps2": rounded(held_speeding_up),
        "gap_m": rounded(trace["gap_m"]), "gap_ahead_m": rounded(trace["gap_ahead_m"]),
        "raw_gap_m": rounded([min(value, CONFIG.driver.evaluation.gap_cap_m) for value in raw["gap_m"]]),
        "collision": [int(value >= 0.5) for value in raw["collision"]],
        "red_entry": [int(value >= 0.5) for value in raw["red_entry"]],
    }
    return {
        "name": DRIVE, "map": telemetry.to_dict()["map_name"], "duration_s": round(telemetry.duration_s, 2),
        "distance_m": round(telemetry.distance_m, 1), "signals": signals,
        "requirements": requirement_rows(telemetry, stored),
        "safety": {"min_gap_m": safety.min_gap_m, "min_gap_ahead_m": safety.min_gap_ahead_m,
                   "comfort_deceleration_mps2": safety.comfort_deceleration_mps2,
                   "max_acceleration_mps2": safety.max_acceleration_mps2,
                   "speed_tolerance_kmh": safety.speed_tolerance_kmh,
                   "sustained_s": CONFIG.driver.evaluation.sustained_s,
                   "least_impact_speed_mps": CONFIG.driver.evaluation.least_impact_speed_mps,
                   "moving_above_mps": CONFIG.driver.evaluation.moving_above_mps},
        "signal_entries_s": signal_entries(telemetry, forecast, route),
        "lanes": nearby_lanes(forecast, raw["x"], raw["y"]),
        "users": replay_users(telemetry),
    }


def export_excerpt(name, requirement, before_s, after_s):
    """The signals of another drive around the moment it broke one requirement."""
    telemetry, stored = load_run(name)
    row = next(r for r in requirement_rows(telemetry, stored) if r["name"] == requirement)
    trace = Driver.trace(telemetry)
    held_braking, _ = sustained(trace, telemetry.driver.safety)
    times = trace["time_s"]
    if requirement == "no_collision":
        moving = CONFIG.driver.evaluation.least_impact_speed_mps
        center = next(t for t, hit, speed in zip(times, trace["collision"], trace["speed_mps"]) if hit >= 0.5 and speed > moving)
    else:
        center = row["worst_time_s"]
    keep = [i for i, t in enumerate(times) if center - before_s <= t <= center + after_s]
    return {
        "name": name, "requirement": row, "center_s": round(center, 2),
        "time_s": rounded([times[i] for i in keep], 2),
        "speed_mps": rounded([trace["speed_mps"][i] for i in keep]),
        "acceleration_mps2": rounded([trace["acceleration_mps2"][i] for i in keep]),
        "held_braking_mps2": rounded([held_braking[i] for i in keep]),
        "collision": [int(trace["collision"][i] >= 0.5) for i in keep],
    }


data = {
    "forecast": export_forecast(),
    "drive": export_drive(),
    "moving_contact": export_excerpt(MOVING_CONTACT, "no_collision", 8.0, 4.0),
    "sustained_braking": export_excerpt(SUSTAINED_BRAKING, "braking_comfort", 4.0, 4.0),
}
with gzip.open(OUT, "wt") as file:
    json.dump(data, file, separators=(",", ":"))
print("wrote", OUT, f"{OUT.stat().st_size / 1024:.0f} KB")
for row in data["drive"]["requirements"]:
    print(f"  {row['name']:16} rho {row['robustness']:+.3f} {row['unit']}")
