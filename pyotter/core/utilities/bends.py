"""How fast a line can be driven where it bends, as plain geometry.

The driver holds its speed to this along its route, and the planner plans its
times with it, so the two agree on what a bend costs.
"""

from __future__ import annotations

import math
from typing import Sequence

from .config import CONFIG

SETTINGS = CONFIG.bends


def bend_radii(points: Sequence[tuple[float, float, float]], window_m: float = SETTINGS.window_m) -> list[float]:
    """The radius of a line at each of its points.

    At a point, the radius is the mean length of the chords to the points
    `window_m` behind and ahead, over the turn between them. Near an end of
    the line the chord stops at the end. The first and last points take their
    neighbor's radius.

    Args:
        points: Each point as (x, y, meters along the line), in order.
        window_m: How far along the line each chord reaches.

    Returns:
        Meters, one per point. `math.inf` where the line is straight.
    """
    count = len(points)
    radii = [math.inf] * count
    behind = 0
    ahead = 0
    for index in range(1, count - 1):
        along_m = points[index][2]
        while points[behind + 1][2] < along_m - window_m:
            behind += 1
        ahead = max(ahead, index + 1)
        while ahead < count - 1 and points[ahead][2] < along_m + window_m:
            ahead += 1
        radii[index] = _radius(points[behind], points[index], points[ahead])
    if count > 2:
        radii[0], radii[-1] = radii[1], radii[-2]
    return radii


def bend_speed_mps(radius_m: float, lateral_mps2: float = SETTINGS.lateral_mps2) -> float:
    """The fastest speed through a bend of a radius at a lateral acceleration."""
    return math.sqrt(lateral_mps2 * radius_m)


def speed_change_loss_s(from_mps: float, to_mps: float, slowing_mps2: float, speeding_mps2: float) -> float:
    """The time lost by slowing from one speed to a lower one and speeding up again, against holding the first speed."""
    if to_mps >= from_mps:
        return 0.0
    return (from_mps - to_mps) ** 2 / (2.0 * from_mps) * (1.0 / slowing_mps2 + 1.0 / speeding_mps2)


def _radius(before: tuple[float, float, float], here: tuple[float, float, float],
            after: tuple[float, float, float]) -> float:
    into = math.atan2(here[1] - before[1], here[0] - before[0])
    out_of = math.atan2(after[1] - here[1], after[0] - here[0])
    turn = abs((out_of - into + math.pi) % (2.0 * math.pi) - math.pi)
    if turn < 1e-9:
        return math.inf
    chords_m = math.hypot(here[0] - before[0], here[1] - before[1]) + math.hypot(after[0] - here[0], after[1] - here[1])
    return 0.5 * chords_m / turn
