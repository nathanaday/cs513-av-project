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
    """

    name: str | None
    forecast_hash: str
    map_name: str
    segments: int
    junctions: int
    time_of_day_h: float | None
    conditions: tuple[ConditionForecast, ...]
    events: tuple[EventForecast, ...]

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
        )


def _event_forecast(graph: WorldRoadGraph, hazard_id: str) -> EventForecast:
    segments = [segment for segment in graph.get_segments() if segment.hazard_probability(hazard_id) > 0.0]
    junction_ids = sorted({segment.junction_id for segment in segments if segment.in_junction})
    starts_per_s = sum(segment.hazard_probability(hazard_id) for segment in segments)
    return EventForecast(hazard_id, len(segments), tuple(junction_ids), starts_per_s)
