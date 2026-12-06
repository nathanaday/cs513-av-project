import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyotter import Planner
from pyotter.core import CenterlinePoint, RoadSegment, SegmentPosition, WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.planner import PlannerComputedWaypoints, PlannerConfig, PlanningError

START, SHORTCUT, DETOUR, FINISH = "r1.s0.l-1", "r2.s0.l-1", "r3.s0.l-1", "r4.s0.l-1"


def lane(road, length, successors):
    line = (CenterlinePoint(0.0, 0.0, 0.0, 0.0, 0.0), CenterlinePoint(float(length), 0.0, 0.0, float(length), float(length)))
    return RoadSegment(road, 0, -1, None, float(length), 40.0, False, tuple(successors), line)


def tiny(detour=True, hazard=True):
    """A 100 m shortcut and a 160 m detour between a 10 m start and a 10 m finish, all limited to 40 km/h."""
    segments = {START: lane(1, 10, [SHORTCUT, DETOUR] if detour else [SHORTCUT]),
                SHORTCUT: lane(2, 100, [FINISH]), FINISH: lane(4, 10, [])}
    if detour:
        segments[DETOUR] = lane(3, 160, [FINISH])
    graph = WorldRoadGraph("tiny", "synthetic", "none", "0.9.16", "hand-built", segments)
    if hazard:
        graph.get_segment(SHORTCUT).assign_hazard_probability([("pedestrian", 1.0)])
    return graph


A, B = SegmentPosition(START, 0.0), SegmentPosition(FINISH, 10.0)


def rest_s(speed_kmh):
    """The time a route loses speeding up from rest to a speed and stopping from it."""
    changes = CONFIG.planner.speed_changes
    return speed_kmh / 3.6 / 2.0 * (1.0 / changes.speeding_up_mps2 + 1.0 / changes.slowing_mps2)


class HandCheckedExample(unittest.TestCase):
    """The shortcut's chance of 1.0 per second counts per 30 m of its 100 m, so its score is 0.3.

    Each time is the length over the speed, plus the start from rest and the stop at the end.
    """

    def check(self, route, segments, speeds, time_s, penalty):
        self.assertEqual(route.segment_ids, segments)
        self.assertEqual([step.target_speed_kmh for step in route.steps], speeds)
        self.assertAlmostEqual(route.estimated_time_s, time_s + rest_s(40.0), places=2)
        self.assertAlmostEqual(route.predicted_penalty, penalty, places=2)

    def test_clear_road_takes_the_shortcut_at_the_limit(self):
        self.check(Planner.route(A, B, tiny(hazard=False), risk_scale=2), [START, SHORTCUT, FINISH], [40, 40, 40], 10.8, 0.0)

    def test_without_a_risk_scale_the_hazard_is_ignored(self):
        self.check(Planner.route(A, B, tiny(), risk_scale=0), [START, SHORTCUT, FINISH], [40, 40, 40], 10.8, 5.475)
        self.check(Planner.route(A, B, tiny(), risk_scale=5, mode="naive"), [START, SHORTCUT, FINISH], [40, 40, 40], 10.8, 5.475)

    def test_with_a_risk_scale_the_detour_wins(self):
        self.check(Planner.route(A, B, tiny(), risk_scale=2), [START, DETOUR, FINISH], [40, 40, 40], 16.2, 0.0)

    def test_with_no_detour_the_hazard_is_driven_slower(self):
        route = Planner.route(A, B, tiny(detour=False), risk_scale=20 / 3)     # 20/3 x a score of 0.3 = 2
        self.check(route, [START, SHORTCUT, FINISH], [40, 26, 40], 15.65, 4.16)

    def test_cautious_keeps_the_naive_route_and_caps_its_speed(self):
        route = Planner.route(A, B, tiny(), mode="cautious")
        self.assertEqual(route.segment_ids, [START, SHORTCUT, FINISH])
        self.assertEqual({step.target_speed_kmh for step in route.steps}, {20.0})
        self.assertAlmostEqual(route.estimated_time_s, 21.6 + rest_s(20.0))

    def test_objective_is_time_plus_scaled_penalty(self):
        route = Planner.route(A, B, tiny(detour=False), risk_scale=2)
        self.assertGreater(route.predicted_penalty, 0.0)
        self.assertAlmostEqual(route.objective, route.estimated_time_s + 2 * route.predicted_penalty)
        self.assertAlmostEqual(route.distance_m, 120.0)


class SegmentLength(unittest.TestCase):
    def road(self, pieces):
        """120 m of straight road in equal segments, with 0.001 pedestrian starts per second on each meter."""
        length = 120 // pieces
        segments = {}
        for road in range(1, pieces + 1):
            successors = [f"r{road + 1}.s0.l-1"] if road < pieces else []
            segments[f"r{road}.s0.l-1"] = lane(road, length, successors)
        graph = WorldRoadGraph("road", "synthetic", "none", "0.9.16", "hand-built", segments)
        for segment in graph.get_segments():
            segment.assign_hazard_probability([("pedestrian", 0.001 * segment.length_m)])
        return graph

    def test_a_road_scores_the_same_however_it_is_cut(self):
        routes = []
        for pieces in (1, 2, 4):
            graph = self.road(pieces)
            for score in Planner.hazard_scores(graph).values():
                self.assertAlmostEqual(score, 0.03)                              # 0.001 per meter, per 30 m
            end = SegmentPosition(f"r{pieces}.s0.l-1", 120 / pieces)
            routes.append(Planner.route(SegmentPosition("r1.s0.l-1", 0.0), end, graph, risk_scale=40))
        for route in routes[1:]:
            self.assertAlmostEqual(route.predicted_penalty, routes[0].predicted_penalty)
            self.assertAlmostEqual(route.estimated_time_s, routes[0].estimated_time_s)
        self.assertLess(routes[0].steps[0].target_speed_kmh, 40.0)               # and the event does slow the car


class Endpoints(unittest.TestCase):
    def test_partial_first_and_last_segments_are_charged_by_distance(self):
        route = Planner.route(SegmentPosition(START, 4.0), SegmentPosition(FINISH, 2.5), tiny(hazard=False))
        self.assertEqual([(s.start_offset_m, s.end_offset_m) for s in route.steps], [(4.0, 10.0), (0.0, 100.0), (0.0, 2.5)])

    def test_same_segment_ahead_is_one_step_and_same_point_is_empty(self):
        graph = tiny(hazard=False)
        route = Planner.route(SegmentPosition(SHORTCUT, 20.0), SegmentPosition(SHORTCUT, 70.0), graph)
        self.assertEqual([(s.segment_id, s.distance_m) for s in route.steps], [(SHORTCUT, 50.0)])
        self.assertEqual(Planner.route(A, A, graph).steps, ())

    def test_a_destination_behind_the_origin_needs_a_legal_loop(self):
        with self.assertRaises(PlanningError):
            Planner.route(SegmentPosition(SHORTCUT, 70.0), SegmentPosition(SHORTCUT, 20.0), tiny())

    def test_bad_inputs_are_rejected(self):
        graph = tiny()
        for arguments in (
            {"origin": SegmentPosition("r9.s0.l1", 0.0)}, {"origin": SegmentPosition(START, 99.0)},
            {"risk_scale": -1.0}, {"mode": "reckless"}, {"config": PlannerConfig(candidate_speeds_kmh=())},
            {"config": PlannerConfig(weights={"pedestrian": -1.0})}, {"require_verified_limits": True},
        ):
            with self.assertRaises(PlanningError):
                Planner.route(arguments.pop("origin", A), B, graph, **arguments)

    def test_an_exposure_length_that_is_not_positive_is_rejected(self):
        for length in (0.0, -30.0):
            with patch.dict(CONFIG.planner._values, {"exposure_length_m": length}):
                with self.assertRaisesRegex(PlanningError, "exposure length"):
                    Planner.route(A, B, tiny())


class Town10(unittest.TestCase):
    def setUp(self):
        self.hazards = WorldHazardLibrary()
        self.graph = WorldRoadGraph.from_template("town10")
        for segment in self.graph.segments_in_junction(189):
            segment.assign_hazard_probability([(self.hazards.pedestrian, 0.03)])
        self.graph.set_condition(self.hazards.wet_road, probability=0.9, severity="high", variability=0.1)
        self.graph.set_condition(self.hazards.low_visibility, probability=0.5, severity="mid", variability=0.4)
        self.graph.set_time_of_day(17.5)
        self.a, self.b = self.graph.spawn_points[18], self.graph.spawn_points[127]

    def test_hazard_score_multiplies_events_by_the_conditions(self):
        scores = Planner.hazard_scores(self.graph)
        wet = self.graph.get_condition("wet_road").expected_severity()
        self.assertEqual(scores["r20.s0.l-1"], 0.0)                              # no event: no risk, wet or not
        self.assertEqual(scores["r20.s0.l4"], 0.0)                               # into the sun, but no event either
        lane_189 = self.graph.get_segment("r255.s0.l-1")                          # eastbound through junction 189
        events = 0.03 * 30.0 / lane_189.length_m                                  # its chance, per 30 m of it
        self.assertAlmostEqual(scores[lane_189.id], events * (1 + wet + 0.25))
        doubled = Planner.hazard_scores(self.graph, PlannerConfig(weights={"wet_road": 2.0, "low_visibility": 0.0}))
        self.assertAlmostEqual(doubled[lane_189.id], events * (1 + 2 * wet))

    def test_the_sun_raises_an_event_only_on_lanes_facing_it(self):
        for sid in ("r20.s0.l-1", "r20.s0.l4"):
            self.graph.get_segment(sid).assign_hazard_probability([(self.hazards.pedestrian, 0.03)])
        dusk = Planner.hazard_scores(self.graph)
        self.graph.set_time_of_day(12.0)
        noon = Planner.hazard_scores(self.graph)
        self.assertGreater(dusk["r20.s0.l4"], noon["r20.s0.l4"])                 # westbound, into the 17:30 sun
        self.assertAlmostEqual(dusk["r20.s0.l-1"], noon["r20.s0.l-1"])           # eastbound, sun behind

    def test_conditions_alone_change_nothing(self):
        for segment in self.graph.get_segments():
            segment.clear_hazard_probabilities()
        naive = Planner.route(self.a, self.b, self.graph, mode="naive")
        aware = Planner.route(self.a, self.b, self.graph, risk_scale=2)
        self.assertEqual(aware.steps, naive.steps)
        self.assertEqual(aware.predicted_penalty, 0.0)

    def test_conditions_slow_the_car_more_where_a_pedestrian_can_appear(self):
        config = PlannerConfig(weights={"pedestrian": 20.0})
        lane = self.graph.get_segment("r255.s0.l-1")
        start, end = SegmentPosition(lane.id, 0.0), SegmentPosition(lane.id, lane.length_m)
        wet = Planner.route(start, end, self.graph, risk_scale=2, config=config)
        self.graph.conditions = {}
        dry = Planner.route(start, end, self.graph, risk_scale=2, config=config)
        self.assertLess(wet.steps[0].target_speed_kmh, dry.steps[0].target_speed_kmh)

    def test_a_weighted_event_moves_the_route_off_its_junction(self):
        config = PlannerConfig(weights={"pedestrian": 20.0})
        start, end = self.graph.spawn_points[42], self.graph.spawn_points[8]
        naive = Planner.route(start, end, self.graph, mode="naive", config=config)
        aware = Planner.route(start, end, self.graph, risk_scale=2, config=config)
        through = lambda route: {self.graph.get_segment(sid).junction_id for sid in route.segment_ids}
        self.assertIn(189, through(naive))
        self.assertNotIn(189, through(aware))
        self.assertTrue(all(step.target_speed_kmh == 50.0 for step in aware.steps))   # no event on it: full speed

    def test_a_pedestrian_that_may_wait_for_the_car_scores_more(self):
        lane = self.graph.get_segment("r255.s0.l-1")
        before = Planner.hazard_scores(self.graph)[lane.id]
        lane.assign_hazard_probability([("pedestrian", 0.03, 0.5)])
        after = Planner.hazard_scores(self.graph)[lane.id]
        self.assertAlmostEqual(after, before * (1 + CONFIG.planner.ahead_factor * 0.5))

    def test_route_names_its_world_and_survives_a_save(self):
        route = Planner.route(self.a, self.b, self.graph, risk_scale=2)
        self.assertEqual((route.graph_id, route.forecast_hash), (self.graph.graph_id, self.graph.forecast_hash()))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "route.json.gz"
            route.save(path)
            self.assertEqual(PlannerComputedWaypoints.load(path), route)


if __name__ == "__main__":
    unittest.main()
