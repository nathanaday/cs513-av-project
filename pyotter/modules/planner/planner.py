"""Route and speed search over a world road graph and its hazard forecast.

The planner reads the forecast on the graph and nothing else. It never sees the
hazards rolled for a run.
"""

from __future__ import annotations

import math
from dataclasses import replace

from ...core.models.world_hazard_library import LOW_VISIBILITY
from ...core.models.world_road_graph import SegmentPosition, WorldRoadGraph
from ...core.utilities.bends import speed_change_loss_s
from ...core.utilities.config import CONFIG
from ...core.utilities.sun import expected_visibility_loss
from .models.planner_computed_waypoints import PlannerComputedWaypoints, RouteStep
from .models.planner_config import PlannerConfig
from .models.route_mode import RouteMode
from .utilities import (
    PlanningError,
    TrafficTime,
    build_edges,
    cheapest_path,
    check_config,
    check_limits_verified,
    check_number,
    check_position,
    price_step,
    traffic_times,
)

SHORTEST_STEP_M = 1e-9


class Planner:
    @staticmethod
    def hazard_scores(graph: WorldRoadGraph, config: PlannerConfig | None = None) -> dict[str, float]:
        """Reduce the forecast to one weighted number per segment, which is all the pricing reads.

        A segment's event score is each event's chance per second there times
        its weight, counted per `planner.exposure_length_m` meters of lane: it
        is multiplied by that length over the segment's length. An event starts
        at a random point along its segment, so this follows how dense the
        events are, and a road scores the same however it is cut into segments.
        An event that can wait for the car counts more: its chance is
        multiplied by 1 plus `planner.ahead_factor` times its ahead probability.

        The conditions make that score larger: it is multiplied by 1 plus the
        expected severity of every condition other than low visibility, plus the
        expected visibility loss on that lane (rain or fog, and the sun's
        glare), each times its weight. A condition makes an event more dangerous
        but is no risk on its own, so a segment with no event scores 0.

        Args:
            graph: The world, with its forecast.
            config: The tuning, for the weights. Defaults to `PlannerConfig()`.

        Returns:
            The score by segment id.
        """
        config = config or PlannerConfig()
        visibility_loss = expected_visibility_loss(graph)
        everywhere = 0.0
        for hazard_id, forecast in graph.conditions.items():
            if hazard_id != LOW_VISIBILITY:
                everywhere += config.weight(hazard_id) * forecast.expected_severity()
        scores = {}
        for sid, segment in graph.segments.items():
            events = sum(
                config.weight(item.hazard_id) * item.probability
                * (1.0 + CONFIG.planner.ahead_factor * item.ahead_probability)
                for item in segment.hazard_probabilities
            )
            events *= CONFIG.planner.exposure_length_m / segment.length_m
            scores[sid] = events * (1.0 + everywhere + config.weight(LOW_VISIBILITY) * visibility_loss[sid])
        return scores

    @staticmethod
    def route(origin: SegmentPosition, destination: SegmentPosition, graph: WorldRoadGraph, *,
              risk_scale: float = 1.0, mode: RouteMode | str = RouteMode.RISK_AWARE,
              config: PlannerConfig | None = None, require_verified_limits: bool = False) -> PlannerComputedWaypoints:
        """Choose the segments to drive and a target speed on each.

        Every mode plans with the same times. Forecast traffic lengthens the
        time on a road, by the chance that the car is held to the traffic's
        speed, and a traffic light in force adds its mean wait and a wait for
        the queue before it. See `planner.traffic` in `config.yaml`. Traffic
        costs time only: it does not change the predicted penalty. A bend
        that the car cannot take at the chosen speed lengthens the time
        too, and the first and last steps count speeding up from rest and
        stopping. See `planner.speed_changes`.

        Args:
            origin: Where the route starts.
            destination: Where the route ends.
            graph: The world, with its forecast.
            risk_scale: The weight of the predicted penalty against time, in
                the risk-aware mode. The other modes ignore it.
            mode: How the route is chosen. See `RouteMode`.
            config: The tuning. Defaults to `PlannerConfig()`.
            require_verified_limits: Whether to refuse a graph with a speed
                limit that was not read from the simulator.

        Returns:
            The route, with a target speed on each stretch.

        Raises:
            PlanningError: If an input is invalid, or no legal route exists.
        """
        config = config or PlannerConfig()
        mode = _route_mode(mode)
        check_number(risk_scale, "risk scale")
        check_position(origin, "origin", graph)
        check_position(destination, "destination", graph)
        check_config(config)
        if require_verified_limits:
            check_limits_verified(graph)

        if mode is not RouteMode.RISK_AWARE:
            risk_scale = 0.0
        scores = Planner.hazard_scores(graph, config)
        traffic = traffic_times(graph)
        edges = build_edges(graph, origin, destination, scores, risk_scale, config, traffic)
        steps = [step for step in cheapest_path(edges) if step.distance_m > SHORTEST_STEP_M]
        if mode is RouteMode.CAUTIOUS:
            # Capping the speed after the search keeps the cautious route on the naive route.
            steps = [_capped(step, graph, config, traffic[step.segment_id]) for step in steps]
        steps = _from_rest_to_rest(steps)
        return PlannerComputedWaypoints(
            graph_id=graph.graph_id,
            forecast_hash=graph.forecast_hash(),
            origin=origin,
            destination=destination,
            mode=mode,
            risk_scale=float(risk_scale),
            config=config,
            steps=tuple(steps),
        )


def _route_mode(mode: RouteMode | str) -> RouteMode:
    try:
        return RouteMode(mode)
    except ValueError:
        known = ", ".join(known_mode.value for known_mode in RouteMode)
        raise PlanningError(f"unknown mode: {mode}; use one of {known}") from None


def _from_rest_to_rest(steps: list[RouteStep]) -> list[RouteStep]:
    """The same steps, with the time the car loses speeding up from rest on the first and stopping on the last."""
    if not steps:
        return steps
    changes = CONFIG.planner.speed_changes
    first, last = steps[0], steps[-1]
    start_s = speed_change_loss_s(first.target_speed_kmh / 3.6, 0.0, math.inf, changes.speeding_up_mps2)
    stop_s = speed_change_loss_s(last.target_speed_kmh / 3.6, 0.0, changes.slowing_mps2, math.inf)
    steps = list(steps)
    steps[0] = replace(first, estimated_time_s=first.estimated_time_s + start_s)
    steps[-1] = replace(steps[-1], estimated_time_s=steps[-1].estimated_time_s + stop_s)
    return steps


def _capped(step: RouteStep, graph: WorldRoadGraph, config: PlannerConfig, traffic: TrafficTime) -> RouteStep:
    """The same stretch, priced again at the cautious speed or the segment's limit, whichever is lower."""
    segment = graph.segments[step.segment_id]
    speed_kmh = min(config.cautious_speed_kmh, segment.speed_limit_kmh)
    return price_step(segment, step.start_offset_m, step.end_offset_m, speed_kmh, step.hazard_score, config, traffic)
