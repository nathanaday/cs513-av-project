"""The study in `study.yaml`, and the admission check that keeps each scenario's story true."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from pyotter import World
from pyotter.core import WorldRoadGraph
from pyotter.modules.driver import ScenarioStore
from pyotter.modules.planner import RouteMode

from otterlab import admission, build, otter, study
from otterlab.console import LabError
from otterlab.study import DETOUR, QUICK, Story


def checked(scenario):
    return admission.check(scenario, build.planner_of(scenario.name))


class Study(unittest.TestCase):
    def test_the_study_is_two_drivers_twelve_seeds_and_scenarios_on_four_maps(self):
        scenarios = [study.scenario(name) for name in study.names()]
        self.assertEqual(study.modes(), [RouteMode.NAIVE, RouteMode.RISK_AWARE])
        self.assertEqual(study.seeds(), list(range(1, 13)))
        self.assertEqual({scenario.trip.template for scenario in scenarios}, {"town01", "town03", "town05", "town10"})
        self.assertTrue(all(scenario.recipe.signals for scenario in scenarios))
        self.assertEqual({scenario.recipe.signal_lead_s for scenario in scenarios}, {181.2})
        self.assertEqual(set(study.names()) & set(World.forecast_names()), set())

    def test_each_maps_trip_names_spawn_points_and_junctions_of_the_map(self):
        for template in ("town01", "town03", "town05", "town10"):
            trip, graph = study.trip(template), WorldRoadGraph.from_template(template)
            self.assertLess(max(trip.start_spawn, trip.end_spawn), len(graph.spawn_points))
            for junction in trip.quick + trip.detour:
                graph.get_junction(junction)
        with self.assertRaises(LabError):
            study.trip("town02")

    def test_every_scenario_shows_its_story(self):
        for name in study.names():
            with self.subTest(scenario=name):
                self.assertEqual(checked(study.scenario(name)).problems, ())

    def test_a_name_outside_the_study_is_no_scenario(self):
        self.assertIsNone(study.scenario("clear-noon"))


class Admission(unittest.TestCase):
    def test_a_crowd_on_the_quick_road_sends_only_the_risk_aware_driver_around(self):
        found = checked(study.scenario("event-crowd"))
        self.assertEqual(found.roads, (QUICK, DETOUR))
        self.assertGreater(found.aware.estimated_time_s, found.naive.estimated_time_s)
        self.assertLess(found.aware.predicted_penalty, found.naive.predicted_penalty)

    def test_a_dangerous_junction_is_on_the_quick_road_of_empty_roads(self):
        dangerous = [scenario for scenario in map(study.scenario, study.names())
                     if scenario.story is Story.DANGEROUS_JUNCTION]
        self.assertEqual(sorted(scenario.trip.template for scenario in dangerous), ["town01", "town01", "town03", "town10", "town10"])
        night = dangerous[0]
        self.assertEqual(checked(night).roads, (QUICK, DETOUR))
        busy = replace(night, recipe=replace(night.recipe, traffic_per_km=4.0))
        self.assertIn("its roads have traffic, and the story needs empty roads", checked(busy).problems)
        elsewhere = replace(night, recipe=replace(night.recipe, runner_hotspots=((night.trip.detour[0], 300.0),)))
        self.assertIn("it has a hotspot that is not on a junction only the quick road passes", checked(elsewhere).problems)
        unmarked = replace(night, recipe=replace(night.recipe, hotspots=(), runner_hotspots=()))
        self.assertIn("it names no dangerous junction", checked(unmarked).problems)

    def test_a_scenario_told_as_another_story_is_refused(self):
        scenario = replace(study.scenario("event-crowd"), story=Story.DECOY)
        problems = checked(scenario).problems
        self.assertIn("the risk-aware driver takes the detour, and the story needs the quick road", problems)
        self.assertIn("the two drivers do not drive the same lanes at the same speeds", problems)
        with self.assertRaisesRegex(LabError, "does not show its story, decoy"):
            admission.require(scenario, build.planner_of(scenario.name))

    def test_a_clear_run_must_not_slow_the_risk_aware_driver(self):
        quiet = study.scenario("quiet-noon")
        self.assertEqual(checked(quiet).slowed, 0)
        no_escape = replace(quiet, story=Story.NO_ESCAPE)
        self.assertIn("the risk-aware driver is no slower than the naive driver on any lane", checked(no_escape).problems)

    def test_a_condition_must_be_what_tips_the_choice(self):
        crowd = study.scenario("event-crowd")
        for story, what in ((Story.RAIN_TIPS_THE_BALANCE, "without the weather"), (Story.SUN_ON_ONE_ROAD, "at noon")):
            problems = checked(replace(crowd, story=story)).problems
            self.assertEqual(len(problems), 1)
            self.assertTrue(problems[0].startswith(f"{what} the risk-aware driver takes the detour"))

    def test_a_paired_scenario_must_forecast_the_same_pedestrians_and_runners(self):
        quiet = replace(study.scenario("quiet-noon"), same_crowd_as="event-crowd")
        self.assertEqual(checked(quiet).problems, ("its pedestrians and red-light runners are not those of event-crowd",))
        foggy = study.scenario("night-runners-low-vis")
        self.assertEqual(checked(foggy).problems, ())
        fewer = replace(foggy, recipe=replace(foggy.recipe, runners_ahead=0.25))
        self.assertEqual(checked(fewer).problems, ("its pedestrians and red-light runners are not those of night-runners",))


class Build(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_a_study_scenario_is_built_on_its_map_and_trip_for_the_studys_drivers(self):
        built = build.build(["quiet-noon"], [1], self.folder)
        self.assertEqual([item.path.name.split(".")[0] for item in built],
                         ["town05-quiet-noon-seed1-naive", "town05-quiet-noon-seed1-risk-aware"])
        scenario = ScenarioStore(self.folder).load(built[0].path)
        self.assertEqual(scenario.graph.map_name, "Town05_Opt")
        self.assertEqual(scenario.route.origin, scenario.graph.spawn_points[study.trip("town05").start_spawn])
        self.assertEqual(build.default_seeds("quiet-noon"), study.seeds())
        self.assertEqual(len(build.default_seeds("clear-noon")), 5)
        self.assertEqual(len(build.default_modes("clear-noon")), 3)

    def test_a_scenario_that_does_not_show_its_story_stores_nothing(self):
        wrong = replace(study.scenario("quiet-noon"), story=Story.WORTH_THE_DETOUR)
        with mock.patch.object(study, "scenario", lambda name: wrong if name == "quiet-noon" else None):
            with self.assertRaises(LabError):
                build.build(["quiet-noon"], [1], self.folder)
        self.assertEqual(list(self.folder.rglob("*.json*")), [])


class Command(unittest.TestCase):
    def test_the_study_can_be_made_and_checked_from_the_command_line(self):
        parser = otter.parser()
        self.assertTrue(parser.parse_args(["scenario", "make", "--study"]).study)
        self.assertEqual(parser.parse_args(["study", "check", "quiet-noon"]).scenarios, ["quiet-noon"])
        self.assertEqual(otter.main(["study", "check", "quiet-noon"], library=object(), runs=object()), 0)
        with self.assertRaises(LabError):
            otter.main(["study", "check", "sunny-mars"], library=object(), runs=object())


if __name__ == "__main__":
    unittest.main()
