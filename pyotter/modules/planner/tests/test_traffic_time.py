import math
import unittest
from unittest.mock import patch

from pyotter import Planner, World
from pyotter.core import CenterlinePoint, Junction, RoadSegment, SegmentPosition, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.planner import PlannerConfig
from pyotter.modules.planner.utilities import TrafficTime, traffic_times
from pyotter.modules.world import WorldHazardProbability

START, LIGHT, SHORTCUT, DETOUR, FINISH = "r1.s0.l-1", "r5.s0.l-1", "r2.s0.l-1", "r3.s0.l-1", "r4.s0.l-1"
CONSTANTS = {"k_ref": 20.0, "signal_delay_s": 15.0, "queue_delay_s": 4.0, "stop_loss_s": 3.0}


def lane(road, length, successors, junction_id=None):
    line = (CenterlinePoint(0.0, 0.0, 0.0, 0.0, 0.0),
            CenterlinePoint(float(length), 0.0, 0.0, float(length), float(length)))
    return RoadSegment(road, 0, -1, junction_id, float(length), 30.0, False, tuple(successors), line)


def tiny():
    """A 100 m start, then a 20 m junction lane and a 100 m shortcut, or a 300 m detour, to a 10 m finish."""
    segments = {
        START: lane(1, 100, [LIGHT, DETOUR]),
        LIGHT: lane(5, 20, [SHORTCUT], junction_id=7),
        SHORTCUT: lane(2, 100, [FINISH]),
        DETOUR: lane(3, 300, [FINISH]),
        FINISH: lane(4, 10, []),
    }
    junctions = {7: Junction(7, 0.0, 0.0, 10.0, 10.0)}
    return WorldRoadGraph("tiny", "synthetic", "none", "0.9.16", "hand-built", segments, junctions)


A, B = SegmentPosition(START, 0.0), SegmentPosition(FINISH, 10.0)


def rest_s(speed_kmh):
    """The time a route loses speeding up from rest to a speed and stopping from it."""
    changes = CONFIG.planner.speed_changes
    return speed_kmh / 3.6 / 2.0 * (1.0 / changes.speeding_up_mps2 + 1.0 / changes.slowing_mps2)


class TrafficTimeModel(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(CONFIG.planner.traffic._values, CONSTANTS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.graph = tiny()

    def test_a_stretch_held_behind_traffic_takes_the_traffics_time_for_that_share(self):
        traffic = TrafficTime(follow=0.5, traffic_speed_kmh=24.0, entry_delay_s=10.0)
        self.assertAlmostEqual(traffic.time_s(5.0, 105.0, 30.0), 12.0 * (1.0 + 0.5 * 0.25))
        self.assertAlmostEqual(traffic.time_s(0.0, 100.0, 30.0), 12.0 * (1.0 + 0.5 * 0.25) + 10.0)
        self.assertAlmostEqual(traffic.time_s(5.0, 105.0, 20.0), 18.0)   # slower than the traffic: never held

    def test_no_traffic_and_no_signals_leave_the_time_as_length_over_speed(self):
        for traffic in traffic_times(self.graph).values():
            self.assertEqual((traffic.follow, traffic.entry_delay_s), (0.0, 0.0))
            self.assertEqual(traffic.time_s(0.0, 77.0, 23.0), 77.0 / (23.0 / 3.6))
        route = Planner.route(A, B, self.graph, mode="naive")
        self.assertEqual(route.segment_ids, [START, LIGHT, SHORTCUT, FINISH])
        self.assertAlmostEqual(route.estimated_time_s, 230.0 / (30.0 / 3.6) + rest_s(30.0))

    def test_a_bend_is_driven_at_its_speed_and_costs_the_slowing_whatever_speed_is_chosen(self):
        bend = TrafficTime(follow=0.0, traffic_speed_kmh=40.0, entry_delay_s=0.0, bends=((20.0, 40.0, 5.0),),
                           bend_loss_s=2.0)
        self.assertAlmostEqual(bend.time_s(0.0, 100.0, 36.0), 80.0 / 10.0 + 20.0 / 5.0 + 2.0)
        self.assertAlmostEqual(bend.time_s(0.0, 100.0, 9.0), 100.0 / 2.5 + 2.0)     # slower than the bend allows
        self.assertAlmostEqual(bend.time_s(0.0, 30.0, 36.0), 20.0 / 10.0 + 10.0 / 5.0 + 2.0)
        self.assertAlmostEqual(bend.time_s(50.0, 100.0, 36.0), 5.0)                 # past the bend

    def test_a_town_turn_has_a_bend_and_a_straight_lane_has_none(self):
        town = WorldRoadGraph.from_template("town10")
        times = traffic_times(town)
        turns = [sid for sid, segment in town.segments.items() if segment.in_junction and times[sid].bends]
        self.assertGreater(len(turns), 10)
        turn = times[turns[0]]
        self.assertGreater(turn.bend_loss_s, 0.0)
        self.assertTrue(all(bend_mps < 50.0 / 3.6 for _, _, bend_mps in turn.bends))
        straight = times["r20.s0.l-1"]
        self.assertEqual((straight.bends, straight.bend_loss_s), ((), 0.0))

    def test_density_holds_the_car_on_roads_and_a_light_delays_it_by_the_queue_before_it(self):
        self.graph.get_segment(START).traffic_per_km = 20.0
        self.graph.set_signals(True, lanes=[LIGHT])
        times = traffic_times(self.graph)
        low, high = CONFIG.world.traffic.speed_factor
        self.assertAlmostEqual(times[START].follow, 1.0 - math.exp(-1.0))
        self.assertAlmostEqual(times[START].traffic_speed_kmh, 0.5 * (low + high) * 30.0)
        self.assertEqual(times[START].entry_delay_s, 0.0)
        self.assertEqual(times[LIGHT].follow, 0.0)
        self.assertAlmostEqual(times[LIGHT].entry_delay_s, 15.0 + 4.0 * 2.0)   # 20 per km on 100 m is 2 cars
        self.assertEqual(times[SHORTCUT].entry_delay_s, 0.0)

    def test_a_light_with_a_queue_sends_every_mode_round_the_detour(self):
        clear = Planner.route(A, B, self.graph, mode="naive")
        self.graph.get_segment(START).traffic_per_km = 20.0
        self.graph.set_signals(True, lanes=[LIGHT])
        for mode in ("naive", "cautious", "risk-aware"):
            route = Planner.route(A, B, self.graph, mode=mode)
            self.assertEqual(route.segment_ids, [START, DETOUR, FINISH])   # 180 m longer, and 23 s of light avoided
        naive = Planner.route(A, B, self.graph, mode="naive")
        held_s = 12.0 * (1.0 - math.exp(-1.0)) * (30.0 / (0.5 * sum(CONFIG.world.traffic.speed_factor) * 30.0) - 1.0)
        self.assertAlmostEqual(naive.estimated_time_s, 410.0 / (30.0 / 3.6) + held_s + rest_s(30.0))
        self.assertGreater(naive.estimated_time_s, clear.estimated_time_s)

    def test_traffic_costs_time_and_leaves_the_penalty_as_it_was(self):
        self.graph.get_segment(START).assign_hazard_probability([("pedestrian", 0.5)])
        before = Planner.route(A, SegmentPosition(START, 90.0), self.graph, mode="naive")
        self.graph.get_segment(START).traffic_per_km = 40.0
        self.graph.set_signals(True, lanes=[LIGHT])
        after = Planner.route(A, SegmentPosition(START, 90.0), self.graph, mode="naive")
        self.assertGreater(after.estimated_time_s, before.estimated_time_s)
        self.assertEqual(after.predicted_penalty, before.predicted_penalty)

    def test_a_light_with_a_known_cycle_delays_by_the_mean_wait_at_an_unknown_phase(self):
        self.graph.set_signals(True, lanes=[LIGHT])
        fixed = traffic_times(self.graph)[LIGHT].entry_delay_s
        self.graph.set_signal_lead(60.0, cycles=[(LIGHT, 10.0, 40.0)])
        timed = traffic_times(self.graph)[LIGHT].entry_delay_s
        self.assertEqual(fixed, 15.0)
        # Outside the green for 30 of 40 s: three times in four the car waits 15 s on average and loses 3 s to the stop.
        self.assertAlmostEqual(timed, 0.75 * (15.0 + 3.0))

    def test_the_cautious_route_is_timed_with_the_same_terms(self):
        self.graph.get_segment(START).traffic_per_km = 20.0
        self.graph.get_segment(DETOUR).traffic_per_km = 5000.0   # keeps the route through the light
        self.graph.set_signals(True, lanes=[LIGHT])
        config = PlannerConfig(cautious_speed_kmh=20.0)
        with patch.dict(CONFIG.planner.traffic._values, {"signal_delay_s": 1.0, "queue_delay_s": 0.0}):
            cautious = Planner.route(A, B, self.graph, mode="cautious", config=config)
        self.assertEqual(cautious.segment_ids, [START, LIGHT, SHORTCUT, FINISH])
        # At 20 km/h the car is slower than the traffic and is never held; the light still delays it.
        self.assertAlmostEqual(cautious.estimated_time_s, 230.0 / (20.0 / 3.6) + 1.0 + rest_s(20.0))

    def test_a_town_forecast_with_traffic_plans_a_longer_time_than_the_same_trip_without(self):
        def planned(**fields):
            graph = WorldRoadGraph.from_template("town10")
            World.forecast(graph, WorldHazardProbability("trial", time_of_day_h=8.0, **fields))
            return Planner.route(graph.spawn_points[18], graph.spawn_points[127], graph, mode="naive")

        free = planned()
        lights = planned(signals=True)
        busy = planned(signals=True, traffic_per_km=20.0)
        self.assertLess(free.estimated_time_s, lights.estimated_time_s)
        self.assertLess(lights.estimated_time_s, busy.estimated_time_s)

    def test_constants_out_of_range_are_rejected(self):
        from pyotter.modules.planner import PlanningError
        with patch.dict(CONFIG.planner.traffic._values, {"k_ref": 0.0}):
            with self.assertRaises(PlanningError):
                Planner.route(A, B, self.graph)


if __name__ == "__main__":
    unittest.main()
