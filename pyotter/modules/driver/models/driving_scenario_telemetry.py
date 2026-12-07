"""Driving scenario telemetry: what the car did in one run, tick by tick."""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from enum import IntEnum
from pathlib import Path

from ....core.utilities.config import CONFIG
from ....core.utilities.json_file import read_json, write_json
from ....core.utilities.text_enum import TextEnum
from .driver_model import DriverModel
from .road_user_track import RoadUserTrack

NO_GAP_M = 1000.0


class Signal(TextEnum):
    """The columns of a run, sampled once per tick. Units are in the names.

    Attributes:
        TIME_S: Simulation time since the run started.
        SPEED_MPS: Speed along the car's heading.
        ACCELERATION_MPS2: The change in speed since the tick before.
        TARGET_SPEED_MPS: The route's planned speed here.
        ALLOWED_SPEED_MPS: The speed the driver chose, at or below the target.
        PROGRESS_M: Distance driven along the route.
        GAP_M: Distance from the car's body to the nearest pedestrian, or
            `NO_GAP_M` when there is none. Vehicles do not count: two cars in
            adjacent lanes pass closer than any useful limit.
        GAP_AHEAD_M: Distance along the route to the nearest road user in the
            car's path, pedestrian or vehicle, or `NO_GAP_M`.
        DETECTION_RANGE_M: How far ahead the driver could see.
        COLLISION: 1 on a tick with a contact and 0 otherwise.
        RED_ENTRY: 1 on the tick the car's front crosses a stop line whose
            light is red, and 0 otherwise.
        CONFLICT_KIND: The nearest road user the driver sees in its path or
            heading into it, as a `ConflictKind` code.
        CONFLICT_ROOM_M: Meters the car's front can still travel before it
            touches where that road user is, will be, or would stand if it
            braked now, or `NO_GAP_M` when there is none.
    """

    TIME_S = "time_s"
    X = "x"
    Y = "y"
    Z = "z"
    YAW_DEG = "yaw_deg"
    SPEED_MPS = "speed_mps"
    ACCELERATION_MPS2 = "acceleration_mps2"
    TARGET_SPEED_MPS = "target_speed_mps"
    SPEED_LIMIT_MPS = "speed_limit_mps"
    ALLOWED_SPEED_MPS = "allowed_speed_mps"
    THROTTLE = "throttle"
    BRAKE = "brake"
    STEER = "steer"
    PROGRESS_M = "progress_m"
    REMAINING_M = "remaining_m"
    GAP_M = "gap_m"
    GAP_AHEAD_M = "gap_ahead_m"
    DETECTION_RANGE_M = "detection_range_m"
    COLLISION = "collision"
    RED_ENTRY = "red_entry"
    CONFLICT_KIND = "conflict_kind"
    CONFLICT_ROOM_M = "conflict_room_m"


class ConflictKind(IntEnum):
    """What the driver must stay clear of, as the code the `CONFLICT_KIND` signal holds.

    Attributes:
        NOT_RECORDED: The run was driven before conflicts were recorded.
        NONE: No road user the driver sees is in its path or heading into it.
        PEDESTRIAN: A pedestrian in the path, about to walk into it, or at arm's length of the car.
        VEHICLE_AHEAD: A vehicle in the car's path.
        CROSSING_VEHICLE: A vehicle about to cross the car's path.
    """

    NOT_RECORDED = -1
    NONE = 0
    PEDESTRIAN = 1
    VEHICLE_AHEAD = 2
    CROSSING_VEHICLE = 3


class Outcome(TextEnum):
    """How a run ended. A run is an error until it arrives or runs out of time."""

    ARRIVED = "arrived"
    TIMED_OUT = "timed_out"
    ERROR = "error"


class TelemetryEventKind(TextEnum):
    """What happened at a moment of a run.

    Attributes:
        HAZARD_STARTED: A rolled event began in the simulator.
        HAZARD_BLOCKED: A rolled event or traffic car could not begin, because its place was
            occupied or, for a red-light runner, in the driver's sight.
        HAZARD_TRIGGERED: A started pedestrian that was waiting for the car began to move,
            with the car's distance. `gave_up` is set if it moved because it waited too long.
        HAZARD_SEEN: A started pedestrian came into the driver's sight after being out of it:
            within its sight radius, with nothing solid between the driver's eye and it.
        HAZARD_ENDED: A started event finished. With the `reason` "removed", the simulator
            destroyed a traffic car or a red-light runner during the run.
    """

    COLLISION = "collision"
    HAZARD_STARTED = "hazard_started"
    HAZARD_BLOCKED = "hazard_blocked"
    HAZARD_TRIGGERED = "hazard_triggered"
    HAZARD_SEEN = "hazard_seen"
    HAZARD_ENDED = "hazard_ended"
    ARRIVED = "arrived"


@dataclass(frozen=True)
class TelemetryEvent:
    time_s: float
    kind: TelemetryEventKind
    detail: dict = field(default_factory=dict)


def _empty_signals() -> dict[Signal, list[float]]:
    return {signal: [] for signal in Signal}


@dataclass
class DrivingScenarioTelemetry:
    """The record of one run.

    Attributes:
        scenario_fingerprint: The fingerprint of the scenario manifest that was
            driven, or empty for a scenario that was never stored.
        scenario_inputs: The fingerprints of that scenario's forecast, spawns
            and route files, by those names, or empty for one never stored.
        route_mode: The mode of the route that was driven.
        route_risk_scale: The risk scale of that route.
        driver: The driver the run was driven with.
        delta_s: The length of one simulation tick.
        conditions: The severity of each condition in the run, by name.
        provenance: Where the run was driven: client, server and host, and for
            a recorded drive, under `hood_camera`, the name of the frames folder.
        signals: Equal-length columns, one value per tick.
        road_users: The path of each other road user while it was in the run.
            Runs recorded before road users were tracked have none.
    """

    scenario_name: str
    graph_id: str
    map_name: str
    seed: int
    route_mode: str
    route_risk_scale: float
    driver: DriverModel
    delta_s: float
    conditions: dict[str, float] = field(default_factory=dict)
    provenance: dict[str, str] = field(default_factory=dict)
    outcome: Outcome = Outcome.ERROR
    signals: dict[Signal, list[float]] = field(default_factory=_empty_signals)
    events: list[TelemetryEvent] = field(default_factory=list)
    road_users: list[RoadUserTrack] = field(default_factory=list)
    scenario_fingerprint: str = ""
    scenario_inputs: dict[str, str] = field(default_factory=dict)
    schema_version: int = CONFIG.schema_version

    def __post_init__(self) -> None:
        self.outcome = Outcome(self.outcome)

    def add_sample(self, **values: float) -> None:
        """Append one tick. Give every signal by name: `add_sample(time_s=0.0, x=1.5, ...)`."""
        for name, value in values.items():
            self.signals[name].append(float(value))

    def add_event(self, time_s: float, kind: TelemetryEventKind, **detail) -> None:
        self.events.append(TelemetryEvent(float(time_s), TelemetryEventKind(kind), detail))

    def __len__(self) -> int:
        return len(self.signals[Signal.TIME_S])

    @property
    def duration_s(self) -> float:
        times = self.signals[Signal.TIME_S]
        if not times:
            return 0.0
        return times[-1] - times[0]

    @property
    def distance_m(self) -> float:
        progress = self.signals[Signal.PROGRESS_M]
        if not progress:
            return 0.0
        return progress[-1]

    @property
    def records_conflicts(self) -> bool:
        """Whether the run recorded what the driver had to stay clear of. Runs driven before that did not."""
        return ConflictKind.NOT_RECORDED not in self.signals[Signal.CONFLICT_KIND]

    def events_of(self, kind: TelemetryEventKind) -> list[TelemetryEvent]:
        return [event for event in self.events if event.kind == kind]

    def validate(self) -> None:
        """Check that every signal is present and all have the same length.

        Raises:
            ValueError: If not.
        """
        lengths = {len(column) for column in self.signals.values()}
        if set(self.signals) != set(Signal) or len(lengths) != 1:
            raise ValueError("telemetry needs every signal, all of the same length")
        for column in self.signals.values():
            if not isinstance(column, list) or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in column):
                raise ValueError("telemetry signals must be lists of finite numbers")
        if self.scenario_fingerprint and not re.fullmatch(r"[a-f0-9]{64}", self.scenario_fingerprint):
            raise ValueError("invalid scenario fingerprint")
        if self.scenario_inputs and (set(self.scenario_inputs) != {"forecast", "spawns", "route"}
                                     or not all(re.fullmatch(r"[a-f0-9]{64}", value)
                                                for value in self.scenario_inputs.values())):
            raise ValueError("invalid scenario input fingerprints")
        for track in self.road_users:
            track.validate()

    def to_dict(self) -> dict:
        data = asdict(self)
        data["outcome"] = self.outcome.value
        data["signals"] = {signal.value: column for signal, column in self.signals.items()}
        for raw, event in zip(data["events"], self.events):
            raw["kind"] = event.kind.value
        return data

    @classmethod
    def from_dict(cls, data: dict) -> DrivingScenarioTelemetry:
        """Build and validate telemetry from the output of `to_dict`.

        Data without `road_users`, written before road users were tracked,
        reads as a run with none. Data without `red_entry`, written before
        the car stopped at red lights, reads as a run that entered on none.
        Data without `conflict_kind`, written before conflicts were recorded,
        reads as `ConflictKind.NOT_RECORDED` at every sample.

        Raises:
            ValueError: If a signal, outcome or event kind is unknown, or the
                signals are incomplete.
        """
        if data.get("schema_version") != CONFIG.schema_version:
            raise ValueError(f"telemetry has schema version {data.get('schema_version')}, expected {CONFIG.schema_version}")
        fields = dict(data)
        fields["driver"] = DriverModel.from_dict(data["driver"])
        fields["outcome"] = Outcome(data["outcome"])
        fields["signals"] = {Signal(name): column for name, column in data["signals"].items()}
        if Signal.RED_ENTRY not in fields["signals"]:
            fields["signals"][Signal.RED_ENTRY] = [0.0] * len(fields["signals"].get(Signal.TIME_S, ()))
        if Signal.CONFLICT_KIND not in fields["signals"]:
            samples = len(fields["signals"].get(Signal.TIME_S, ()))
            fields["signals"][Signal.CONFLICT_KIND] = [float(ConflictKind.NOT_RECORDED)] * samples
            fields["signals"][Signal.CONFLICT_ROOM_M] = [NO_GAP_M] * samples
        fields["events"] = [
            TelemetryEvent(raw["time_s"], TelemetryEventKind(raw["kind"]), raw["detail"]) for raw in data["events"]
        ]
        fields["road_users"] = [RoadUserTrack(**raw) for raw in data.get("road_users", [])]
        telemetry = cls(**fields)
        telemetry.validate()
        return telemetry

    def save(self, path: str | Path) -> None:
        self.validate()
        write_json(path, self.to_dict())

    @classmethod
    def load(cls, path: str | Path) -> DrivingScenarioTelemetry:
        return cls.from_dict(read_json(path))
