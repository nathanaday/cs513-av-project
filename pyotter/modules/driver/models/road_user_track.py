"""Road user track: where one other road user was, tick by tick, while it was in a run."""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field


@dataclass
class RoadUserTrack:
    """The path of one road user other than the car, sampled on the run's ticks.

    Attributes:
        kind: What the road user is, the id of the hazard it came from, such as `pedestrian`.
        detail: Where the hazard was rolled: its segment and offset, as in the run's events.
        rebuilt: Whether the path was rebuilt from the run's events instead of recorded.
            A rebuilt path is where the road user was sent, which a collision
            or another road user may have changed.
        time_s: Simulation time of each sample, on the run's clock.
        x: Position in CARLA's frame, in meters. `z` is the ground under the road user.
        yaw_deg: Heading in CARLA's frame.
    """

    kind: str
    detail: dict = field(default_factory=dict)
    rebuilt: bool = False
    time_s: list[float] = field(default_factory=list)
    x: list[float] = field(default_factory=list)
    y: list[float] = field(default_factory=list)
    z: list[float] = field(default_factory=list)
    yaw_deg: list[float] = field(default_factory=list)

    def add_sample(self, time_s: float, x: float, y: float, z: float, yaw_deg: float) -> None:
        self.time_s.append(float(time_s))
        self.x.append(float(x))
        self.y.append(float(y))
        self.z.append(float(z))
        self.yaw_deg.append(float(yaw_deg))

    def __len__(self) -> int:
        return len(self.time_s)

    def at(self, time_s: float) -> tuple[float, float, float] | None:
        """Where the road user was at a time of the run, between its samples.

        Returns:
            Its x, y and heading in degrees, or None before its first sample or after its last.
        """
        if not self.time_s or not self.time_s[0] <= time_s <= self.time_s[-1]:
            return None
        after = min(bisect.bisect_right(self.time_s, time_s), len(self.time_s) - 1)
        before = max(after - 1, 0)
        span_s = self.time_s[after] - self.time_s[before]
        share = (time_s - self.time_s[before]) / span_s if span_s > 0.0 else 0.0
        x = self.x[before] + share * (self.x[after] - self.x[before])
        y = self.y[before] + share * (self.y[after] - self.y[before])
        return x, y, self.yaw_deg[before]

    def validate(self) -> None:
        """Check that every column has one value per sample.

        Raises:
            ValueError: If not.
        """
        lengths = {len(self.time_s), len(self.x), len(self.y), len(self.z), len(self.yaw_deg)}
        if len(lengths) != 1:
            raise ValueError(f"the track of a {self.kind} needs the same number of values in every column")
