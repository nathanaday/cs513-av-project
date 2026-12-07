import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from pyotter import Driver, Planner, Visualize, World
from pyotter.core import DrivingSafetyReq, RoadGraphError, WorldHazardLibrary, WorldRoadGraph
from pyotter.core.models.world_road_graph import SegmentPosition
from pyotter.modules.driver import NO_GAP_M, ConflictKind, DriverModel, DrivingScenarioTelemetry, Signal
from pyotter.modules.driver.models.driving_scenario_telemetry import TelemetryEventKind
from pyotter.modules.driver.models.road_user_track import RoadUserTrack
from pyotter.modules.visualize.hud_drawing import acceleration_color, event_text, shown_events, shown_number
from pyotter.modules.visualize.replay_drawing import _road_user_look
from pyotter.modules.visualize.utilities import THEME
from pyotter.modules.planner import PlanningError
from pyotter.modules.world import ParkedVehicle, WorldHazardProbability

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot
except ImportError:
    matplotlib = None

try:
    import rerun
except ImportError:
    rerun = None


class FigureTest(unittest.TestCase):
    def tearDown(self):
        matplotlib.pyplot.close("all")


def forecast_world():
    hazards = WorldHazardLibrary()
    graph = WorldRoadGraph.from_template("town10")
    for segment in graph.segments_in_junction(189):
        segment.assign_hazard_probability([(hazards.pedestrian, 0.05)])
    graph.set_condition(hazards.wet_road, probability=0.9, severity="high", variability=0.1)
    graph.set_condition(hazards.low_visibility, probability=0.5, severity="mid", variability=0.4)
    graph.set_time_of_day(17.5)
    return hazards, graph


def traffic_world():
    """Town10 at 08:00 with traffic lights, traffic that is denser around junction 189, and red-light runners."""
    hazards = WorldHazardLibrary()
    graph = WorldRoadGraph.from_template("town10")
    World.forecast(graph, WorldHazardProbability(
        "trial", time_of_day_h=8.0, signals=True, traffic_per_km=12.0, traffic_hotspots=((189, 3.0),),
        traffic_variability=0.2, red_light_runs_per_junction_s=0.01))
    return hazards, graph


def steady_run(name, samples=40):
    """An uneventful drive at 8 m/s with no other road user in sight."""
    record = DrivingScenarioTelemetry(name, "g", "Town10HD_Opt", 1, "naive", 0.0, DriverModel(), 0.05, outcome="arrived")
    for tick in range(samples):
        sample = {signal.value: 0.0 for signal in Signal}
        sample.update(time_s=tick * 0.05, speed_mps=8.0, speed_limit_mps=8.33, target_speed_mps=8.0,
                      allowed_speed_mps=8.0, progress_m=tick * 0.4, gap_m=NO_GAP_M, gap_ahead_m=NO_GAP_M, detection_range_m=60.0)
        record.add_sample(**sample)
    return record


def maps(figure):
    return [axes for axes in figure.axes if axes.get_xlabel() == "x (m)"]


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Topology(FigureTest):
    def test_draws_every_segment_in_meters(self):
        graph = WorldRoadGraph.from_template("town10")
        axes = Visualize.topology(graph).axes[0]
        drawn = [line for line in axes.lines if len(line.get_xdata()) > 0]
        self.assertEqual(len(drawn), len(graph.segments))
        self.assertEqual(len(axes.patches), len(graph.junctions))
        self.assertEqual(axes.get_xlabel(), "x (m)")
        self.assertTrue(axes.yaxis_inverted())
        self.assertEqual(_labels(axes), [f"junction {j.id}" for j in graph.get_junctions()])

    def test_labels_are_off_by_default_and_cover_every_segment_when_on(self):
        graph = WorldRoadGraph.from_template("town10")
        axes = Visualize.topology(graph, label_segments=True, show_junctions=False).axes[0]
        self.assertEqual(len(axes.patches), 0)
        self.assertEqual(sorted(_labels(axes)), sorted(graph.segments))


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Hazards(FigureTest):
    def setUp(self):
        self.graph = WorldRoadGraph.from_template("town10")
        self.hazards = WorldHazardLibrary()

    def test_needs_a_forecast_from_the_library(self):
        with self.assertRaises(RoadGraphError):
            Visualize.hazards(self.graph, self.hazards)
        self.graph.get_segment("r296.s0.l-1").assign_hazard_probability([("meteor", 0.1)])
        with self.assertRaises(RoadGraphError):
            Visualize.hazards(self.graph, self.hazards)

    def test_draws_one_map_per_hazard_in_library_order(self):
        for segment in self.graph.segments_in_junction(189):
            segment.assign_hazard_probability([(self.hazards.pedestrian, 0.03)])
        self.graph.set_condition(self.hazards.wet_road, probability=0.9, severity="high")
        figure = Visualize.hazards(self.graph, self.hazards)
        self.assertEqual([axes.get_title(loc="left") for axes in maps(figure)], ["pedestrian", "wet_road"])
        for axes in maps(figure):
            self.assertEqual(len(axes.lines), len(self.graph.segments))
            self.assertTrue(axes.yaxis_inverted())
        scales = [axes.get_xlabel() for axes in figure.axes if axes.get_xlabel() != "x (m)"]
        self.assertEqual(scales, ["chance per second that one starts", "expected severity (chance x severity)"])

    def test_the_title_names_the_forecast_when_given(self):
        self.graph.set_time_of_day(17.5)
        self.assertEqual(Visualize.hazards(self.graph, self.hazards)._suptitle.get_text(), "Town10HD_Opt: hazard forecast")
        figure = Visualize.hazards(self.graph, self.hazards, title="rush-hour-sunset")
        self.assertEqual(figure._suptitle.get_text(), "Town10HD_Opt: rush-hour-sunset forecast")

    def test_time_of_day_alone_brings_up_the_visibility_map(self):
        self.graph.set_time_of_day(17.5)
        figure = Visualize.hazards(self.graph, self.hazards)
        self.assertEqual([axes.get_title(loc="left") for axes in maps(figure)], ["low_visibility"])


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Spawns(FigureTest):
    def test_draws_one_dot_per_event_and_rejects_spawns_from_another_world(self):
        hazards, graph = forecast_world()
        spawns = World.roll_hazards(graph, hazards, 1221, duration_s=120.0)
        figure = Visualize.spawns(graph, hazards, spawns)
        self.assertEqual([axes.get_title(loc="left") for axes in maps(figure)],
                         ["pedestrian", "low_visibility", "wet_road"])
        self.assertEqual(len(maps(figure)[0].collections[0].get_offsets()), len(spawns.events))
        graph.set_condition(hazards.wet_road, probability=0.2, severity="low")
        with self.assertRaises(RoadGraphError):
            Visualize.spawns(graph, hazards, spawns)


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Traffic(FigureTest):
    def setUp(self):
        self.hazards, self.graph = traffic_world()
        self.spawns = World.roll_hazards(self.graph, self.hazards, 7, duration_s=120.0)

    def shaded(self, axes):
        return [line for line in axes.lines if line.get_linewidth() == 2.8]

    def test_the_forecast_shades_each_lane_by_its_density(self):
        figure = Visualize.hazards(self.graph, self.hazards)
        titles = [axes.get_title(loc="left") for axes in maps(figure)]
        self.assertEqual(titles, ["low_visibility", "traffic", "red_light_runner"])
        traffic = maps(figure)[1]
        self.assertEqual(len(self.shaded(traffic)), len(self.graph.segments))
        self.assertIn("16 per km, up to 36", _labels(traffic)[-1])   # the busy junction raises the mean
        self.assertIn("within 20% of that in a run", _labels(traffic)[-1])
        scales = [axes.get_xlabel() for axes in figure.axes if axes.get_xlabel() != "x (m)"]
        self.assertIn("traffic cars per km of lane", scales)

    def test_a_chance_as_small_as_a_runners_is_still_shaded(self):
        chance = self.graph.get_segment(self.graph.signal_lanes[0]).hazard_probability("red_light_runner")
        self.assertLess(chance, THEME.shaded_above)
        runners = maps(Visualize.hazards(self.graph, self.hazards))[2]
        self.assertEqual(len(self.shaded(runners)), len(self.graph.signal_lanes))

    def test_the_roll_has_one_dot_per_traffic_car_and_per_runner(self):
        figure = Visualize.spawns(self.graph, self.hazards, self.spawns)
        _, traffic, runners = maps(figure)
        self.assertGreater(len(self.spawns.traffic), 20)
        self.assertEqual(len(traffic.collections[0].get_offsets()), len(self.spawns.traffic))
        self.assertIn(f"{len(self.spawns.traffic)} cars at the start of the run", _labels(traffic)[-1])
        self.assertIn(f"{self.spawns.traffic_level:.2f} of the forecast", _labels(traffic)[-1])
        self.assertEqual(len(runners.collections[0].get_offsets()), len(self.spawns.events))
        timeline = next(axes for axes in figure.axes if axes.get_xlabel().startswith("simulation time"))
        self.assertEqual([label.get_text() for label in timeline.get_yticklabels()], ["red_light_runner"])

    def test_the_scenario_marks_where_the_traffic_starts(self):
        route = Planner.route(self.graph.spawn_points[18], self.graph.spawn_points[127], self.graph, mode="naive")
        figure = Visualize.scenario(self.graph, self.hazards, self.spawns, route)
        [axes] = maps(figure)
        sizes = [len(collection.get_offsets()) for collection in axes.collections]
        self.assertIn(len(self.spawns.traffic), sizes)
        key = next(axes.get_legend() for axes in figure.axes if axes.get_legend() is not None)
        self.assertEqual([text.get_text() for text in key.get_texts()],
                         [f"traffic: {len(self.spawns.traffic)} cars at the start",
                          f"red_light_runner: {len(self.spawns.events)} starts"])

    def test_traffic_without_events_draws_no_timeline(self):
        graph = WorldRoadGraph.from_template("town10")
        World.forecast(graph, WorldHazardProbability("trial", time_of_day_h=8.0, signals=True, traffic_per_km=8.0))
        spawns = World.roll_hazards(graph, self.hazards, 7, duration_s=120.0)
        route = Planner.route(graph.spawn_points[18], graph.spawn_points[127], graph, mode="naive")
        figure = Visualize.scenario(graph, self.hazards, spawns, route)
        self.assertFalse([axes for axes in figure.axes if axes.get_xlabel().startswith("simulation time")])

    def test_the_replay_draws_a_vehicle_at_the_size_its_track_recorded(self):
        replay = THEME.replay
        car = RoadUserTrack("traffic", {"half_length_m": 2.1, "half_width_m": 0.9})
        self.assertEqual(_road_user_look(car), ((2.1, 0.9, replay.vehicle_half_size_m[2]), replay.traffic_color))
        runner = RoadUserTrack("red_light_runner")
        self.assertEqual(_road_user_look(runner), (tuple(replay.vehicle_half_size_m), replay.runner_color))
        walker = RoadUserTrack("pedestrian", rebuilt=True)
        self.assertEqual(_road_user_look(walker), (tuple(replay.walker_half_size_m), replay.rebuilt_walker_color))


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Routes(FigureTest):
    def test_draws_one_map_per_route(self):
        _, graph = forecast_world()
        a, b = graph.spawn_points[18], graph.spawn_points[127]
        routes = [Planner.route(a, b, graph, mode=mode, risk_scale=2) for mode in ("naive", "cautious", "risk-aware")]
        figure = Visualize.routes(graph, routes)
        self.assertEqual([axes.get_title(loc="left") for axes in maps(figure)],
                         ["naive", "cautious", "risk-aware, risk scale 2"])
        single = Visualize.routes(graph, routes[0])
        self.assertEqual(len(single.axes), 4)   # the map, the speed scale, the key to the event bands, the speed chart
        self.assertTrue(any(axes.get_legend() for axes in single.axes if not axes.axison))
        other_map = WorldRoadGraph("tiny", "synthetic", "none", "0.9.16", "hand-built", {})
        with self.assertRaises(PlanningError):
            Visualize.routes(other_map, routes)
        with self.assertRaises(PlanningError):
            Visualize.routes(graph, [])


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Scenario(FigureTest):
    def setUp(self):
        self.hazards, self.graph = forecast_world()
        self.spawns = World.roll_hazards(self.graph, self.hazards, 1221, duration_s=120.0)
        self.route = Planner.route(self.graph.spawn_points[18], self.graph.spawn_points[127], self.graph,
                                   mode="cautious")

    def test_draws_the_route_and_one_dot_per_start_on_one_map(self):
        figure = Visualize.scenario(self.graph, self.hazards, self.spawns, self.route)
        [axes] = maps(figure)
        self.assertEqual(axes.get_title(loc="left"), "cautious")
        starts = axes.collections[-1]   # drawn after the A and B markers
        self.assertEqual(len(starts.get_offsets()), len(self.spawns.events))
        self.assertIn("A", _labels(axes))
        subtitle = _labels(axes)[-1]   # style_map writes it last
        self.assertIn("seed 1221", subtitle)
        self.assertIn("wet_road", subtitle)

    def test_the_timeline_marks_the_planned_arrival(self):
        figure = Visualize.scenario(self.graph, self.hazards, self.spawns, self.route)
        timeline = next(axes for axes in figure.axes if axes.get_xlabel().startswith("simulation time"))
        self.assertIn("planned arrival", _labels(timeline))
        arrivals = [line.get_xdata()[0] for line in timeline.lines]
        self.assertEqual(arrivals, [self.route.estimated_time_s])

    def test_refuses_spawns_or_a_route_from_another_world(self):
        other_map = WorldRoadGraph("tiny", "synthetic", "none", "0.9.16", "hand-built", {})
        other_route = replace(self.route, graph_id=other_map.graph_id)
        with self.assertRaises(PlanningError):
            Visualize.scenario(self.graph, self.hazards, self.spawns, other_route)
        self.graph.set_condition(self.hazards.wet_road, probability=0.2, severity="low")
        with self.assertRaises(RoadGraphError):
            Visualize.scenario(self.graph, self.hazards, self.spawns, self.route)


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class RunCards(FigureTest):
    def test_the_telemetry_figure_has_one_panel_per_signal(self):
        figure = Visualize.telemetry(steady_run("steady"), title="steady · run 1")
        self.assertEqual([axes.get_title(loc="left").split(":")[0] for axes in figure.axes],
                         ["Speed", "Throttle and brake", "Acceleration", "Gap ahead", "Gap around"])
        self.assertEqual([axes.get_xlabel() for axes in figure.axes], [""] * 4 + ["simulation time (s)"])
        self.assertEqual(figure.get_suptitle(),
                         "steady · run 1\nnaive driver · arrived · 2.0 s over 16 m · 0 collisions")

    def test_the_speed_panel_adds_the_plan(self):
        speed = Visualize.telemetry(steady_run("steady")).axes[0]
        self.assertEqual([line.get_label() for line in speed.lines], ["steady", "speed limit", "planned speed"])

    def test_the_evaluation_figure_has_one_panel_per_requirement_and_the_verdict(self):
        run = steady_run("steady")
        figure = Visualize.evaluation(run)
        requirements = [requirement.name for requirement in Driver.requirements(run.driver.safety)]
        self.assertEqual([axes.get_title(loc="left").split(":")[0] for axes in figure.axes],
                         requirements + ["close calls"])
        self.assertEqual(figure.get_suptitle(), "steady\nkept all 7 safety requirements\nclose calls: 0")

    def test_the_evaluation_marks_each_close_call_by_its_level(self):
        run = steady_run("sudden", samples=200)
        run.signals[Signal.CONFLICT_KIND][100:120] = [float(ConflictKind.PEDESTRIAN)] * 20
        run.signals[Signal.CONFLICT_ROOM_M][100:120] = [5.0] * 20      # 6.4 m/s2 to stop in, at 8 m/s
        figure = Visualize.evaluation(run)
        panel = figure.axes[-1]
        self.assertIn("false alarm, pedestrian", _labels(panel))       # the run tracked no pedestrian
        self.assertIn("comfortable braking 3.4 m/s2", _labels(panel))
        self.assertIn("car's braking limit on this road 7 m/s2", _labels(panel))
        self.assertAlmostEqual(max(panel.lines[0].get_ydata()), 6.4)
        self.assertEqual(figure.get_suptitle().splitlines()[-1], "close calls: 0, and 1 false alarm")

    def test_a_run_that_recorded_no_conflicts_has_no_close_call_panel(self):
        run = steady_run("old")
        run.signals[Signal.CONFLICT_KIND] = [float(ConflictKind.NOT_RECORDED)] * len(run)
        figure = Visualize.evaluation(run)
        self.assertEqual(len(figure.axes), 7)
        self.assertEqual(figure.get_suptitle(), "old\nkept all 7 safety requirements")

    def test_the_evaluation_names_each_breach(self):
        run = steady_run("close", samples=200)
        run.signals[Signal.GAP_M][100:103] = [150.0, 1.5, 90.0]
        heading = Visualize.evaluation(run).get_suptitle()
        self.assertEqual(heading, "close\nbreached 1 of 7 safety requirements: min_gap\nclose calls: 0")
        threshold = Visualize.evaluation(run, safety=DrivingSafetyReq(min_gap_m=1.0)).axes[1]
        self.assertIn("threshold 1 m", _labels(threshold))

    def test_both_refuse_a_run_without_samples(self):
        for draw in (Visualize.telemetry, Visualize.evaluation):
            with self.assertRaises(ValueError):
                draw(steady_run("empty", samples=0))


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Cards(FigureTest):
    def test_a_card_is_a_png_with_its_caption_and_its_figure_is_closed(self):
        figure = Visualize.speed(steady_run("steady"))
        with tempfile.TemporaryDirectory() as folder:
            path = Visualize.save_card(figure, Path(folder) / "cards" / "steady.png", "drawn at commit abc1234")
            self.assertEqual(path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(sorted(item.name for item in path.parent.iterdir()), ["steady.png"])
        self.assertEqual(figure.get_supxlabel(), "drawn at commit abc1234")
        self.assertNotIn(figure.number, matplotlib.pyplot.get_fignums())


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Telemetry(FigureTest):
    def test_each_signal_has_its_own_figure_with_one_line_per_run(self):
        runs = [steady_run("first"), steady_run("second")]
        for draw, label in ((Visualize.speed, "speed (km/h)"), (Visualize.gap, "gap (m)"),
                            (Visualize.acceleration, "acceleration (m/s2)")):
            figure = draw(runs)
            self.assertEqual(len(figure.axes), 1)
            axes = figure.axes[0]
            self.assertEqual((axes.get_ylabel(), axes.get_xlabel()), (label, "simulation time (s)"))
            self.assertEqual([line.get_label() for line in axes.lines[:2]], ["first", "second"])
            self.assertEqual(len(draw(runs[0]).axes[0].lines), len(axes.lines) - 1)

    def test_the_value_axis_holds_every_value_and_limit(self):
        run = steady_run("close")
        run.signals[Signal.GAP_M][10] = 155.0
        run.signals[Signal.GAP_M][11] = -0.4
        run.signals[Signal.ACCELERATION_MPS2][5] = -13.0
        low, high = Visualize.gap(run).axes[0].get_ylim()
        self.assertTrue(low < -0.4 and high > 155.0)
        low, high = Visualize.acceleration(run).axes[0].get_ylim()
        self.assertTrue(low < -13.0 and high > run.driver.safety.max_acceleration_mps2)
        low, high = Visualize.speed(run).axes[0].get_ylim()
        self.assertTrue(low == 0.0 and high > 8.33 * 3.6)

    def test_the_acceleration_chart_marks_comfortable_braking_and_the_car_limit(self):
        axes = Visualize.acceleration(steady_run("steady")).axes[0]
        self.assertIn("comfortable braking 3.4 m/s2", _labels(axes))
        limit = DriverModel().max_braking_mps2
        self.assertIn(f"car's braking limit, dry road {limit:g} m/s2", _labels(axes))
        self.assertLess(axes.get_ylim()[0], -limit)

    def test_refuses_no_runs_and_a_run_with_no_samples(self):
        for draw in (Visualize.speed, Visualize.gap, Visualize.acceleration):
            with self.assertRaises(ValueError):
                draw([])
            with self.assertRaises(ValueError):
                draw(steady_run("empty", samples=0))


@unittest.skipIf(matplotlib is None, "matplotlib is not installed")
class Requirements(FigureTest):
    def close_call(self):
        run = steady_run("close", samples=200)
        run.signals[Signal.GAP_M][100:103] = [150.0, 1.5, 90.0]
        run.signals[Signal.GAP_AHEAD_M][100:103] = [9.0, 6.0, 8.0]
        return run

    def test_one_figure_per_requirement_with_its_threshold_and_formula(self):
        figures = Visualize.requirements(steady_run("steady"))
        self.assertEqual(list(figures), ["no_collision", "min_gap", "min_gap_ahead", "braking_comfort",
                                         "acceleration", "speed_limit", "no_red_entry"])
        axes = figures["braking_comfort"].axes[0]
        self.assertEqual(axes.get_ylabel(), "f(t) (m/s2)")
        self.assertIn("threshold -3.4 m/s2", _labels(axes))
        self.assertEqual(figures["braking_comfort"].get_suptitle(),
                         "braking_comfort: always (eventually[0,0.5] (acceleration_mps2 >= -3.4))")
        self.assertEqual(figures["no_collision"].axes[0].get_ylabel(), "f(t) (m/s)")

    def test_each_run_carries_its_least_margin_and_verdict(self):
        figures = Visualize.requirements([self.close_call(), steady_run("clear", samples=200)])
        axes = figures["min_gap"].axes[0]
        legend = [text.get_text() for text in axes.get_legend().get_texts()]
        self.assertEqual(legend, ["close: breached, -0.50 m", "clear: kept, no road user to measure"])
        self.assertIn("-0.50", _labels(axes))
        low, high = axes.get_ylim()
        self.assertTrue(low < 1.5 and high < 60.0)   # the 150 m and 90 m gaps are beyond the cap, not drawn
        ahead = figures["min_gap_ahead"].axes[0]
        self.assertIn("+1.00", _labels(ahead))
        self.assertEqual(ahead.get_yscale(), "linear")

    def test_other_limits_can_be_drawn_for_the_same_run(self):
        figures = Visualize.requirements(self.close_call(), DrivingSafetyReq(min_gap_ahead_m=8.0))
        axes = figures["min_gap_ahead"].axes[0]
        self.assertIn("threshold 8 m", _labels(axes))
        self.assertIn("-2.00", _labels(axes))
        with self.assertRaises(ValueError):
            Visualize.requirements([])


def hud_run():
    run = steady_run("hud", samples=100)
    run.add_event(1.0, TelemetryEventKind.HAZARD_SEEN, hazard_id="pedestrian", distance_m=41.6)
    run.add_event(2.0, TelemetryEventKind.HAZARD_TRIGGERED, hazard_id="pedestrian", behavior="walk_along")
    run.add_event(2.5, TelemetryEventKind.COLLISION, other="walker.pedestrian.0001")
    return run


@unittest.skipIf(matplotlib is None, "needs matplotlib")
class Hud(unittest.TestCase):
    def test_a_frame_is_transparent_except_for_its_panels(self):
        image = Visualize.hud_frame(hud_run(), 10, (640, 360))
        self.assertEqual(image.size, (640, 360))
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.getpixel((320, 200))[3], 0)
        self.assertGreater(image.getpixel((20, 300))[3], 0)

    def test_a_sample_past_the_end_draws_the_last_one(self):
        run = hud_run()
        last = Visualize.hud_frame(run, len(run) - 1, (320, 180))
        past = Visualize.hud_frame(run, len(run) + 50, (320, 180))
        self.assertEqual(last.tobytes(), past.tobytes())

    def test_banners_show_recent_events_newest_first(self):
        run = hud_run()
        self.assertEqual(shown_events(run, 0.5), [])
        shown = shown_events(run, 2.6)
        self.assertEqual([event.kind for event in shown],
                         [TelemetryEventKind.COLLISION, TelemetryEventKind.HAZARD_TRIGGERED,
                          TelemetryEventKind.HAZARD_SEEN])
        self.assertEqual(shown_events(run, 4.5)[0].kind, TelemetryEventKind.COLLISION)
        self.assertEqual(shown_events(run, 10.0), [])

    def test_banners_say_what_happened(self):
        texts = [event_text(event) for event in hud_run().events]
        self.assertEqual(texts, ["pedestrian seen at 42 m", "pedestrian starts to walk along",
                                 "collision with walker.pedestrian.0001"])

    def test_small_negative_values_read_zero(self):
        self.assertEqual(f"{shown_number(-0.04, 1):.1f}", "0.0")
        self.assertEqual(f"{shown_number(-0.3, 0):.0f}", "0")

    def test_braking_is_colored_by_how_hard_it_is(self):
        self.assertEqual(acceleration_color(1.0, 3.4, 7.5), THEME.hud.accelerating_color)
        self.assertEqual(acceleration_color(-2.0, 3.4, 7.5), THEME.hud.braking_color)
        self.assertEqual(acceleration_color(-5.0, 3.4, 7.5), THEME.hud.hard_braking_color)
        self.assertEqual(acceleration_color(-15.0, 3.4, 7.5), THEME.hud.past_braking_limit_color)

    def test_a_long_name_is_cut_to_fit_its_panel(self):
        run = hud_run()
        run.scenario_name = "town10-" + "x" * 200
        image = Visualize.hud_frame(run, 0, (1280, 720))
        right_of_panel = [image.getpixel((x, 50))[3] for x in range(330, 380)]
        self.assertEqual(max(right_of_panel), 0)

    def test_a_run_without_samples_is_refused(self):
        empty = DrivingScenarioTelemetry("x", "g", "m", 1, "naive", 0.0, DriverModel(), 0.05)
        with self.assertRaises(ValueError):
            Visualize.hud_frame(empty, 0)

@unittest.skipIf(rerun is None, "rerun is not installed")
class Replay(unittest.TestCase):
    def setUp(self):
        hazards, self.graph = forecast_world()
        a, b = self.graph.spawn_points[18], self.graph.spawn_points[127]
        route = Planner.route(a, b, self.graph, risk_scale=2)
        spawns = World.roll_hazards(self.graph, hazards, seed=5, duration_s=120)
        segment = route.steps[0].segment_id
        spawns = replace(spawns, parked=(ParkedVehicle(SegmentPosition(segment, 3.0), 3.0),))
        self.scenario = Driver.scenario(self.graph, spawns, route, name="replayed")
        self.run = steady_run("replayed", samples=80)
        self.run.add_event(1.0, "hazard_started", hazard_id="pedestrian", segment_id=segment, offset_m=2.0)
        self.run.add_event(2.0, "collision", other="walker.pedestrian.0001", impulse=120.0)

    def test_writes_a_recording_of_the_run(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Visualize.replay(self.run, self.scenario, Path(folder) / "runs" / "replayed.rrd")
            self.assertTrue(path.exists())
            self.assertGreater(path.stat().st_size, 0)

    def test_refuses_a_scenario_the_run_did_not_drive_and_a_run_with_no_samples(self):
        self.run.scenario_fingerprint = "ab" * 32
        self.scenario.fingerprint = "cd" * 32
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "abababababab"):
                Visualize.replay(self.run, self.scenario, Path(folder) / "replayed.rrd")
            with self.assertRaises(ValueError):
                Visualize.replay(steady_run("empty", samples=0), self.scenario, Path(folder) / "empty.rrd")


def _labels(axes):
    return [text.get_text() for text in axes.texts if text.get_text()]


if __name__ == "__main__":
    unittest.main()
