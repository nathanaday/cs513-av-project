"""The map export, against a small map that stands in for CARLA's."""

import math
import unittest
from types import SimpleNamespace

from pyotter.core.models.world_road_graph import RoadGraphError
from pyotter.modules.driver.map_export import export_graph, export_signals, map_hash


class _Location(SimpleNamespace):
    def distance(self, other):
        return math.dist((self.x, self.y, self.z), (other.x, other.y, other.z))


class _Lane:
    """A straight lane of one lane section."""

    def __init__(self, road, section, lane, start, end, junction=None):
        self.road, self.section, self.lane, self.start, self.end, self.junction = road, section, lane, start, end, junction
        self.length = math.dist(start, end)
        self.after: list[_Lane] = []

    def at(self, offset):
        return _Waypoint(self, min(offset, self.length))


class _Waypoint:
    def __init__(self, lane, offset):
        self.lane, self.offset = lane, offset
        self.road_id, self.section_id, self.lane_id, self.s = lane.road, lane.section, lane.lane, offset
        ratio = offset / lane.length
        x = lane.start[0] + ratio * (lane.end[0] - lane.start[0])
        y = lane.start[1] + ratio * (lane.end[1] - lane.start[1])
        self.transform = SimpleNamespace(location=_Location(x=x, y=y, z=0.0))
        self.is_junction = lane.junction is not None

    def get_junction(self):
        box = SimpleNamespace(location=SimpleNamespace(x=5.0, y=6.0), extent=SimpleNamespace(x=7.0, y=8.0))
        return SimpleNamespace(id=self.lane.junction, bounding_box=box)

    def next(self, distance):
        if self.offset + distance <= self.lane.length + 1e-9:
            return [self.lane.at(self.offset + distance)]
        return [after.at(self.offset + distance - self.lane.length) for after in self.lane.after]

    def next_until_lane_end(self, spacing):
        """Samples to the end of the road: past this lane section if the road goes on, as CARLA does."""
        found, lane, offset = [], self.lane, self.offset + spacing
        while True:
            while offset < lane.length:
                found.append(lane.at(offset))
                offset += spacing
            same_road = [after for after in lane.after if after.road == lane.road]
            if not same_road:
                found.append(lane.at(lane.length))
                return found
            offset -= lane.length
            lane = same_road[0]


class _Map:
    name = "Carla/Maps/Small"

    def __init__(self, lanes, spawn_points=()):
        self.lanes, self.spawn_points = lanes, spawn_points

    def to_opendrive(self):
        return "<OpenDRIVE>\n  <road id='1'/>\n</OpenDRIVE>"

    def get_topology(self):
        pairs = []
        for lane in self.lanes:
            for after in lane.after:
                pairs.append((lane.at(0.0), after.at(0.0)))
        return pairs

    def get_spawn_points(self):
        return [SimpleNamespace(location=waypoint) for waypoint in self.spawn_points]

    def get_waypoint(self, location):
        return location


class _World:
    def __init__(self, carla_map, lights=()):
        self.map, self.lights = carla_map, lights

    def get_map(self):
        return self.map

    def get_actors(self):
        return SimpleNamespace(filter=lambda pattern: self.lights)


def ring():
    """A road, a junction lane, and a road back: 1 -> 2 -> 3 -> 1."""
    first = _Lane(1, 0, -1, (0.0, 0.0), (9.0, 0.0))
    turn = _Lane(2, 0, -1, (9.0, 0.0), (9.0, 5.0), junction=40)
    back = _Lane(3, 0, 1, (9.0, 5.0), (0.0, 0.0))
    first.after, turn.after, back.after = [turn], [back], [first]
    return [first, turn, back]


class Export(unittest.TestCase):
    def test_each_lane_is_a_segment_with_its_length_successors_and_junction(self):
        graph = export_graph(_World(_Map(ring())), "a test")
        self.assertEqual(sorted(graph.segments), ["r1.s0.l-1", "r2.s0.l-1", "r3.s0.l1"])
        first = graph.get_segment("r1.s0.l-1")
        self.assertAlmostEqual(first.length_m, 9.0)
        self.assertEqual([point.distance_m for point in first.centerline], [0.0, 2.0, 4.0, 6.0, 8.0, 9.0])
        self.assertEqual(first.successors, ("r2.s0.l-1",))
        self.assertEqual((first.speed_limit_kmh, first.speed_limit_verified), (50.0, True))
        self.assertEqual(graph.get_segment("r2.s0.l-1").junction_id, 40)
        self.assertEqual((graph.junctions[40].x, graph.junctions[40].extent_y), (5.0, 8.0))
        self.assertEqual((graph.map_name, graph.provenance), ("Small", "a test"))
        self.assertEqual(graph.graph_id, f"Small:{graph.map_hash[:16]}")

    def test_the_map_hash_ignores_whitespace_between_elements(self):
        self.assertEqual(map_hash("<a>\n  <b/>\n</a>"), map_hash("<a><b/></a>"))
        self.assertNotEqual(map_hash("<a><b/></a>"), map_hash("<a><c/></a>"))

    def test_a_lane_section_ends_where_the_next_begins(self):
        lanes = ring()
        # The road back is cut into two lane sections, the first 1.3 m long.
        first, turn, back = lanes
        short = _Lane(3, 0, 1, (9.0, 5.0), (9.0, 3.7))
        rest = _Lane(3, 1, 1, (9.0, 3.7), (0.0, 0.0))
        turn.after, short.after, rest.after = [short], [rest], [first]
        graph = export_graph(_World(_Map([first, turn, short, rest])), "a test")
        self.assertAlmostEqual(graph.get_segment("r3.s0.l1").length_m, 1.3, delta=0.03)
        self.assertEqual(graph.get_segment("r3.s0.l1").successors, ("r3.s1.l1",))

    def test_a_successor_that_starts_away_from_the_lanes_end_is_left_out_and_logged(self):
        first, turn, back = ring()
        merge = _Lane(4, 0, -1, (9.0, 3.5), (0.0, 0.0))
        merge.after = [first]
        first.after = [turn, merge]
        lines = []
        graph = export_graph(_World(_Map([first, turn, back, merge])), "a test", lines.append)
        self.assertEqual(graph.get_segment("r1.s0.l-1").successors, ("r2.s0.l-1",))
        self.assertEqual(len(lines), 1)
        self.assertIn("r4.s0.l-1", lines[0])

    def test_one_lane_id_for_two_stretches_is_refused(self):
        lanes = ring()
        twin = _Lane(1, 0, -1, (50.0, 0.0), (60.0, 0.0))
        twin.after = [lanes[1]]
        with self.assertRaisesRegex(RoadGraphError, "two stretches"):
            export_graph(_World(_Map(lanes + [twin])), "a test")

    def test_spawn_points_are_placed_by_their_distance_along_the_lane(self):
        lanes = ring()
        graph = export_graph(_World(_Map(lanes, [lanes[0].at(3.0), lanes[2].at(1.0)])), "a test")
        self.assertEqual([point.segment_id for point in graph.spawn_points], ["r1.s0.l-1", "r3.s0.l1"])
        self.assertAlmostEqual(graph.spawn_points[0].offset_m, 3.0)


class SignalLanes(unittest.TestCase):
    def light(self, *lanes, green_s=10.0, group=None):
        light = SimpleNamespace(
            get_affected_lane_waypoints=lambda: [
                SimpleNamespace(road_id=road, section_id=section, lane_id=lane) for road, section, lane in lanes],
            get_green_time=lambda: green_s, get_yellow_time=lambda: 3.0, get_red_time=lambda: 2.0)
        members = group if group is not None else []
        members.append(light)
        light.get_group_traffic_lights = lambda: members
        return light

    def test_the_lanes_under_lights_come_in_road_section_and_lane_order_with_their_lights_timing(self):
        lanes = ring()
        graph = export_graph(_World(_Map(lanes)), "a test")
        group = []
        world = _World(_Map(lanes), [self.light((3, 0, 1), green_s=20.0, group=group), self.light((2, 0, -1), group=group)])
        # The two lights take turns: 20 + 3 + 2 s for one, 10 + 3 + 2 s for the other.
        self.assertEqual(export_signals(world, graph), {"r2.s0.l-1": (10.0, 40.0), "r3.s0.l1": (20.0, 40.0)})
        self.assertEqual(list(export_signals(world, graph)), ["r2.s0.l-1", "r3.s0.l1"])

    def test_a_light_on_a_lane_the_graph_lacks_is_refused(self):
        lanes = ring()
        graph = export_graph(_World(_Map(lanes)), "a test")
        with self.assertRaisesRegex(RoadGraphError, "r9.s0.l1"):
            export_signals(_World(_Map(lanes), [self.light((9, 0, 1))]), graph)


if __name__ == "__main__":
    unittest.main()
