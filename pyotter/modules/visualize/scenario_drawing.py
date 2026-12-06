"""The pieces of the scenario figure: one route over one roll, on one map."""

from __future__ import annotations

from ...core.models.world_hazard_library import Hazard
from ...core.models.world_road_graph import WorldRoadGraph
from ..planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ..world.models.world_hazard_spawns import WorldHazardSpawns
from .planner_drawing import route_text
from .utilities import THEME, hue_ramp
from .world_drawing import clock, traffic_points


def draw_rolled_starts(axes, graph: WorldRoadGraph, spawns: WorldHazardSpawns, events: list[tuple[int, Hazard]],
                       tools) -> list:
    """Draw a dot at each start of each event, in the event's hue.

    Returns:
        One legend handle per event, carrying how many times it started.
    """
    handles = []
    for index, hazard in events:
        _, solid, _ = hue_ramp(index)
        starts = spawns.events_of(hazard)
        points = [graph.get_segment(start.position.segment_id).point_at(start.position.offset_m) for start in starts]
        axes.scatter([point[0] for point in points], [point[1] for point in points], s=30, color=solid,
                     edgecolors=THEME.surface, linewidths=0.8, zorder=4)
        handles.append(tools.Line2D([], [], color=solid, marker="o", linestyle="none", markersize=6,
                                    label=f"{hazard.id}: {len(starts)} starts"))
    return handles


def draw_rolled_traffic(axes, graph: WorldRoadGraph, spawns: WorldHazardSpawns, tools) -> list:
    """Draw a small dot where each traffic car starts.

    Returns:
        The legend handle for the traffic, or nothing for a roll without any.
    """
    points = traffic_points(graph, spawns)
    if not points:
        return []
    axes.scatter([x for x, _ in points], [y for _, y in points], s=12, color=THEME.ink_muted,
                 edgecolors=THEME.surface, linewidths=0.5, zorder=3)
    return [tools.Line2D([], [], color=THEME.ink_muted, marker="o", linestyle="none", markersize=4,
                         label=f"traffic: {len(points)} cars at the start")]


def scenario_lines(route: PlannerComputedWaypoints, spawns: WorldHazardSpawns,
                   time_of_day_h: float | None) -> list[str]:
    """The map's subtitle: the route in short, then the weather this roll brought."""
    rolled = [f"{condition.hazard_id} {condition.severity:.2f} ({condition.level})" for condition in spawns.conditions]
    weather = " · ".join(rolled) if rolled else "no conditions"
    if time_of_day_h is not None:
        weather += f" · {clock(time_of_day_h)}"
    return [f"{route_text(route)} · predicted penalty {route.predicted_penalty:.1f}",
            f"seed {spawns.seed} · {weather}"]


def draw_planned_arrival(axes, route: PlannerComputedWaypoints) -> None:
    """Mark on the timeline when the route plans to arrive, so that the starts during the drive stand out."""
    axes.axvline(route.estimated_time_s, color=THEME.ink, linewidth=1.2, linestyle="--")
    axes.annotate("planned arrival", xy=(route.estimated_time_s, 0.0), xycoords=("data", "axes fraction"),
                  xytext=(4, 3), textcoords="offset points", color=THEME.ink_secondary, fontsize=8.5,
                  ha="left", va="bottom", zorder=5,
                  bbox={"facecolor": THEME.surface, "edgecolor": "none", "pad": 1.0, "alpha": 0.9})
