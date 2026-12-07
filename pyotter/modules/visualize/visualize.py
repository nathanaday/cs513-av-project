"""Every figure pyotter draws: the map, the forecast, a roll, planned routes, a scenario, and driven runs."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from ...core.models.world_hazard_library import LOW_VISIBILITY, HazardKind, WorldHazardLibrary
from ...core.models.world_road_graph import RoadGraphError, WorldRoadGraph
from ...core.models.driving_safety_req import DrivingSafetyReq
from ..driver.driver import Driver
from ..driver.models.driving_safety_evaluation import DrivingSafetyEvaluation
from ..driver.models.driving_scenario import DrivingScenario
from ..driver.models.driving_scenario_telemetry import DrivingScenarioTelemetry
from ..planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ..planner.planner import PlanningError
from ..world.models.world_hazard_spawns import WorldHazardSpawns
from .driver_drawing import (
    checked_runs,
    draw_acceleration,
    draw_close_calls,
    draw_controls,
    draw_gap,
    draw_gap_ahead,
    draw_requirement,
    draw_speed,
    panel_figure,
    run_facts,
    time_chart,
    verdict_text,
)
from ..driver.hood_video import overlay, overlay_video_path, video_frames, video_size
from .hud_drawing import HudPainter
from .replay_drawing import (
    blueprint,
    log_car,
    log_evaluation,
    log_events,
    log_map,
    log_parked,
    log_requirements,
    log_road_users,
    log_route,
    log_signals,
    rerun_tools,
)
from .planner_drawing import draw_event_key, draw_route, draw_route_map, draw_speed_profiles, route_name
from .scenario_drawing import draw_planned_arrival, draw_rolled_starts, draw_rolled_traffic, scenario_lines
from .utilities import THEME, draw_lanes, hue_ramp, matplotlib_tools, scale_bar, style_map
from .world_drawing import (
    draw_condition,
    draw_event_starts,
    draw_junction_boxes,
    draw_lane_with_arrow,
    draw_sun_arrow,
    draw_timeline,
    draw_traffic_starts,
    forecast_map,
    label_anchor,
    shown_hazards,
)

if TYPE_CHECKING:
    from matplotlib.figure import Figure
    from PIL.Image import Image


class Visualize:
    @staticmethod
    def topology(graph: WorldRoadGraph, *, label_segments: bool = False, show_junctions: bool = True) -> Figure:
        """Draw the graph from above, in meters.

        Args:
            graph: The map.
            label_segments: Whether to make the figure larger and write each
                lane's segment id on it.
            show_junctions: Whether to outline each junction's bounding box and
                tag it with its id.

        Returns:
            The figure. Call `.savefig(path)` on it, or `pyplot.show()`.
        """
        pyplot, tools = matplotlib_tools("Visualize.topology")
        settings = THEME.topology
        size = settings.labelled_size_in if label_segments else settings.size_in
        dpi = settings.labelled_dpi if label_segments else settings.dpi
        figure, axes = pyplot.subplots(figsize=(size, size), dpi=dpi)
        if show_junctions:
            draw_junction_boxes(axes, graph, tools)
        placed_labels: list[tuple[float, float]] = []
        for segment in graph.get_segments():
            color = "tab:orange" if segment.in_junction else "tab:blue"
            draw_lane_with_arrow(axes, segment, color)
            if label_segments:
                x, y, angle = label_anchor(segment, placed_labels)
                axes.text(x, y, segment.id, fontsize=5.5, color=color, ha="center", va="center",
                          rotation=angle, rotation_mode="anchor",
                          bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.4, "alpha": 0.85})
        axes.plot([], [], color="tab:blue", label="road lane")
        axes.plot([], [], color="tab:orange", label="junction lane")
        if show_junctions and graph.junctions:
            axes.plot([], [], color="0.4", linestyle="--", linewidth=0.9, label="junction bounds")
        axes.legend(loc="upper right")
        axes.set_aspect("equal")
        axes.invert_yaxis()  # CARLA's frame is left-handed: +y is to the right of +x
        axes.set_xlabel("x (m)")
        axes.set_ylabel("y (m)")
        axes.set_title(graph.map_name)
        axes.grid(True, linewidth=0.3)
        return figure

    @staticmethod
    def hazards(graph: WorldRoadGraph, library: WorldHazardLibrary, *, show_junctions: bool = True,
                title: str = "") -> Figure:
        """Draw the forecast: one map per hazard, each with its own hue and scale.

        An event's map shades each segment by its chance per second. A
        condition's map shades the world by expected severity. The visibility
        map adds the low sun, lane by lane, by how directly each lane faces it.
        The traffic map shades each segment by its density.

        Args:
            graph: The world, with its forecast.
            library: The hazards the forecast may name.
            show_junctions: Whether to outline each junction's bounding box.
            title: What the forecast is called, shown in the figure's title.

        Returns:
            The figure.

        Raises:
            RoadGraphError: If the forecast is empty or disagrees with the library.
        """
        pyplot, tools = matplotlib_tools("Visualize.hazards")
        hazards = shown_hazards(graph, library)
        figure, axes_row = pyplot.subplots(1, len(hazards), figsize=(6.5 * len(hazards), 7.6), dpi=130,
                                           squeeze=False, facecolor=THEME.surface, layout="constrained")
        for axes, (index, hazard) in zip(axes_row[0], hazards):
            shown = forecast_map(graph, hazard)
            ramp = tools.LinearSegmentedColormap.from_list(hazard.id, hue_ramp(index))
            scale = tools.Normalize(vmin=0.0, vmax=shown.top)
            draw_lanes(axes, graph, shown.values, ramp, scale, show_junctions, tools, shown.shaded_above)
            if hazard.id == LOW_VISIBILITY:
                draw_sun_arrow(axes, graph.time_of_day_h)
            style_map(axes, hazard.id, shown.lines)
            scale_bar(figure, axes, scale, ramp, shown.unit, tools)
        heading = f"{graph.map_name}: {title} forecast" if title else f"{graph.map_name}: hazard forecast"
        figure.suptitle(heading, x=0.02, ha="left", fontsize=14, color=THEME.ink)
        return figure

    @staticmethod
    def spawns(graph: WorldRoadGraph, library: WorldHazardLibrary, spawns: WorldHazardSpawns, *,
               show_junctions: bool = True) -> Figure:
        """Draw what a roll produced: one map per hazard, and a timeline of event starts.

        On an event's map, each dot is one start. A condition's map shades the
        world by its severity this run. The visibility map adds the low sun,
        lane by lane, by how directly each lane faces it. The traffic map
        shades each segment by its forecast density, and each dot is where
        one traffic car starts.

        Args:
            graph: The world the spawns were rolled on.
            library: The hazards the forecast may name.
            spawns: The roll.
            show_junctions: Whether to outline each junction's bounding box.

        Returns:
            The figure.

        Raises:
            RoadGraphError: If the spawns were rolled from another map or forecast.
        """
        pyplot, tools = matplotlib_tools("Visualize.spawns")
        if spawns.graph_id != graph.graph_id or spawns.probabilities_hash != graph.forecast_hash():
            raise RoadGraphError("these spawns were rolled from a different map or a different forecast")
        hazards = shown_hazards(graph, library)
        events = [(index, hazard) for index, hazard in hazards if hazard.kind is HazardKind.EVENT]

        height = 8.0 + (1.6 if events else 0.0)
        figure = pyplot.figure(figsize=(6.5 * len(hazards), height), dpi=130, facecolor=THEME.surface,
                               layout="constrained")
        # Rows: the maps, each map's key, and one timeline across the figure when there are events.
        row_heights = [7.6, 0.16]
        if events:
            row_heights.append(0.35 + 0.35 * len(events))
        grid = figure.add_gridspec(len(row_heights), len(hazards), height_ratios=row_heights)
        for column, (index, hazard) in enumerate(hazards):
            axes = figure.add_subplot(grid[0, column])
            key_axes = figure.add_subplot(grid[1, column])
            if hazard.kind is HazardKind.EVENT:
                lines = draw_event_starts(axes, key_axes, graph, spawns, hazard, index, show_junctions, tools)
            elif hazard.kind is HazardKind.DENSITY:
                lines = draw_traffic_starts(figure, axes, key_axes, graph, spawns, index, show_junctions, tools)
            else:
                lines = draw_condition(figure, axes, key_axes, graph, spawns, hazard, index, show_junctions, tools)
            style_map(axes, hazard.id, lines)
        if events:
            draw_timeline(figure.add_subplot(grid[2, :]), spawns, events)
        figure.suptitle(f"{graph.map_name}: hazards rolled with seed {spawns.seed}", x=0.02, ha="left",
                        fontsize=14, color=THEME.ink)
        return figure

    @staticmethod
    def routes(graph: WorldRoadGraph, routes: PlannerComputedWaypoints | Iterable[PlannerComputedWaypoints], *,
               show_junctions: bool = True) -> Figure:
        """Draw one map per route, shaded by target speed, and every route's speed along its distance.

        A and B mark the origin and the destination. Segments where an event
        is forecast carry a wide pale band.

        Args:
            graph: The world the routes were planned on.
            routes: One route, or several to compare.
            show_junctions: Whether to outline each junction's bounding box.

        Returns:
            The figure.

        Raises:
            PlanningError: If there is no route, or one was planned on another map.
        """
        pyplot, tools = matplotlib_tools("Visualize.routes")
        routes = [routes] if isinstance(routes, PlannerComputedWaypoints) else list(routes)
        if not routes:
            raise PlanningError("no routes to draw")
        for route in routes:
            if route.graph_id != graph.graph_id:
                raise PlanningError("a route was planned on a different map")
        fastest = max(graph.segments[step.segment_id].speed_limit_kmh for route in routes for step in route.steps)
        ramp = tools.LinearSegmentedColormap.from_list("speed", hue_ramp(0))
        scale = tools.Normalize(vmin=0.0, vmax=fastest)

        figure = pyplot.figure(figsize=(6.5 * len(routes), 10.6), dpi=130, facecolor=THEME.surface,
                               layout="constrained")
        # Rows: the maps, the keys, and one speed chart across the figure.
        # At least two columns, so that a single map still has room under it for both keys.
        grid = figure.add_gridspec(3, max(len(routes), 2), height_ratios=(7.6, 0.16, 2.2))
        if len(routes) == 1:
            draw_route_map(figure.add_subplot(grid[0, :]), graph, routes[0], ramp, scale, show_junctions, tools)
        else:
            for column, route in enumerate(routes):
                draw_route_map(figure.add_subplot(grid[0, column]), graph, route, ramp, scale, show_junctions, tools)
        scale_bar(figure, figure.add_subplot(grid[1, 0]), scale, ramp, "target speed (km/h)", tools, own_axes=True)
        draw_event_key(figure.add_subplot(grid[1, 1]), tools)
        draw_speed_profiles(figure.add_subplot(grid[2, :]), graph, routes, fastest)
        figure.suptitle(f"{graph.map_name}: planned route from A to B", x=0.02, ha="left", fontsize=14,
                        color=THEME.ink)
        return figure

    @staticmethod
    def scenario(graph: WorldRoadGraph, library: WorldHazardLibrary, spawns: WorldHazardSpawns,
                 route: PlannerComputedWaypoints, *, show_junctions: bool = True) -> Figure:
        """Draw one drive's route over its roll: one map, and a timeline of event starts.

        The route is shaded by target speed, from A to B, and each event start
        is a dot in its event's hue. A small gray dot marks where each traffic
        car starts. The subtitle gives the weather the roll
        brought. On the timeline, a dashed line marks the planned arrival, so
        the starts that fall during the drive stand out.

        Args:
            graph: The world the spawns were rolled on and the route planned on.
            library: The hazards the forecast may name.
            spawns: The roll.
            route: The route.
            show_junctions: Whether to outline each junction's bounding box.

        Returns:
            The figure.

        Raises:
            RoadGraphError: If the spawns were rolled from another map or forecast.
            PlanningError: If the route was planned on another map.
        """
        pyplot, tools = matplotlib_tools("Visualize.scenario")
        if spawns.graph_id != graph.graph_id or spawns.probabilities_hash != graph.forecast_hash():
            raise RoadGraphError("these spawns were rolled from a different map or a different forecast")
        if route.graph_id != graph.graph_id:
            raise PlanningError("the route was planned on a different map")
        events = [(index, hazard) for index, hazard in shown_hazards(graph, library)
                  if hazard.kind is HazardKind.EVENT]
        fastest = max(graph.segments[step.segment_id].speed_limit_kmh for step in route.steps)
        ramp = tools.LinearSegmentedColormap.from_list("speed", hue_ramp(0))
        scale = tools.Normalize(vmin=0.0, vmax=fastest)

        width, height = THEME.card.scenario_size_in
        figure = pyplot.figure(figsize=(width, height), dpi=130, facecolor=THEME.surface, layout="constrained")
        # Rows: the map, its key (the speed scale and the events), and the timeline when there are events.
        row_heights = [7.6, 0.16]
        if events:
            row_heights.append(0.35 + 0.35 * len(events))
        # A key with more than two entries takes two thirds of the row from the speed scale.
        key_share = 2 if len(events) + bool(spawns.traffic) > 2 else 1
        grid = figure.add_gridspec(len(row_heights), 2, height_ratios=row_heights, width_ratios=(1, key_share))
        axes = figure.add_subplot(grid[0, :])
        draw_lanes(axes, graph, {}, ramp, scale, show_junctions, tools)
        draw_route(axes, graph, route, ramp, scale)
        handles = draw_rolled_traffic(axes, graph, spawns, tools)
        handles += draw_rolled_starts(axes, graph, spawns, events, tools)
        style_map(axes, route_name(route), scenario_lines(route, spawns, graph.time_of_day_h))
        scale_bar(figure, figure.add_subplot(grid[1, 0]), scale, ramp, "target speed (km/h)", tools, own_axes=True)
        key_axes = figure.add_subplot(grid[1, 1])
        key_axes.axis("off")
        if handles:
            key_axes.legend(handles=handles, loc="center", ncols=len(handles), frameon=False, fontsize=9,
                            labelcolor=THEME.ink_secondary)
        if events:
            timeline = figure.add_subplot(grid[2, :])
            draw_timeline(timeline, spawns, events)
            draw_planned_arrival(timeline, route)
        figure.suptitle(f"{graph.map_name}: the {route.mode.value} route through the hazards rolled with seed "
                        f"{spawns.seed}", x=0.02, ha="left", fontsize=14, color=THEME.ink)
        return figure

    @staticmethod
    def speed(telemetry: DrivingScenarioTelemetry | Iterable[DrivingScenarioTelemetry]) -> Figure:
        """Draw the speed of runs over time. The dashed line is the speed limit along the first run.

        Args:
            telemetry: One run, or several to compare.

        Returns:
            The figure.

        Raises:
            ValueError: If there is no run, or a run has no samples.
        """
        pyplot, _ = matplotlib_tools("Visualize.speed")
        runs = checked_runs(telemetry)
        figure, axes = time_chart(pyplot, runs, "Speed", "speed (km/h)")
        draw_speed(axes, runs)
        return figure

    @staticmethod
    def gap(telemetry: DrivingScenarioTelemetry | Iterable[DrivingScenarioTelemetry]) -> Figure:
        """Draw the gap to the nearest other road user over time, at its full range.

        A line breaks where no other road user is present. The dashed line is
        the minimum gap of the first run. A cross marks a collision.

        Args:
            telemetry: One run, or several to compare.

        Returns:
            The figure.

        Raises:
            ValueError: If there is no run, or a run has no samples.
        """
        pyplot, _ = matplotlib_tools("Visualize.gap")
        runs = checked_runs(telemetry)
        figure, axes = time_chart(pyplot, runs, "Gap to the nearest road user", "gap (m)")
        draw_gap(axes, runs)
        return figure

    @staticmethod
    def acceleration(telemetry: DrivingScenarioTelemetry | Iterable[DrivingScenarioTelemetry]) -> Figure:
        """Draw the acceleration of runs over time. Dashed lines are the limits of the first run.

        Below zero they are the comfort threshold and the car's braking limit on a dry road.

        Args:
            telemetry: One run, or several to compare.

        Returns:
            The figure.

        Raises:
            ValueError: If there is no run, or a run has no samples.
        """
        pyplot, _ = matplotlib_tools("Visualize.acceleration")
        runs = checked_runs(telemetry)
        figure, axes = time_chart(pyplot, runs, "Acceleration", "acceleration (m/s2)")
        draw_acceleration(axes, runs)
        return figure

    @staticmethod
    def requirements(telemetry: DrivingScenarioTelemetry | Iterable[DrivingScenarioTelemetry],
                     safety: DrivingSafetyReq | None = None) -> dict[str, Figure]:
        """Draw one figure per safety requirement: the value it limits over time, against its threshold.

        The dashed line is the threshold. On each run, an arrow from the
        threshold marks the moment of least margin and carries that margin:
        positive is the room that was left, and negative is how far past the
        threshold the run went. The legend gives each run's verdict.

        Args:
            telemetry: One run, or several to compare.
            safety: The limits to draw. Defaults to those the first run was driven with.

        Returns:
            The figures, by requirement name, in the order the requirements are checked.

        Raises:
            ValueError: If there is no run, or a run has no samples.
        """
        pyplot, _ = matplotlib_tools("Visualize.requirements")
        runs = checked_runs(telemetry)
        safety = safety or runs[0].driver.safety
        figures = {}
        for requirement in Driver.requirements(safety):
            label = f"f(t) ({requirement.unit})" if requirement.unit else "f(t)"
            figure, axes = time_chart(pyplot, runs, f"{requirement.name}: {requirement.formula}", label)
            draw_requirement(axes, runs, requirement)
            figures[requirement.name] = figure
        return figures

    @staticmethod
    def telemetry(telemetry: DrivingScenarioTelemetry, *, evaluation: DrivingSafetyEvaluation | None = None,
                  title: str = "") -> Figure:
        """Draw the signals of one run, one panel above the other over its time.

        The panels are the speed against the plan and the limit, the throttle
        and brake, the acceleration against its limits, the gap to the nearest
        road user in the car's path against the driver's sight, and the gap to
        the nearest road user in any direction.

        Args:
            telemetry: The run.
            evaluation: The run's evaluation, for the facts under the title.
                Defaults to `Driver.evaluate(telemetry)`.
            title: What the run is called. Defaults to its scenario's name.

        Returns:
            The figure.

        Raises:
            ValueError: If the run has no samples.
        """
        pyplot, _ = matplotlib_tools("Visualize.telemetry")
        runs = checked_runs(telemetry)
        evaluation = evaluation or Driver.evaluate(telemetry)
        panels = [
            ("Speed", "speed (km/h)", lambda axes: draw_speed(axes, runs, show_plan=True)),
            ("Throttle and brake", "pedal (0 to 1)", lambda axes: draw_controls(axes, telemetry)),
            ("Acceleration", "acceleration (m/s2)", lambda axes: draw_acceleration(axes, runs)),
            ("Gap ahead: the nearest road user noticed in the car's path", "gap ahead (m)",
             lambda axes: draw_gap_ahead(axes, runs)),
            ("Gap around: the nearest road user in any direction", "gap (m)", lambda axes: draw_gap(axes, runs)),
        ]
        name = title or telemetry.scenario_name or "run"
        return panel_figure(pyplot, runs, panels, f"{name}\n{run_facts(telemetry, evaluation)}")

    @staticmethod
    def evaluation(telemetry: DrivingScenarioTelemetry, *, evaluation: DrivingSafetyEvaluation | None = None,
                   safety: DrivingSafetyReq | None = None, title: str = "") -> Figure:
        """Draw how one run did against each safety requirement, one panel above the other over its time.

        Each panel is drawn as `Visualize.requirements` draws it: the value the
        requirement limits, its threshold, and an arrow at the moment of least
        margin. The title says which requirements were kept. A run that
        recorded conflicts has one more panel, the braking it needed to stay
        clear of other road users with its close calls marked, and the title
        counts them.

        Args:
            telemetry: The run.
            evaluation: The run's evaluation, for the verdict under the title.
                Defaults to `Driver.evaluate(telemetry)`.
            safety: The limits to draw. Defaults to those the run was driven with.
            title: What the run is called. Defaults to its scenario's name.

        Returns:
            The figure.

        Raises:
            ValueError: If the run has no samples.
        """
        pyplot, _ = matplotlib_tools("Visualize.evaluation")
        runs = checked_runs(telemetry)
        evaluation = evaluation or Driver.evaluate(telemetry)
        panels = []
        for requirement in Driver.requirements(safety or telemetry.driver.safety):
            label = f"f(t) ({requirement.unit})" if requirement.unit else "f(t)"
            panels.append((f"{requirement.name}: {requirement.formula}", label,
                           lambda axes, requirement=requirement: draw_requirement(axes, runs, requirement)))
        name = title or telemetry.scenario_name or "run"
        heading = f"{name}\n{verdict_text(evaluation)}"
        if evaluation.close_calls is not None:
            panels.append(("close calls: the braking needed to avoid touching the road user the driver sees",
                           "braking (m/s2)", lambda axes: draw_close_calls(axes, telemetry, evaluation)))
            heading += f"\n{evaluation.close_call_summary()}"
        return panel_figure(pyplot, runs, panels, heading)

    @staticmethod
    def save_card(figure: Figure, path: str | Path, caption: str) -> Path:
        """Write a figure as a card: a PNG with a quiet caption along its bottom edge, then close the figure.

        The PNG is written beside its final place and moved there, so the path
        never holds half a card.

        Args:
            figure: A figure from this class, such as `Visualize.hazards`.
            path: Where to write the card, ending in `.png`.
            caption: What to write along the bottom, such as how the card was drawn.

        Returns:
            The path of the card.

        Raises:
            ImportError: If matplotlib is not installed.
        """
        pyplot, _ = matplotlib_tools("Visualize.save_card")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f".{path.name}.partial")
        figure.supxlabel(caption, x=0.01, ha="left", fontsize=THEME.card.caption_size, color=THEME.ink_muted)
        try:
            figure.savefig(partial, format="png", facecolor=figure.get_facecolor())
            partial.replace(path)
        finally:
            pyplot.close(figure)
            partial.unlink(missing_ok=True)
        return path

    @staticmethod
    def replay(telemetry: DrivingScenarioTelemetry, scenario: DrivingScenario, path: str | Path, *,
               evaluation: DrivingSafetyEvaluation | None = None) -> Path:
        """Write a driven run as a Rerun recording, to play back and scrub through in the Rerun viewer.

        The recording holds the map and the planned route, the car moving
        through the run with the reach of the driver's sight around it, the
        parked vehicles, each pedestrian while it was in the run, and a red mark at each collision.
        Beside them are the speed against the plan, one chart per safety
        requirement as `Visualize.requirements` draws it, and a log of the run's
        events and each requirement's moment of least margin. Pedestrians of a
        run recorded before road users were tracked are rebuilt from its events
        and drawn in a lighter color (see `Driver.road_users`).

        Open the file with `rerun PATH`.

        Args:
            telemetry: The run.
            scenario: The scenario the run drove, for its map and route.
            path: Where to write the recording, usually ending in `.rrd`.
            evaluation: The run's evaluation. Defaults to `Driver.evaluate(telemetry)`.

        Returns:
            The path of the recording.

        Raises:
            ImportError: If rerun is not installed.
            ValueError: If the run has no samples, or its scenario has another fingerprint.
        """
        rr, rrb = rerun_tools("Visualize.replay")
        if not len(telemetry):
            raise ValueError("the telemetry has no samples")
        known = telemetry.scenario_fingerprint and scenario.fingerprint
        if known and telemetry.scenario_fingerprint != scenario.fingerprint:
            raise ValueError(f"the run drove scenario {telemetry.scenario_fingerprint[:12]}, "
                             f"not {scenario.fingerprint[:12]}")
        evaluation = evaluation or Driver.evaluate(telemetry)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        recording_id = f"{telemetry.scenario_name or 'run'}-{telemetry.scenario_fingerprint[:12]}"
        rec = rr.RecordingStream("pyotter", recording_id=recording_id)
        rec.save(path)
        log_map(rr, rec, scenario.graph)
        log_route(rr, rec, scenario.graph, scenario.route)
        log_parked(rr, rec, scenario.graph, scenario.spawns)
        log_car(rr, rec, telemetry)
        log_road_users(rr, rec, Driver.road_users(telemetry, scenario.graph), telemetry.delta_s)
        log_signals(rr, rec, telemetry)
        names = log_requirements(rr, rec, telemetry)
        log_events(rr, rec, telemetry)
        log_evaluation(rr, rec, evaluation)
        # After the data, so that the viewer knows the timeline the layout names.
        rec.send_blueprint(blueprint(rrb, telemetry, names))
        rec.flush()
        rec.disconnect()
        return path

    @staticmethod
    def hud_frame(telemetry: DrivingScenarioTelemetry, index: int, size: tuple[int, int] = (1280, 720)) -> Image:
        """Draw the heads-up display of one sample of a run, to preview what `Visualize.hud` lays over a video.

        The display shows the speed against the plan, the driver's chosen speed
        and the limit; the acceleration against the comfort threshold and the
        car's braking limit; throttle, brake and steering; the time, progress
        along the route, the gap ahead and the driver's sight; and a banner for
        each event of the last few seconds.

        Args:
            telemetry: The run.
            index: The sample, from 0. Past the last sample, the last one is drawn.
            size: The width and height of the frame, in pixels.

        Returns:
            A transparent RGBA Pillow image.

        Raises:
            ImportError: If matplotlib or Pillow is not installed.
            ValueError: If the run has no samples.
        """
        width, height = size
        return HudPainter(telemetry, width, height, "Visualize.hud_frame").frame(index)

    @staticmethod
    def hud(telemetry: DrivingScenarioTelemetry, video: str | Path, output: str | Path | None = None) -> Path:
        """Lay the run's heads-up display over its hood camera video, frame by frame.

        Frame k of a recorded drive shows the world at sample k, so frame k
        gets the display of sample k, as `Visualize.hud_frame` draws it.
        Frames past the last sample keep its display.

        Args:
            telemetry: The run.
            video: The hood camera's video of the run, such as `run-hood.mp4`.
            output: Where to write the result. Defaults to `run-hood-hud.mp4` beside the video.

        Returns:
            The path of the result.

        Raises:
            ImportError: If matplotlib or Pillow is not installed.
            ValueError: If the run has no samples.
            FileNotFoundError: If ffmpeg or ffprobe is not on the PATH.
            subprocess.CalledProcessError: If ffmpeg or ffprobe fails.
        """
        video = Path(video)
        output = Path(output) if output else overlay_video_path(video)
        size = video_size(video)
        painter = HudPainter(telemetry, size[0], size[1], "Visualize.hud")
        images = (painter.frame(index).tobytes() for index in range(video_frames(video)))
        return overlay(video, output, 1.0 / telemetry.delta_s, size, images)
