"""World hazard spawns: the hazards that actually occur in one run, rolled from the forecast and a seed.

The spawns are kept apart from the road graph so that a planner, which may
read only the forecast, cannot see them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from ....core.models.world_hazard_library import TRAFFIC, Hazard, hazard_id_of
from ....core.models.world_road_graph import RoadGraphError, SegmentPosition, severity_level
from ....core.utilities.config import CONFIG
from ....core.utilities.json_file import read_json, write_json
from ....core.utilities.text_enum import TextEnum


@dataclass(frozen=True)
class ConditionSpawn:
    """A condition that holds everywhere for the whole run, at a severity from 0 to 1."""

    hazard_id: str
    severity: float

    @property
    def level(self) -> str:
        return severity_level(self.severity)


@dataclass(frozen=True)
class SunGlare:
    """The sun for the run.

    Attributes:
        strength: The visibility lost, from 0 to 1, when facing straight at the sun.
        night_loss: The visibility lost to the dark, from 0 to 1, in every direction.
            0 by day, so spawns saved before night existed still load.
    """

    time_of_day_h: float
    altitude_deg: float
    azimuth_deg: float
    strength: float
    night_loss: float = 0.0


class WalkerBehavior(TextEnum):
    """What a pedestrian does once it starts moving.

    Attributes:
        STAND: Waits at the roadside and never moves.
        WALK_ALONG: Walks parallel to the lane, beside the road.
        CROSS: Walks across the lane.
    """

    STAND = "stand"
    WALK_ALONG = "walk_along"
    CROSS = "cross"


@dataclass(frozen=True)
class PedestrianMotion:
    """How a pedestrian event moves: set by hand, or rolled for a pedestrian that waits for the car.

    Attributes:
        behavior: What it does once it moves.
        trigger_m: The pedestrian waits at the roadside from its start time until the car
            comes within this distance, then moves. None moves it at its start time.
        speed_mps: Its walking speed. None uses the configured walker speed.
        against_traffic: For WALK_ALONG, walk against the lane's direction, toward
            an oncoming car.
        start_off_m: How far to the right of the lane center the pedestrian starts.
            None uses the configured walker start.
        give_up_s: A waiting pedestrian moves anyway this long after its start time,
            if the car has not come within `trigger_m`. None waits for the whole run.
    """

    behavior: WalkerBehavior = WalkerBehavior.CROSS
    trigger_m: float | None = None
    speed_mps: float | None = None
    against_traffic: bool = False
    start_off_m: float | None = None
    give_up_s: float | None = None


@dataclass(frozen=True)
class TrafficCar:
    """A vehicle other than the car, with everything that was drawn for it.

    Attributes:
        position: Where it starts.
        blueprint: The CARLA vehicle blueprint.
        speed_factor: Its cruise speed, as a share of the speed limit.
        itinerary: The ids of the segments it drives, in order, from the one it starts on.
    """

    position: SegmentPosition
    blueprint: str
    speed_factor: float
    itinerary: tuple[str, ...]


@dataclass(frozen=True)
class EventSpawn:
    """One occurrence of an event: where on the map, and when in simulation time, it starts.

    Attributes:
        position: Where it happens. For a red-light runner, the start of the
            junction lane it enters.
        motion: For a pedestrian, how it moves. None crosses the lane at its
            start time at the configured speed.
        vehicle: For a red-light runner, the car that runs the light. It
            starts upstream of `position`.
        trigger_s: For a red-light runner that waits for the car: it runs
            its light once the car is this many seconds from the junction
            at its speed, with a light that lets the car in. None runs the
            first red from its start time.
        give_up_s: A waiting runner runs the next red anyway this long
            after its start time.
    """

    hazard_id: str
    position: SegmentPosition
    start_s: float
    motion: PedestrianMotion | None = None
    vehicle: TrafficCar | None = None
    trigger_s: float | None = None
    give_up_s: float | None = None


@dataclass(frozen=True)
class ParkedVehicle:
    """A vehicle that stands still at the roadside for the whole run, placed by hand.

    It faces the lane's driving direction. Its footprint is stored with it, so
    that what it hides from the driver can be worked out without the simulator.

    Attributes:
        position: The point of the lane its center is beside.
        right_m: How far to the right of the lane center its center is.
        blueprint: The CARLA vehicle blueprint.
        half_length_m: Half its length, along the lane.
        half_width_m: Half its width, across the lane.
    """

    position: SegmentPosition
    right_m: float
    blueprint: str = CONFIG.world.parked.blueprint
    half_length_m: float = CONFIG.world.parked.half_length_m
    half_width_m: float = CONFIG.world.parked.half_width_m


@dataclass(frozen=True)
class WorldHazardSpawns:
    """Everything one roll produced.

    Attributes:
        graph_id: The road graph the spawns were rolled on.
        probabilities_hash: The forecast hash of that graph when they were rolled.
        duration_s: The length of simulation time the events were rolled for.
        events: The event starts, in time order.
        sun: The sun, or None for a world with no time of day.
        parked: Vehicles placed by hand that stand still for the whole run.
        traffic_level: The share of the forecast traffic density that this run has.
        traffic: The traffic cars, which all exist when the run starts.
        signal_leads: (junction id, seconds) pairs: how long the traffic lights
            of each junction have run when the car starts. Empty when every
            junction starts at the start of its cycle.
    """

    graph_id: str
    probabilities_hash: str
    seed: int
    duration_s: float
    conditions: tuple[ConditionSpawn, ...]
    events: tuple[EventSpawn, ...]
    sun: SunGlare | None = None
    parked: tuple[ParkedVehicle, ...] = ()
    schema_version: int = CONFIG.schema_version
    traffic_level: float = 1.0
    traffic: tuple[TrafficCar, ...] = ()
    signal_leads: tuple[tuple[int, float], ...] = ()

    def condition_severity(self, hazard: Hazard | str) -> float:
        """The condition's severity this run, or 0 if it is not present."""
        wanted = hazard_id_of(hazard)
        for spawn in self.conditions:
            if spawn.hazard_id == wanted:
                return spawn.severity
        return 0.0

    def events_of(self, hazard: Hazard | str) -> list[EventSpawn]:
        wanted = hazard_id_of(hazard)
        return [spawn for spawn in self.events if spawn.hazard_id == wanted]

    def events_on(self, segment_id: str) -> list[EventSpawn]:
        return [spawn for spawn in self.events if spawn.position.segment_id == segment_id]

    def hazard_ids(self) -> set[str]:
        traffic = {TRAFFIC} if self.traffic else set()
        return {spawn.hazard_id for spawn in self.conditions + self.events} | traffic

    def to_dict(self) -> dict:
        """The spawns as plain data.

        Fields added after the first files were written are left out while unset,
        so that files written before them keep their saved form: an event's
        motion, vehicle, trigger time and give-up time, a motion's start offset and give-up time, the parked
        vehicles, the traffic with its level, and the signal leads.
        """
        data = asdict(self)
        if not data["signal_leads"]:
            del data["signal_leads"]
        if not data["traffic"]:
            del data["traffic"]
            del data["traffic_level"]
        for event in data["events"]:
            if event["vehicle"] is None:
                del event["vehicle"]
            for key in ("trigger_s", "give_up_s"):
                if event[key] is None:
                    del event[key]
            motion = event["motion"]
            if motion is None:
                del event["motion"]
            else:
                for key in ("start_off_m", "give_up_s"):
                    if motion[key] is None:
                        del motion[key]
        if not data["parked"]:
            del data["parked"]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> WorldHazardSpawns:
        """Build spawns from the output of `to_dict`.

        Raises:
            RoadGraphError: If a field is missing or unknown.
        """
        try:
            fields = dict(data)
            fields["conditions"] = tuple(ConditionSpawn(**raw) for raw in data["conditions"])
            fields["events"] = tuple(_event_from_dict(raw) for raw in data["events"])
            fields["sun"] = SunGlare(**data["sun"]) if data.get("sun") else None
            fields["parked"] = tuple(_parked_from_dict(raw) for raw in data.get("parked", ()))
            fields["traffic"] = tuple(_traffic_car_from_dict(raw) for raw in data.get("traffic", ()))
            fields["signal_leads"] = tuple((int(junction), float(lead)) for junction, lead in data.get("signal_leads", ()))
            return cls(**fields)
        except (KeyError, TypeError) as error:
            raise RoadGraphError(f"malformed hazard spawns: {error}") from None

    def save(self, path: str | Path) -> None:
        write_json(path, self.to_dict())

    @classmethod
    def load(cls, path: str | Path) -> WorldHazardSpawns:
        return cls.from_dict(read_json(path))


def _event_from_dict(raw: dict) -> EventSpawn:
    motion = None
    if raw.get("motion"):
        fields = dict(raw["motion"])
        fields["behavior"] = WalkerBehavior(fields["behavior"])
        motion = PedestrianMotion(**fields)
    vehicle = _traffic_car_from_dict(raw["vehicle"]) if raw.get("vehicle") else None
    return EventSpawn(raw["hazard_id"], SegmentPosition(**raw["position"]), raw["start_s"], motion, vehicle,
                      raw.get("trigger_s"), raw.get("give_up_s"))


def _traffic_car_from_dict(raw: dict) -> TrafficCar:
    return TrafficCar(SegmentPosition(**raw["position"]), raw["blueprint"], raw["speed_factor"],
                      tuple(raw["itinerary"]))


def _parked_from_dict(raw: dict) -> ParkedVehicle:
    fields = dict(raw)
    fields["position"] = SegmentPosition(**raw["position"])
    return ParkedVehicle(**fields)
