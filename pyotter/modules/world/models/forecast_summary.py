"""Forecast summary: what the forecast on a road graph amounts to, in a few numbers."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.models.world_road_graph import ConditionForecast, WorldRoadGraph
from .world_hazard_probability import WorldHazardProbability


@dataclass(frozen=True)
class EventForecast:
    """One event across the whole map.

    Attributes:
        hazard_id: The event.
        segments: How many segments it may start on.
        junction_ids: The junctions that hold any of those segments, in order.
        starts_per_s: The expected starts per second across the map, the sum
            of every segment's chance per second.
    """

    hazard_id: str
    segments: int
    junction_ids: tuple[int, ...]
    starts_per_s: float


@dataclass(frozen=True)
class TrafficForecast:
    """Traffic across the whole map.

    Attributes:
        cars: The traffic cars expected at the start of a run.
        per_km: The mean density over the lanes outside junctions, in cars per km.
        peak_per_km: The highest density on any lane.
        busy_junction_ids: The junctions that hold a lane with more than the lowest density, in order.
        variability: How far either side of 1 a run's traffic level may fall.
    """

    cars: float
    per_km: float
    peak_per_km: float
    busy_junction_ids: tuple[int, ...]
    variability: float


@dataclass(frozen=True)
class ForecastSummary:
    """A forecast, summarized.

    Attributes:
        name: The named forecast in `config.yaml` that the graph carries, or None.
        forecast_hash: The graph's forecast hash.
        map_name: The map.
        segments: How many segments the map has.
        junctions: How many junctions the map has.
        time_of_day_h: Hours from midnight, or None for a world with no sun.
        conditions: The condition forecasts, by hazard id.
        events: One entry per event, by hazard id.
        signals: Whether the traffic lights are in force.
        traffic: The traffic, or None for a world without any.
    """

    name: str | None
    forecast_hash: str
    map_name: str
    segments: int
    junctions: int
    time_of_day_h: float | None
    conditions: tuple[ConditionForecast, ...]
    events: tuple[EventForecast, ...]
    signals: bool = False
    traffic: TrafficForecast | None = None

    @classmethod
    def of(cls, graph: WorldRoadGraph) -> ForecastSummary:
        conditions = tuple(graph.conditions[hazard_id] for hazard_id in sorted(graph.conditions))
        events = tuple(_event_forecast(graph, hazard_id) for hazard_id in sorted(graph.event_ids()))
        return cls(
            name=WorldHazardProbability.identify(graph),
            forecast_hash=graph.forecast_hash(),
            map_name=graph.map_name,
            segments=len(graph.segments),
            junctions=len(graph.junctions),
            time_of_day_h=graph.time_of_day_h,
            conditions=conditions,
            events=events,
            signals=graph.signals,
            traffic=_traffic_forecast(graph) if graph.has_traffic() else None,
        )


def _traffic_forecast(graph: WorldRoadGraph) -> TrafficForecast:
    roads = [segment for segment in graph.get_segments() if not segment.in_junction]
    cars = sum(segment.traffic_per_km * segment.length_m / 1000.0 for segment in roads)
    road_km = sum(segment.length_m for segment in roads) / 1000.0
    densities = [segment.traffic_per_km for segment in graph.get_segments()]
    busy = {segment.junction_id for segment in graph.get_segments()
            if segment.in_junction and segment.traffic_per_km > min(densities)}
    return TrafficForecast(cars, cars / road_km, max(densities), tuple(sorted(busy)), graph.traffic_variability)


def _event_forecast(graph: WorldRoadGraph, hazard_id: str) -> EventForecast:
    segments = [segment for segment in graph.get_segments() if segment.hazard_probability(hazard_id) > 0.0]
    junction_ids = sorted({segment.junction_id for segment in segments if segment.in_junction})
    starts_per_s = sum(segment.hazard_probability(hazard_id) for segment in segments)
    return EventForecast(hazard_id, len(segments), tuple(junction_ids), starts_per_s)
