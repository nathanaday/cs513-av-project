from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ForecastMap:
    """What one map of the forecast figure shows.

    Attributes:
        values: The value to shade each segment by.
        top: The value at the dark end of the scale.
        lines: The subtitle lines.
        unit: The label of the scale.
        shaded_above: Lanes with a value at or below this stay gray. None is the theme's limit.
    """

    values: dict[str, float]
    top: float
    lines: list[str]
    unit: str
    shaded_above: float | None = None
