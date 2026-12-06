"""World hazard probability: a whole forecast in a few numbers, to put on a road graph.

The named forecasts in `config.yaml` (`world.forecasts`) are the scenario set:
the same map under conditions from almost no risk to very dangerous.
"""

from __future__ import annotations

import copy
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from ....core.models.world_hazard_library import PEDESTRIAN, RED_LIGHT_RUNNER
from ....core.models.world_road_graph import (
    ConditionForecast, RoadGraphError, RoadSegment, WorldRoadGraph, severity_of_level,
)
from ....core.utilities.config import CONFIG
from ....core.utilities.json_file import read_json, write_json

FORECASTS = CONFIG.world.forecasts
PEDESTRIANS = CONFIG.world.pedestrians


@dataclass(frozen=True)
class WorldHazardProbability:
    """A recipe for a world's forecast.

    Attributes:
        name: What the forecast is called, such as "heavy-rain".
        pedestrians_per_km_s: Pedestrian starts per second on each kilometer of lane.
        junction_factor: How many times busier a lane inside a junction is.
            The crosswalks are at the junctions.
        hotspots: (junction id, factor) pairs for junctions busier still. The
            factor multiplies the junction factor.
        signal_lead_s: When the car starts, the traffic lights of each
            junction have already run for a time drawn evenly from 0 to this,
            so each run meets each junction in a phase of its own. With 0
            every junction of every run starts at the start of its cycle.
            Needs signals, and a map whose light cycles are known.
        road_hotspots: (road id, factor) pairs for roads outside junctions
            with more pedestrians, as where people cross mid-block. The road
            id is the OpenDRIVE road, the number after "r" in a segment id,
            and the factor applies to every lane of it.
        conditions: The condition forecasts for the whole world.
        time_of_day_h: Hours from midnight, or None for a world with no sun.
        ahead_on_road: The chance that a pedestrian outside a junction waits
            for the car instead of crossing right away.
        ahead_in_junction: The same, in a junction.
        signals: Whether the map's traffic lights are in force: the car stops
            at red. Required with traffic or red-light runners.
        traffic_per_km: Traffic cars per km of lane, on every lane.
        traffic_hotspots: (junction id, factor) pairs for junctions with more
            traffic: the factor multiplies the density on the junction's lanes
            and on the roads into and out of it, as far as the next junction.
        traffic_variability: A run's traffic level is drawn evenly from 1 plus
            or minus this.
        red_light_runs_per_junction_s: Red-light runners entering each
            junction with traffic lights, per second. The junction's
            light-controlled lanes share it evenly.
        runner_hotspots: (junction id, factor) pairs for junctions with more
            red-light runners.
        runners_ahead: The chance that a red-light runner waits for the car:
            it runs its light when the car is about to enter the junction.
    """

    name: str
    pedestrians_per_km_s: float = 0.0
    junction_factor: float = 1.0
    hotspots: tuple[tuple[int, float], ...] = ()
    conditions: tuple[ConditionForecast, ...] = ()
    time_of_day_h: float | None = None
    ahead_on_road: float = PEDESTRIANS.ahead_on_road
    ahead_in_junction: float = PEDESTRIANS.ahead_in_junction
    signals: bool = False
    traffic_per_km: float = 0.0
    traffic_hotspots: tuple[tuple[int, float], ...] = ()
    traffic_variability: float = 0.0
    red_light_runs_per_junction_s: float = 0.0
    runner_hotspots: tuple[tuple[int, float], ...] = ()
    road_hotspots: tuple[tuple[int, float], ...] = ()
    signal_lead_s: float = 0.0
    runners_ahead: float = 0.0

    def __post_init__(self) -> None:
        factors = [self.pedestrians_per_km_s, self.junction_factor]
        factors += [factor for _, factor in self.hotspots + self.road_hotspots]
        if any(not math.isfinite(value) or value < 0.0 for value in factors):
            raise RoadGraphError(f"{self.name}: pedestrian rates and factors must be 0 or more")
        if not all(0.0 <= value <= 1.0 for value in (self.ahead_on_road, self.ahead_in_junction, self.runners_ahead)):
            raise RoadGraphError(f"{self.name}: ahead probabilities must be between 0 and 1")
        rates = [self.traffic_per_km, self.red_light_runs_per_junction_s]
        rates += [factor for _, factor in self.traffic_hotspots + self.runner_hotspots]
        if any(not math.isfinite(value) or value < 0.0 for value in rates):
            raise RoadGraphError(f"{self.name}: traffic and red-light-runner rates and factors must be 0 or more")
        if not 0.0 <= self.traffic_variability <= 1.0:
            raise RoadGraphError(f"{self.name}: traffic variability must be between 0 and 1")
        if (self.traffic_per_km > 0.0 or self.red_light_runs_per_junction_s > 0.0) and not self.signals:
            raise RoadGraphError(f"{self.name}: traffic and red-light runners need signals")
        if not math.isfinite(self.signal_lead_s) or self.signal_lead_s < 0.0 or (self.signal_lead_s and not self.signals):
            raise RoadGraphError(f"{self.name}: the signal lead must be 0 or more, and needs signals")

    def pedestrian_probability(self, segment: RoadSegment) -> float:
        """The chance per second that a pedestrian starts on a segment.

        Starts arrive at a steady rate, so the chance that at least one starts
        within a second is 1 - exp(-rate). A longer lane gets more of them.
        """
        rate = self.pedestrians_per_km_s * segment.length_m / 1000.0
        if segment.in_junction:
            rate *= self.junction_factor * dict(self.hotspots).get(segment.junction_id, 1.0)
        else:
            rate *= dict(self.road_hotspots).get(segment.road_id, 1.0)
        return 1.0 - math.exp(-rate)

    def ahead_probability(self, segment: RoadSegment) -> float:
        """The chance that a pedestrian on this segment waits for the car."""
        return self.ahead_in_junction if segment.in_junction else self.ahead_on_road

    def traffic_densities(self, graph: WorldRoadGraph) -> dict[str, float]:
        """The traffic density of each segment, in cars per km of lane, by segment id.

        A hotspot's factor applies to the junction's lanes and to the roads
        into and out of it, as far as the next junction. Where two hotspots
        meet, the larger factor applies.
        """
        factors: dict[str, float] = {}
        predecessors = graph.predecessors()
        for junction_id, factor in self.traffic_hotspots:
            for lane in graph.segments_in_junction(junction_id):
                around = [lane.id]
                around += _road_from(lane.id, lambda sid: graph.get_segment(sid).successors, graph)
                around += _road_from(lane.id, lambda sid: predecessors[sid], graph)
                for sid in around:
                    factors[sid] = max(factors.get(sid, 0.0), factor)
        return {sid: self.traffic_per_km * factors.get(sid, 1.0) for sid in graph.segments}

    def runner_probability(self, graph: WorldRoadGraph, segment: RoadSegment) -> float:
        """The chance per second that a red-light runner enters a segment.

        Only a junction lane with a traffic light has one. The junction's rate
        is shared evenly by its light-controlled lanes.
        """
        if not graph.has_signal(segment.id):
            return 0.0
        rate = self.red_light_runs_per_junction_s * dict(self.runner_hotspots).get(segment.junction_id, 1.0)
        return 1.0 - math.exp(-rate / len(graph.signal_lanes_in(segment.junction_id)))

    def apply(self, graph: WorldRoadGraph) -> None:
        """Replace the graph's forecast with this one.

        Raises:
            RoadGraphError: If a hotspot is not a junction of the graph, a
                road hotspot is not a road outside its junctions, a value is
                out of range, or signals are wanted on a map with no known
                traffic lights.
        """
        for junction_id, _ in self.hotspots + self.traffic_hotspots + self.runner_hotspots:
            graph.get_junction(junction_id)
        roads = {segment.road_id for segment in graph.get_segments() if not segment.in_junction}
        for road_id, _ in self.road_hotspots:
            if road_id not in roads:
                raise RoadGraphError(f"{self.name}: road {road_id} is not a road outside the junctions")
        graph.clear_hazard_probabilities()
        graph.set_signals(self.signals)
        graph.set_signal_lead(self.signal_lead_s)
        densities = self.traffic_densities(graph) if self.traffic_per_km > 0.0 else {}
        graph.traffic_variability = self.traffic_variability if densities else 0.0
        for segment in graph.get_segments():
            segment.traffic_per_km = densities.get(segment.id, 0.0)
            probability = self.pedestrian_probability(segment)
            if probability > 0.0:
                segment.assign_hazard_probability([(PEDESTRIAN, probability, self.ahead_probability(segment))])
            runner = self.runner_probability(graph, segment)
            if runner > 0.0:
                segment.assign_hazard_probability([(RED_LIGHT_RUNNER, runner, self.runners_ahead)])
        for forecast in self.conditions:
            graph.set_condition(forecast.hazard_id, probability=forecast.probability,
                                severity=forecast.severity, variability=forecast.variability)
        graph.set_time_of_day(self.time_of_day_h)

    def to_dict(self) -> dict:
        """The recipe as plain data. The traffic, signal, runner and road hotspot fields are left out while unset."""
        data = asdict(self)
        for key in ("signals", "traffic_per_km", "traffic_hotspots", "traffic_variability",
                    "red_light_runs_per_junction_s", "runner_hotspots", "road_hotspots", "signal_lead_s",
                    "runners_ahead"):
            if not data[key]:
                del data[key]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> WorldHazardProbability:
        """Build a forecast from the output of `to_dict`.

        Raises:
            RoadGraphError: If a field is missing or unknown.
        """
        try:
            fields = dict(data)
            fields["hotspots"] = tuple((int(junction_id), float(factor)) for junction_id, factor in data["hotspots"])
            fields["conditions"] = tuple(ConditionForecast(**raw) for raw in data["conditions"])
            for key in ("traffic_hotspots", "runner_hotspots", "road_hotspots"):
                fields[key] = tuple((int(place_id), float(factor)) for place_id, factor in data.get(key, ()))
            return cls(**fields)
        except (KeyError, TypeError, ValueError) as error:
            raise RoadGraphError(f"malformed forecast: {error}") from None

    def save(self, path: str | Path) -> None:
        write_json(path, self.to_dict())

    @classmethod
    def load(cls, path: str | Path) -> WorldHazardProbability:
        return cls.from_dict(read_json(path))

    @staticmethod
    def names() -> list[str]:
        """The forecasts in `config.yaml`, from least risk to most."""
        return [name for name, _ in FORECASTS.items()]

    @classmethod
    def identify(cls, graph: WorldRoadGraph) -> str | None:
        """The named forecast that a graph carries, or None if it carries none of them.

        A forecast file stores the forecast on its graph but not the forecast's
        name. Each named forecast is applied to a copy of the graph, and the
        one whose forecast hash matches is the answer.
        """
        wanted = graph.forecast_hash()
        for name in cls.names():
            trial = copy.deepcopy(graph)
            try:
                cls.from_config(name).apply(trial)
            except RoadGraphError:
                continue
            if trial.forecast_hash() == wanted:
                return name
        return None

    @classmethod
    def from_config(cls, name: str) -> WorldHazardProbability:
        """The named forecast from `config.yaml`.

        Raises:
            RoadGraphError: If there is no forecast of that name.
        """
        values = dict(FORECASTS.items()).get(name)
        if values is None:
            raise RoadGraphError(f"unknown forecast: {name}; use one of {', '.join(cls.names())}")
        return cls.from_settings(name, values)

    @classmethod
    def from_settings(cls, name: str, values) -> WorldHazardProbability:
        """A forecast from settings written as the named forecasts of `config.yaml` are.

        Args:
            name: What to call the forecast.
            values: A section of a settings file read by `load_config`.
        """
        settings = dict(values.items())
        hotspots = settings.get("hotspots")
        conditions = settings.get("conditions")
        traffic_hotspots = settings.get("traffic_hotspots")
        runner_hotspots = settings.get("runner_hotspots")
        return cls(
            name=name,
            pedestrians_per_km_s=float(settings.get("pedestrians_per_km_s", 0.0)),
            junction_factor=float(settings.get("junction_factor", 1.0)),
            hotspots=tuple((int(key), float(factor)) for key, factor in hotspots.items()) if hotspots else (),
            conditions=tuple(_condition(key, raw) for key, raw in conditions.items()) if conditions else (),
            time_of_day_h=settings.get("time_of_day_h"),
            ahead_on_road=float(settings.get("ahead_on_road", PEDESTRIANS.ahead_on_road)),
            ahead_in_junction=float(settings.get("ahead_in_junction", PEDESTRIANS.ahead_in_junction)),
            signals=bool(settings.get("signals", False)),
            traffic_per_km=float(settings.get("traffic_per_km", 0.0)),
            traffic_hotspots=_factors(traffic_hotspots),
            traffic_variability=float(settings.get("traffic_variability", 0.0)),
            red_light_runs_per_junction_s=float(settings.get("red_light_runs_per_junction_s", 0.0)),
            runner_hotspots=_factors(runner_hotspots),
            road_hotspots=_factors(settings.get("road_hotspots")),
            signal_lead_s=float(settings.get("signal_lead_s", 0.0)),
            runners_ahead=float(settings.get("runners_ahead", 0.0)),
        )


def _factors(raw) -> tuple[tuple[int, float], ...]:
    """(junction or road id, factor) pairs from a mapping in `config.yaml`, or none."""
    return tuple((int(key), float(factor)) for key, factor in raw.items()) if raw else ()


def _road_from(lane_id: str, neighbors, graph: WorldRoadGraph) -> list[str]:
    """The road segments reached from a junction lane in one direction, as far as the next junction."""
    found = []
    pending = list(neighbors(lane_id))
    while pending:
        sid = pending.pop()
        if sid in found or graph.get_segment(sid).in_junction:
            continue
        found.append(sid)
        pending.extend(neighbors(sid))
    return found


def _condition(hazard_id: str, raw) -> ConditionForecast:
    """A condition forecast from its entry in `config.yaml`, where severity may be a level name."""
    severity = raw.severity
    if isinstance(severity, str):
        severity = severity_of_level(severity)
    variability = dict(raw.items()).get("variability", 0.0)
    return ConditionForecast(hazard_id, float(raw.probability), float(severity), float(variability))
