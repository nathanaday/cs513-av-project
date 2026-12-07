"""Close call: a stretch of a run in which the car had to brake hard to stay clear of a road user."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.utilities.text_enum import TextEnum

KMH_PER_MPS = 3.6


class CloseCallLevel(TextEnum):
    """How much braking it took, when a close call began, to avoid touching the road user.

    Attributes:
        YIELD: No more than the comfort threshold.
        HARD_STOP: More than the comfort threshold, within what the car can brake.
        BEYOND_BRAKING: More than the car can brake on that run's road. The car
            stayed clear only if the road user was not there yet, or left in time.
    """

    YIELD = "yield"
    HARD_STOP = "hard_stop"
    BEYOND_BRAKING = "beyond_braking"


@dataclass(frozen=True)
class CloseCall:
    """One close call of a run. Its severity is read when it begins, as the evasive action starts.

    Attributes:
        kind: The road user: `pedestrian`, `vehicle_ahead` or `crossing_vehicle`.
        start_s: When keeping the minimum gap first needed more than comfortable braking.
        end_s: When it last did.
        speed_mps: The car's speed at the start.
        room_m: Meters the car's front could still travel, at the start, before touching the road user.
        needed_deceleration_mps2: The braking that stops the car in that room.
        braking_demand: That braking as a share of the car's braking limit on
            the run's road, reported up to a cap. Above 1, the car could not stop in the room.
        speed_left_mps: The speed the car would still have had at the end of
            that room under full braking. 0 unless the level is `beyond_braking`.
        conflict_s: How long, around the close call, the driver had that kind
            of road user to stay clear of, passing over short breaks.
        nearest_m: The least distance from the car's center to the body of a
            road user of that kind, from the start until shortly after the end.
            None if the run tracked no such road user then.
        false_alarm: Whether the driver braked for a prediction that did not
            happen: the conflict was gone again at once, or no road user of
            that kind came near the car.
        collided: Whether the car, while moving, touched something during the close call.
    """

    kind: str
    start_s: float
    end_s: float
    speed_mps: float
    room_m: float
    needed_deceleration_mps2: float
    braking_demand: float
    level: CloseCallLevel
    speed_left_mps: float
    conflict_s: float
    nearest_m: float | None
    false_alarm: bool
    collided: bool

    @property
    def time_to_conflict_s(self) -> float:
        """Seconds until the car's front would have reached the road user at the speed it had."""
        return self.room_m / self.speed_mps

    def summary(self) -> str:
        """The close call as one line of text."""
        nearest = "no road user tracked" if self.nearest_m is None else f"nearest {self.nearest_m:.1f} m"
        notes = [nearest]
        if self.false_alarm:
            notes.append("false alarm")
        if self.collided:
            notes.append("collision")
        demand = f"braking demand {self.braking_demand:4.0%}"
        if self.speed_left_mps > 0.0:
            demand += f" with {self.speed_left_mps * KMH_PER_MPS:.0f} km/h left"
        return (f"{self.start_s:6.1f} s  {self.level:14} {self.kind:16} at {self.speed_mps * KMH_PER_MPS:4.1f} km/h, "
                f"{self.room_m:4.1f} m and {self.time_to_conflict_s:3.1f} s to spare, {demand}, {', '.join(notes)}")

    @classmethod
    def from_dict(cls, data: dict) -> CloseCall:
        """Build a close call from its stored fields."""
        fields = dict(data)
        fields["level"] = CloseCallLevel(data["level"])
        return cls(**fields)
