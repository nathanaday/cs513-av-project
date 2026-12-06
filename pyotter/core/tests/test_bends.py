import math
import unittest

from pyotter.core.utilities.bends import bend_radii, bend_speed_mps, speed_change_loss_s


def arc(radius_m, turn_deg, step_m=2.0):
    """A quarter turn or less of a circle, as (x, y, meters along it)."""
    count = round(math.radians(turn_deg) * radius_m / step_m)
    return [(radius_m * math.sin(k * step_m / radius_m), radius_m * (1.0 - math.cos(k * step_m / radius_m)), k * step_m)
            for k in range(count + 1)]


class Bends(unittest.TestCase):
    def test_a_straight_line_has_no_radius(self):
        line = [(2.0 * k, 0.0, 2.0 * k) for k in range(10)]
        self.assertEqual(bend_radii(line), [math.inf] * 10)
        self.assertEqual(bend_radii(line[:2]), [math.inf, math.inf])

    def test_an_arc_has_its_radius_at_every_point(self):
        for radius_m in (8.0, 20.0, 60.0):
            with self.subTest(radius_m=radius_m):
                for found in bend_radii(arc(radius_m, 80.0)):
                    # A chord is shorter than its arc, so a tight bend reads a little tighter.
                    self.assertAlmostEqual(found, radius_m, delta=0.05 * radius_m)
                    self.assertLessEqual(found, radius_m + 1e-9)

    def test_a_bend_after_a_straight_is_found_where_it_is(self):
        straight = [(-20.0 + 2.0 * k, 0.0, 2.0 * k) for k in range(10)]
        line = straight + [(x, y, along + 20.0) for x, y, along in arc(10.0, 90.0)]
        radii = bend_radii(line)
        self.assertEqual(radii[2], math.inf)
        self.assertAlmostEqual(radii[-3], 10.0, delta=0.3)

    def test_the_speed_in_a_bend_follows_its_radius(self):
        self.assertAlmostEqual(bend_speed_mps(12.0, 3.0), 6.0)
        self.assertEqual(bend_speed_mps(math.inf, 3.0), math.inf)

    def test_slowing_and_speeding_up_again_loses_time(self):
        self.assertEqual(speed_change_loss_s(10.0, 10.0, 2.0, 2.0), 0.0)
        self.assertEqual(speed_change_loss_s(5.0, 10.0, 2.0, 2.0), 0.0)
        # From 10 m/s to a stop and back at 2 m/s2: 5 s each way, over 50 m that take 5 s at speed.
        self.assertAlmostEqual(speed_change_loss_s(10.0, 0.0, 2.0, 2.0), 5.0)
