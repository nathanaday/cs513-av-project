"""World road graph: pyotter's one representation of a CARLA map's drivable lanes.

A segment is one directed lane span between two branch points. Event
probabilities and traffic densities live on the segments, and condition
forecasts, the time of day, and whether the traffic lights are in force live on
the graph, so a graph with them is one world instance and a graph without them
is a map template.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

from ..utilities.config import CONFIG
from ..utilities.json_file import read_json, write_json
from .world_hazard_library import TRAFFIC, Hazard, HazardKind, hazard_id_of

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
OFFSET_TOLERANCE_M = 1e-6
LENGTH_TOLERANCE_M = 1e-3


class RoadGraphError(ValueError):
    pass


@dataclass(frozen=True)
class CenterlinePoint:
    """One point of a lane's centerline, in CARLA world coordinates in meters.

    Attributes:
        s: The OpenDRIVE road coordinate of the point.
        distance_m: Meters from the start of the segment, in the driving direction.
    """

    x: float
    y: float
    z: float
    s: float
    distance_m: float


@dataclass(frozen=True)
class SegmentPosition:
    """A point on a segment, measured in the driving direction from its start."""

    segment_id: str
    offset_m: float


def severity_level(severity: float) -> str:
    """The name of the band of the 0 to 1 scale that a severity falls in."""
    levels = CONFIG.world.severity_levels
    for index, level in enumerate(levels):
        if severity < (index + 1) / len(levels):
            return level
    return levels[-1]


def severity_of_level(level: str) -> float:
    """The severity at the center of a named band.

    Raises:
        RoadGraphError: If the level is not one of the configured names.
    """
    levels = CONFIG.world.severity_levels
    if level not in levels:
        raise RoadGraphError(f"unknown severity level: {level}; use one of {', '.join(levels)}")
    return (levels.index(level) + 0.5) / len(levels)


@dataclass(frozen=True)
class HazardProbability:
    """An event's probability on one segment.

    Attributes:
        probability: The chance per second that one starts.
        ahead_probability: The chance that it waits for the car before going.
            0 if it never waits.
    """

    hazard_id: str
    probability: float
    ahead_probability: float = 0.0


@dataclass(frozen=True)
class ConditionForecast:
    """What a condition may be in a run of this world. Every value is between 0 and 1.

    Attributes:
        probability: The chance that the condition is present in a run.
        severity: The center of the severity the condition has when present.
        variability: How far either side of `severity` a run's severity may
            fall. It is drawn evenly from that range and kept within 0 and 1.
    """

    hazard_id: str
    probability: float
    severity: float
    variability: float = 0.0

    def severity_range(self) -> tuple[float, float]:
        low = max(0.0, self.severity - self.variability)
        high = min(1.0, self.severity + self.variability)
        return low, high

    def severity_at(self, draw: float) -> float:
        """The severity for a draw between 0 and 1."""
        severity = self.severity + (2.0 * draw - 1.0) * self.variability
        return min(1.0, max(0.0, severity))

    def expected_severity(self) -> float:
        """Mean severity over runs, counting a run without the condition as 0."""
        steps = CONFIG.world.expected_severity_steps
        total = sum(self.severity_at((step + 0.5) / steps) for step in range(steps))
        return self.probability * total / steps


@dataclass(frozen=True)
class Junction:
    """An intersection from the map.

    The box is axis-aligned, in meters, and encloses the junction's lanes.
    `x` and `y` are its center, and the extents are half its size.
    """

    id: int
    x: float
    y: float
    extent_x: float
    extent_y: float

    def contains(self, x: float, y: float) -> bool:
        return abs(x - self.x) <= self.extent_x and abs(y - self.y) <= self.extent_y


@dataclass
class RoadSegment:
    """One directed lane span, with the event probabilities assigned to it.

    Attributes:
        junction_id: The junction the lane crosses, or None on a road.
        speed_limit_verified: Whether the limit was read from the simulator.
        successors: Ids of the segments that may be driven next.
        traffic_per_km: The forecast density of traffic, in cars per km of lane.
    """

    road_id: int
    section_id: int
    lane_id: int
    junction_id: int | None
    length_m: float
    speed_limit_kmh: float
    speed_limit_verified: bool
    successors: tuple[str, ...]
    centerline: tuple[CenterlinePoint, ...]
    hazard_probabilities: list[HazardProbability] = field(default_factory=list)
    traffic_per_km: float = 0.0

    @property
    def id(self) -> str:
        return f"r{self.road_id}.s{self.section_id}.l{self.lane_id}"

    @property
    def in_junction(self) -> bool:
        return self.junction_id is not None

    def assign_hazard_probability(self, assignments: Iterable[HazardProbability | tuple]) -> None:
        """Set the probability of each given event, replacing an earlier value for the same event.

        Args:
            assignments: Each is a `HazardProbability`, or a pair of an event
                (or its id) and its chance per second, from 0 to 1. An optional
                third value is its `ahead_probability`.

        Raises:
            RoadGraphError: If a hazard is a condition, or a probability is not
                between 0 and 1.
        """
        current = {item.hazard_id: item for item in self.hazard_probabilities}
        for assignment in assignments:
            item = self._as_hazard_probability(assignment)
            _check_probability(self.id, item)
            current[item.hazard_id] = item
        self.hazard_probabilities = list(current.values())

    def _as_hazard_probability(self, assignment: HazardProbability | tuple) -> HazardProbability:
        if isinstance(assignment, HazardProbability):
            return assignment
        hazard, probability, *ahead = assignment
        if isinstance(hazard, Hazard) and hazard.kind is not HazardKind.EVENT:
            raise RoadGraphError(f"{hazard.id} is not an event, so it has no chance per second on a segment")
        return HazardProbability(hazard_id_of(hazard), float(probability), float(ahead[0]) if ahead else 0.0)

    def hazard_probability(self, hazard: Hazard | str) -> float:
        """The chance per second that the event starts here, or 0 if it is not assigned."""
        wanted = hazard_id_of(hazard)
        for item in self.hazard_probabilities:
            if item.hazard_id == wanted:
                return item.probability
        return 0.0

    def ahead_probability(self, hazard: Hazard | str) -> float:
        """The chance that the event waits for the car here, or 0 if it is not assigned."""
        wanted = hazard_id_of(hazard)
        for item in self.hazard_probabilities:
            if item.hazard_id == wanted:
                return item.ahead_probability
        return 0.0

    def clear_hazard_probabilities(self) -> None:
        """Remove every event probability and the traffic density."""
        self.hazard_probabilities = []
        self.traffic_per_km = 0.0

    def points_between(self, start_m: float, end_m: float) -> list[tuple[float, float, float]]:
        """The centerline from one offset to another, including both ends."""
        inside = [(point.x, point.y, point.z) for point in self.centerline if start_m < point.distance_m < end_m]
        return [self.point_at(start_m), *inside, self.point_at(end_m)]

    def s_at(self, offset_m: float) -> float:
        """The OpenDRIVE road coordinate at an offset, for finding the same point in CARLA."""
        for before, after in zip(self.centerline, self.centerline[1:]):
            if offset_m <= after.distance_m:
                ratio = (offset_m - before.distance_m) / (after.distance_m - before.distance_m)
                return before.s + ratio * (after.s - before.s)
        return self.centerline[-1].s

    def heading_at(self, offset_m: float) -> float:
        """The driving direction at an offset, in degrees in the map frame."""
        behind = self.point_at(max(0.0, offset_m - 0.5))
        ahead = self.point_at(min(self.length_m, offset_m + 0.5))
        return math.degrees(math.atan2(ahead[1] - behind[1], ahead[0] - behind[0]))

    def point_at(self, offset_m: float) -> tuple[float, float, float]:
        """The (x, y, z) of the centerline at an offset.

        Raises:
            RoadGraphError: If the offset is outside the segment.
        """
        if not 0.0 <= offset_m <= self.length_m + OFFSET_TOLERANCE_M:
            raise RoadGraphError(f"{self.id}: offset {offset_m} is outside 0 to {self.length_m}")
        for before, after in zip(self.centerline, self.centerline[1:]):
            if offset_m <= after.distance_m:
                ratio = (offset_m - before.distance_m) / (after.distance_m - before.distance_m)
                return (
                    before.x + ratio * (after.x - before.x),
                    before.y + ratio * (after.y - before.y),
                    before.z + ratio * (after.z - before.z),
                )
        end = self.centerline[-1]
        return (end.x, end.y, end.z)


@dataclass
class WorldRoadGraph:
    """A map's segments and junctions, with the hazard forecast for one world.

    Attributes:
        map_hash: Hash of the map's OpenDRIVE text, to recognize the same map
            on a server.
        spawn_points: The map's recommended places to start a car.
        conditions: The forecast of each condition, by hazard id.
        time_of_day_h: Hours from midnight, or None for a world with no sun model.
        signal_lanes: Ids of the junction lanes whose traffic light is in force
            in this world: the car stops there at red. Empty for a world
            without signals. See `set_signals`.
        traffic_variability: How far either side of the forecast a run's traffic
            level may fall, as a share of it.
        signal_lead_s: When the car starts, the traffic lights of each junction
            have already run for a time drawn evenly from 0 to this. 0 starts
            every junction of every run at the start of its cycle. See
            `set_signal_lead`.
        signal_cycles: (lane id, green seconds, cycle seconds) for each signal
            lane: how long its light is green in each cycle of its junction.
            Held only with a signal lead, where a car meets a light at an
            unknown point of its cycle.
    """

    graph_id: str
    map_name: str
    map_hash: str
    carla_version: str
    provenance: str
    segments: dict[str, RoadSegment]
    junctions: dict[int, Junction] = field(default_factory=dict)
    spawn_points: tuple[SegmentPosition, ...] = ()
    conditions: dict[str, ConditionForecast] = field(default_factory=dict)
    time_of_day_h: float | None = None
    schema_version: int = CONFIG.schema_version
    signal_lanes: tuple[str, ...] = ()
    traffic_variability: float = 0.0
    signal_lead_s: float = 0.0
    signal_cycles: tuple[tuple[str, float, float], ...] = ()

    @property
    def signals(self) -> bool:
        """Whether the traffic lights are in force in this world."""
        return bool(self.signal_lanes)

    def get_segments(self) -> list[RoadSegment]:
        return list(self.segments.values())

    def get_segment(self, sid: str) -> RoadSegment:
        if sid not in self.segments:
            raise RoadGraphError(f"unknown segment: {sid}")
        return self.segments[sid]

    def successors_of(self, sid: str) -> list[RoadSegment]:
        return [self.segments[successor] for successor in self.get_segment(sid).successors]

    def predecessors(self) -> dict[str, tuple[str, ...]]:
        """For each segment id, the ids of the segments that lead into it, in order."""
        found: dict[str, list[str]] = {sid: [] for sid in self.segments}
        for sid in sorted(self.segments):
            for successor in self.segments[sid].successors:
                if sid not in found[successor]:
                    found[successor].append(sid)
        return {sid: tuple(ids) for sid, ids in found.items()}

    def get_junctions(self) -> list[Junction]:
        return list(self.junctions.values())

    def get_junction(self, junction_id: int) -> Junction:
        if junction_id not in self.junctions:
            raise RoadGraphError(f"unknown junction: {junction_id}")
        return self.junctions[junction_id]

    def segments_in_junction(self, junction_id: int) -> list[RoadSegment]:
        self.get_junction(junction_id)
        return [segment for segment in self.segments.values() if segment.junction_id == junction_id]

    def set_condition(self, hazard: Hazard | str, *, probability: float, severity: float | str,
                      variability: float = 0.0) -> None:
        """Forecast a condition for the whole world.

        Args:
            hazard: The condition, or its id.
            probability: The chance that it is present in a run, from 0 to 1.
            severity: Its severity when present, from 0 to 1, or the name of a
                severity level.
            variability: How far either side of `severity` a run may fall.

        Raises:
            RoadGraphError: If the hazard is an event, or a value is out of range.
        """
        if isinstance(hazard, Hazard) and hazard.kind is not HazardKind.CONDITION:
            raise RoadGraphError(f"{hazard.id} is an event; assign it to segments with assign_hazard_probability")
        if isinstance(severity, str):
            severity = severity_of_level(severity)
        forecast = ConditionForecast(hazard_id_of(hazard), float(probability), float(severity), float(variability))
        _check_forecast(forecast)
        self.conditions[forecast.hazard_id] = forecast

    def get_condition(self, hazard: Hazard | str) -> ConditionForecast | None:
        return self.conditions.get(hazard_id_of(hazard))

    def set_time_of_day(self, time_of_day_h: float | None) -> None:
        """Set the hours from midnight, 0 up to 24, or None for a world with no sun model."""
        _check_time(time_of_day_h)
        self.time_of_day_h = time_of_day_h

    def set_signals(self, signals: bool, lanes: Iterable[str] | None = None) -> None:
        """Put traffic lights in force, or take them out of force.

        Args:
            signals: Whether the lights are in force.
            lanes: Ids of the junction lanes a light controls. Defaults to
                those of this map, from the `signals.json` file beside its
                template.

        Raises:
            RoadGraphError: If the lights are wanted and no lane is given or
                known for this map, or a lane is not inside a junction.
        """
        if not signals:
            self.signal_lanes = ()
            return
        lanes = tuple(lanes) if lanes is not None else _map_signal_lanes(self.map_hash)
        if not lanes:
            raise RoadGraphError(f"no traffic lights are known for the map {self.map_name}")
        self.signal_lanes = lanes
        self._check_signals()

    def set_signal_lead(self, lead_s: float, cycles: Iterable[tuple[str, float, float]] | None = None) -> None:
        """Let each junction's lights have run for a time of their own, up to a lead, when the car starts.

        Args:
            lead_s: The longest such time. 0 starts every junction at the
                start of its cycle.
            cycles: (lane id, green seconds, cycle seconds) for each signal
                lane. Defaults to those of this map, from the `signals.json`
                file beside its template.

        Raises:
            RoadGraphError: If the lead is out of range or set without signals,
                or a signal lane has no known cycle.
        """
        self.signal_lead_s = lead_s
        self.signal_cycles = ()
        if lead_s:
            known = tuple(cycles) if cycles is not None else _map_signal_cycles(self.map_hash)
            lanes = set(self.signal_lanes)
            self.signal_cycles = tuple(sorted(cycle for cycle in known if cycle[0] in lanes))
        self._check_signals()

    def signal_cycle(self, sid: str) -> tuple[float, float] | None:
        """A signal lane's (green seconds, cycle seconds), or None in a world without a signal lead."""
        for lane, green_s, cycle_s in self.signal_cycles:
            if lane == sid:
                return green_s, cycle_s
        return None

    def has_signal(self, sid: str) -> bool:
        """Whether a traffic light in force controls the entry to this junction lane."""
        return sid in self.signal_lanes

    def signal_lanes_in(self, junction_id: int) -> list[RoadSegment]:
        """The lanes of a junction that a traffic light controls, in order of id."""
        lanes = [self.segments[sid] for sid in sorted(self.signal_lanes)]
        return [segment for segment in lanes if segment.junction_id == junction_id]

    def has_traffic(self) -> bool:
        return any(segment.traffic_per_km > 0.0 for segment in self.segments.values())

    def event_ids(self) -> set[str]:
        """Ids of the events assigned on at least one segment."""
        ids = set()
        for segment in self.segments.values():
            for item in segment.hazard_probabilities:
                ids.add(item.hazard_id)
        return ids

    def hazard_ids(self) -> set[str]:
        """Ids of every hazard in the forecast: events, conditions and traffic."""
        traffic = {TRAFFIC} if self.has_traffic() else set()
        return self.event_ids() | set(self.conditions) | traffic

    def forecast_hash(self) -> str:
        """Identifies the forecast, so that spawns and routes can name the one they were made from."""
        events = []
        for sid, segment in self.segments.items():
            for item in segment.hazard_probabilities:
                # skip it when 0 so older forecasts keep the same hash
                ahead = (item.ahead_probability,) if item.ahead_probability else ()
                events.append((sid, item.hazard_id, item.probability, *ahead))
        conditions = [
            (forecast.hazard_id, forecast.probability, forecast.severity, forecast.variability)
            for forecast in self.conditions.values()
        ]
        parts = [sorted(events), sorted(conditions), self.time_of_day_h]
        traffic = sorted((sid, segment.traffic_per_km) for sid, segment in self.segments.items()
                         if segment.traffic_per_km > 0.0)
        # added only when used, so forecasts without traffic or signals keep the same hash
        if traffic or self.signals:
            parts.append([traffic, self.traffic_variability, self.signals])
        if self.signal_lead_s:
            parts.append(["signal_lead_s", self.signal_lead_s, self.signal_cycles])
        text = json.dumps(parts)
        return hashlib.sha256(text.encode()).hexdigest()

    def clear_hazard_probabilities(self) -> None:
        """Remove every event probability, traffic density and condition forecast, and take the lights out of force."""
        for segment in self.segments.values():
            segment.clear_hazard_probabilities()
        self.conditions = {}
        self.signal_lanes = ()
        self.traffic_variability = 0.0
        self.signal_lead_s = 0.0
        self.signal_cycles = ()

    def validate(self) -> None:
        """Check that the graph is whole and every value is in range.

        Raises:
            RoadGraphError: On the first problem found.
        """
        if self.schema_version != CONFIG.schema_version:
            raise RoadGraphError(f"unsupported schema version: {self.schema_version}")
        if not self.segments:
            raise RoadGraphError("graph has no segments")
        for sid, segment in self.segments.items():
            _check_segment(sid, segment, self.segments)
            if segment.in_junction and segment.junction_id not in self.junctions:
                raise RoadGraphError(f"{sid}: unknown junction {segment.junction_id}")
        self._check_junctions()
        self._check_conditions()
        _check_time(self.time_of_day_h)
        self._check_spawn_points()
        self._check_signals()

    def _check_junctions(self) -> None:
        used = {segment.junction_id for segment in self.segments.values()}
        for key, junction in self.junctions.items():
            if key != junction.id or key not in used:
                raise RoadGraphError(f"junction {key}: key does not match its id, or no segment belongs to it")

    def _check_conditions(self) -> None:
        for key, forecast in self.conditions.items():
            if key != forecast.hazard_id:
                raise RoadGraphError(f"condition {key}: key does not match its hazard id")
            _check_forecast(forecast)

    def _check_spawn_points(self) -> None:
        for position in self.spawn_points:
            segment = self.get_segment(position.segment_id)
            if not 0.0 <= position.offset_m <= segment.length_m + OFFSET_TOLERANCE_M:
                raise RoadGraphError(f"spawn point is off {segment.id}: offset {position.offset_m}")

    def _check_signals(self) -> None:
        for sid in self.signal_lanes:
            if not self.get_segment(sid).in_junction:
                raise RoadGraphError(f"{sid}: a signal lane must be inside a junction")
        if not _is_share(self.traffic_variability):
            raise RoadGraphError(f"traffic variability must be between 0 and 1, got {self.traffic_variability!r}")
        lead = self.signal_lead_s
        if not isinstance(lead, (int, float)) or not math.isfinite(lead) or lead < 0.0 or (lead and not self.signals):
            raise RoadGraphError(f"signal lead must be 0 or more, and 0 without signals, got {lead!r}")
        timed = [lane for lane, _, _ in self.signal_cycles]
        if timed != (sorted(self.signal_lanes) if lead else []):
            raise RoadGraphError("with a signal lead every signal lane needs its light's cycle, and without one none does")
        for lane, green_s, cycle_s in self.signal_cycles:
            if not 0.0 < green_s <= cycle_s or not math.isfinite(cycle_s):
                raise RoadGraphError(f"{lane}: a light is green for part of its cycle, got {green_s!r} of {cycle_s!r}")

    def to_dict(self) -> dict:
        """The graph as plain data.

        Fields added after the first files were written are left out while unset,
        so that forecasts without them keep their saved form: a segment's traffic
        density, the traffic variability, the signal lanes, the signal lead, and
        the signal cycles.
        """
        data = asdict(self)
        for segment in data["segments"].values():
            if not segment["traffic_per_km"]:
                del segment["traffic_per_km"]
        if not data["traffic_variability"]:
            del data["traffic_variability"]
        if not data["signal_lanes"]:
            del data["signal_lanes"]
        if not data["signal_lead_s"]:
            del data["signal_lead_s"]
        if not data["signal_cycles"]:
            del data["signal_cycles"]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> WorldRoadGraph:
        """Build and validate a graph from the output of `to_dict`.

        Raises:
            RoadGraphError: If a field is missing or unknown, or the graph is invalid.
        """
        try:
            fields = dict(data)
            fields["segments"] = {sid: _segment_from_dict(raw) for sid, raw in data["segments"].items()}
            fields["junctions"] = {int(key): Junction(**raw) for key, raw in data.get("junctions", {}).items()}
            fields["spawn_points"] = tuple(SegmentPosition(**raw) for raw in data.get("spawn_points", ()))
            fields["conditions"] = {key: ConditionForecast(**raw) for key, raw in data.get("conditions", {}).items()}
            fields["signal_lanes"] = tuple(data.get("signal_lanes", ()))
            fields["signal_cycles"] = tuple((lane, float(green_s), float(cycle_s))
                                            for lane, green_s, cycle_s in data.get("signal_cycles", ()))
            graph = cls(**fields)
        except (KeyError, TypeError) as error:
            raise RoadGraphError(f"malformed road graph: {error}") from None
        graph.validate()
        return graph

    def save(self, path: str | Path) -> None:
        self.validate()
        write_json(path, self.to_dict())

    @classmethod
    def load(cls, path: str | Path) -> WorldRoadGraph:
        return cls.from_dict(read_json(path))

    @classmethod
    def from_template(cls, name: str) -> WorldRoadGraph:
        """Load a map that ships with pyotter, with no forecast on it.

        Raises:
            RoadGraphError: If there is no template of that name.
        """
        path = TEMPLATES / f"{name}.json.gz"
        if not path.exists():
            known = sorted(template.name.removesuffix(".json.gz") for template in TEMPLATES.glob("*.json.gz"))
            raise RoadGraphError(f"unknown template: {name}; available: {', '.join(known) or 'none'}")
        return cls.load(path)


def _map_signal_lanes(map_hash: str) -> tuple[str, ...]:
    """The junction lanes that a map's traffic lights control, or none if no template lists them."""
    for path in sorted(TEMPLATES.glob("*.signals.json")):
        data = read_json(path)
        if data["map_hash"] == map_hash:
            return tuple(data["signal_lanes"])
    return ()


def _map_signal_cycles(map_hash: str) -> tuple[tuple[str, float, float], ...]:
    """Each signal lane of a map with its light's green and cycle time, or none if no template lists them."""
    for path in sorted(TEMPLATES.glob("*.signals.json")):
        data = read_json(path)
        if data["map_hash"] == map_hash:
            return tuple((lane, float(green_s), float(cycle_s))
                         for lane, (green_s, cycle_s) in data.get("signal_cycles", {}).items())
    return ()


def _segment_from_dict(raw: dict) -> RoadSegment:
    fields = dict(raw)
    fields["successors"] = tuple(raw["successors"])
    fields["centerline"] = tuple(CenterlinePoint(**point) for point in raw["centerline"])
    fields["hazard_probabilities"] = [HazardProbability(**item) for item in raw.get("hazard_probabilities", [])]
    return RoadSegment(**fields)


def _is_share(value: object) -> bool:
    """Whether a value is a number from 0 to 1."""
    return isinstance(value, (int, float)) and math.isfinite(value) and 0.0 <= value <= 1.0


def _check_probability(sid: str, item: HazardProbability) -> None:
    if not _is_share(item.probability):
        raise RoadGraphError(
            f"{sid}: probability of {item.hazard_id} must be between 0 and 1, got {item.probability!r}"
        )
    if not _is_share(item.ahead_probability):
        raise RoadGraphError(
            f"{sid}: ahead probability of {item.hazard_id} must be between 0 and 1, got {item.ahead_probability!r}"
        )


def _check_forecast(forecast: ConditionForecast) -> None:
    for name in ("probability", "severity", "variability"):
        value = getattr(forecast, name)
        if not _is_share(value):
            raise RoadGraphError(f"{forecast.hazard_id}: {name} must be between 0 and 1, got {value!r}")


def _check_time(time_of_day_h: float | None) -> None:
    if time_of_day_h is not None and not 0.0 <= time_of_day_h < 24.0:
        raise RoadGraphError(f"time of day must be from 0 up to 24 hours, got {time_of_day_h!r}")


def _check_segment(sid: str, segment: RoadSegment, segments: dict[str, RoadSegment]) -> None:
    if sid != segment.id:
        raise RoadGraphError(f"{sid}: key does not match the segment's id {segment.id}")
    if not segment.length_m > 0 or not segment.speed_limit_kmh > 0:
        raise RoadGraphError(f"{sid}: length and speed limit must be positive")
    density = segment.traffic_per_km
    if not isinstance(density, (int, float)) or not math.isfinite(density) or density < 0.0:
        raise RoadGraphError(f"{sid}: traffic density must be 0 or more, got {density!r}")
    for successor in segment.successors:
        if successor not in segments:
            raise RoadGraphError(f"{sid}: unknown successor {successor}")
    _check_centerline(sid, segment)
    seen = set()
    for item in segment.hazard_probabilities:
        _check_probability(sid, item)
        if item.hazard_id in seen:
            raise RoadGraphError(f"{sid}: {item.hazard_id} is assigned twice")
        seen.add(item.hazard_id)


def _check_centerline(sid: str, segment: RoadSegment) -> None:
    line = segment.centerline
    if len(line) < 2 or line[0].distance_m != 0.0:
        raise RoadGraphError(f"{sid}: centerline needs at least two points and must start at distance 0")
    for before, after in zip(line, line[1:]):
        if after.distance_m <= before.distance_m:
            raise RoadGraphError(f"{sid}: centerline distances must increase")
    if abs(line[-1].distance_m - segment.length_m) > LENGTH_TOLERANCE_M:
        raise RoadGraphError(f"{sid}: centerline ends at {line[-1].distance_m}, length is {segment.length_m}")
