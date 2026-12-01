"""CARLA realization of seeded pedestrian rolls.

The caller supplies segment entry timing, map-specific crossing geometry, and
an event sink (for example, RunLog.event). This module does not expose the
spawn schedule to a driver or depend on Planner/Runner internals.
"""

from dataclasses import dataclass
import math
from typing import Callable, Mapping

import carla


@dataclass(frozen=True)
class CrossingPath:
    """Resolved curb-to-curb geometry for one pedestrian record."""

    start_location: carla.Location
    conflict_location: carla.Location
    end_location: carla.Location
    direction: carla.Vector3D
    length_m: float


class CarlaPedestrianCrossings:
    """Spawn and control seeded walkers on one active Planner segment at a time."""

    def __init__(
        self,
        world,
        rolls,
        path_resolver: Callable[[Mapping], CrossingPath],
        event_sink: Callable,
        segment_ids=(),
    ):
        if not callable(path_resolver):
            raise TypeError("path_resolver must be callable")
        if not callable(event_sink):
            raise TypeError("event_sink must be callable")
        self.world = world
        self.path_resolver = path_resolver
        self.event_sink = event_sink
        self._by_segment = {}
        self._actors = []
        self._active_entry = None
        self._entry_counts = {}
        self._known_segments = set(segment_ids)

        for record in rolls:
            segment_id = record.get("segment_id")
            event_id = record.get("event_id")
            time_s = record.get("t_after_entry_s")
            if not isinstance(segment_id, str) or not segment_id:
                raise ValueError("each pedestrian record needs a segment_id")
            if not isinstance(event_id, str) or not event_id:
                raise ValueError("each pedestrian record needs an event_id")
            if not isinstance(time_s, (int, float)) or not math.isfinite(time_s) or time_s < 0:
                raise ValueError(f"{event_id}: t_after_entry_s must be finite and non-negative")
            for name in ("trigger_dist_m", "walk_speed_mps"):
                value = record.get(name)
                if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                    raise ValueError(f"{event_id}: {name} must be finite and positive")
            if not isinstance(record.get("will_cross"), bool):
                raise ValueError(f"{event_id}: will_cross must be a boolean")
            if record.get("side") not in ("left", "right"):
                raise ValueError(f"{event_id}: side must be 'left' or 'right'")
            self._known_segments.add(segment_id)
            self._by_segment.setdefault(segment_id, []).append(record)

        for records in self._by_segment.values():
            records.sort(key=lambda row: (row["t_after_entry_s"], row["event_id"]))

        blueprints = sorted(
            world.get_blueprint_library().filter("walker.pedestrian.*"),
            key=lambda blueprint: blueprint.id,
        )
        if not blueprints:
            raise RuntimeError("CARLA has no walker.pedestrian.* blueprints")
        self._blueprint = blueprints[0]

    def enter_segment(self, segment_id, entry_time_s):
        """Start the generated time schedule for a segment at its entry time."""
        if segment_id not in self._known_segments:
            raise KeyError(f"no pedestrian rolls for segment {segment_id!r}")
        if not isinstance(entry_time_s, (int, float)) or not math.isfinite(entry_time_s):
            raise ValueError("entry_time_s must be finite")
        entry_index = self._entry_counts.get(segment_id, 0)
        self._entry_counts[segment_id] = entry_index + 1
        self._active_entry = {
            "segment_id": segment_id,
            "entry_time_s": float(entry_time_s),
            "entry_index": entry_index,
            "next_record": 0,
            "records": self._by_segment.get(segment_id, []),
        }

    def step(self, ego, timestamp_s):
        """Advance pending arrivals and walkers once per CARLA simulation tick.

        Call enter_segment on each segment transition, then call step after
        each world tick with CARLA's elapsed simulation timestamp.
        """
        if not isinstance(timestamp_s, (int, float)) or not math.isfinite(timestamp_s):
            raise ValueError("timestamp_s must be finite")
        timestamp_s = float(timestamp_s)
        entry = self._active_entry
        if entry is not None:
            elapsed = timestamp_s - entry["entry_time_s"]
            if elapsed < 0:
                raise ValueError("timestamp_s precedes the active segment entry")
            records = entry["records"]
            while (entry["next_record"] < len(records)
                   and records[entry["next_record"]]["t_after_entry_s"] <= elapsed):
                record = records[entry["next_record"]]
                self._spawn(record, entry, timestamp_s)
                entry["next_record"] += 1

        ego_location = ego.get_location()
        ego_forward = ego.get_transform().get_forward_vector()
        for state in self._actors:
            walker = state["walker"]
            if not walker.is_alive:
                if state["stage"] != "removed":
                    state["stage"] = "removed"
                    self.event_sink(
                        "pedestrian_actor_removed",
                        timestamp_s,
                        pedestrian_id=walker.id,
                        event_id=state["record"]["event_id"],
                        segment_id=state["record"]["segment_id"],
                        entry_index=state["entry_index"],
                    )
                continue
            if state["stage"] != "waiting":
                if state["stage"] == "crossing" and self._reached_path_end(state):
                    walker.apply_control(carla.WalkerControl(carla.Vector3D(), 0.0))
                    state["stage"] = "complete"
                    self.event_sink(
                        "pedestrian_crossing_completed",
                        timestamp_s,
                        pedestrian_id=walker.id,
                        event_id=state["record"]["event_id"],
                        segment_id=state["record"]["segment_id"],
                        entry_index=state["entry_index"],
                    )
                continue
            if (entry is None
                    or state["record"]["segment_id"] != entry["segment_id"]
                    or state["entry_index"] != entry["entry_index"]):
                continue
            if not state["record"]["will_cross"]:
                continue

            path = state["path"]
            delta = path.conflict_location - ego_location
            ahead = delta.x * ego_forward.x + delta.y * ego_forward.y + delta.z * ego_forward.z
            distance = ego_location.distance(path.conflict_location)
            trigger_dist = float(state["record"]["trigger_dist_m"])
            if ahead < 0.0 or distance > trigger_dist:
                continue

            speed = float(state["record"]["walk_speed_mps"])
            walker.apply_control(carla.WalkerControl(path.direction, speed))
            state["stage"] = "crossing"
            self.event_sink(
                "pedestrian_crossing_started",
                timestamp_s,
                pedestrian_id=walker.id,
                event_id=state["record"]["event_id"],
                segment_id=state["record"]["segment_id"],
                entry_index=state["entry_index"],
                trigger_dist_m=trigger_dist,
                ego_distance_m=distance,
                walk_speed_mps=speed,
                side=state["record"]["side"],
            )

    def close(self):
        """Destroy walkers created by this controller."""
        for state in self._actors:
            walker = state["walker"]
            if walker.is_alive:
                walker.destroy()
        self._actors.clear()

    def _spawn(self, record, entry, timestamp_s):
        path = self.path_resolver(record)
        if not math.isfinite(path.length_m) or path.length_m <= 0.0:
            raise ValueError(f"{record['event_id']}: crossing path length must be positive")
        direction_length = math.sqrt(
            path.direction.x ** 2 + path.direction.y ** 2 + path.direction.z ** 2
        )
        if not math.isfinite(direction_length) or direction_length == 0.0:
            raise ValueError(f"{record['event_id']}: crossing direction must be non-zero")
        direction = carla.Vector3D(
            path.direction.x / direction_length,
            path.direction.y / direction_length,
            path.direction.z / direction_length,
        )
        path = CrossingPath(
            path.start_location, path.conflict_location, path.end_location, direction, path.length_m
        )
        blueprint = self._blueprint
        if blueprint.has_attribute("role_name"):
            blueprint.set_attribute("role_name", "jaywalker")
        transform = carla.Transform(path.start_location + carla.Location(z=1.0))
        walker = self.world.try_spawn_actor(blueprint, transform)
        if walker is None:
            raise RuntimeError(f"{record['event_id']}: CARLA could not spawn the seeded walker")
        walker.apply_control(carla.WalkerControl(carla.Vector3D(), 0.0))
        entry_index = entry["entry_index"]
        self._actors.append({
            "walker": walker,
            "record": record,
            "path": path,
            "entry_index": entry_index,
            "stage": "waiting",
        })
        self.event_sink(
            "pedestrian_spawned",
            timestamp_s,
            pedestrian_id=walker.id,
            event_id=record["event_id"],
            segment_id=record["segment_id"],
            entry_index=entry_index,
            will_cross=bool(record["will_cross"]),
            side=record["side"],
            walk_speed_mps=float(record["walk_speed_mps"]),
        )

    @staticmethod
    def _reached_path_end(state):
        path = state["path"]
        displacement = state["walker"].get_location() - path.start_location
        progress = (displacement.x * path.direction.x
                    + displacement.y * path.direction.y
                    + displacement.z * path.direction.z)
        return progress >= path.length_m - 0.5
