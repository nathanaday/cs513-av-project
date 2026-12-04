"""Seeded pedestrian arrivals and matching Risk API odds.

The Planner-facing risk API remains in risk_api.py and uses only the standard
library. This scenario generator uses NumPy, already required by the CARLA
client environment.
"""

from dataclasses import dataclass
import math
import zlib

import numpy as np

PEDESTRIAN_HAZARD_CODE = 1
MIN_PUBLISHED_P = 0.001
MAX_PUBLISHED_P = 0.05


@dataclass(frozen=True)
class PedestrianParams:
    """Scenario parameters. Probabilities are per second where indicated."""

    p_appear_per_s: float = 0.01
    p_cross: float = 0.5
    horizon_s: float = 180.0
    trigger_dist_m: float = 18.0
    walk_speed_mps: float = 1.4

    def __post_init__(self):
        if not math.isfinite(self.p_appear_per_s) or not 0.0 < self.p_appear_per_s < 1.0:
            raise ValueError("p_appear_per_s must be finite and between 0 and 1")
        if not math.isfinite(self.p_cross) or not 0.0 <= self.p_cross <= 1.0:
            raise ValueError("p_cross must be finite and between 0 and 1")
        if not math.isfinite(self.horizon_s) or self.horizon_s <= 0.0:
            raise ValueError("horizon_s must be finite and positive")
        if not math.isfinite(self.trigger_dist_m) or self.trigger_dist_m <= 0.0:
            raise ValueError("trigger_dist_m must be finite and positive")
        if not math.isfinite(self.walk_speed_mps) or self.walk_speed_mps <= 0.0:
            raise ValueError("walk_speed_mps must be finite and positive")
        p_pedestrian = pedestrian_probability(self)
        if not MIN_PUBLISHED_P <= p_pedestrian <= MAX_PUBLISHED_P:
            raise ValueError(
                f"p_pedestrian={p_pedestrian:.6g} is outside the configured "
                f"sensible range [{MIN_PUBLISHED_P}, {MAX_PUBLISHED_P}]"
            )


def pedestrian_probability(params):
    """Return per-second probability that a crossing incident starts."""
    appearance_rate = -math.log1p(-params.p_appear_per_s)
    return -math.expm1(-appearance_rate * params.p_cross)


DEFAULT_PARAMS = PedestrianParams()


def pedestrian_odds_column(segment_ids, params=DEFAULT_PARAMS):
    """Return {segment_id: p_pedestrian} for every supplied catalog segment."""
    ids = list(segment_ids)
    if any(not isinstance(segment_id, str) or not segment_id for segment_id in ids):
        raise ValueError("segment IDs must be non-empty strings")
    if len(set(ids)) != len(ids):
        raise ValueError("segment IDs must be unique")
    probability = pedestrian_probability(params)
    return {segment_id: probability for segment_id in sorted(ids)}


def pedestrian_rolls(seed, segment_ids, params=DEFAULT_PARAMS):
    """Create route-independent pedestrian records for each catalog segment.

    Arrival times are an exponential process with rate
    -ln(1 - p_appear_per_s). Each arrival receives an independent crossing
    mark with probability p_cross. Random streams are isolated by seed,
    segment CRC32, and hazard code; neither route nor evaluation order is an
    input.
    """
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    columns = pedestrian_odds_column(segment_ids, params)
    appearance_rate = -math.log1p(-params.p_appear_per_s)
    rolls = []

    for segment_id in columns:
        segment_code = zlib.crc32(segment_id.encode("utf-8"))
        rng = np.random.default_rng([seed, segment_code, PEDESTRIAN_HAZARD_CODE])
        time_after_entry = 0.0
        event_index = 0
        while True:
            time_after_entry += float(rng.exponential(1.0 / appearance_rate))
            if time_after_entry > params.horizon_s:
                break
            side = "left" if int(rng.integers(0, 2)) == 0 else "right"
            will_cross = bool(rng.random() < params.p_cross)
            rolls.append({
                "event_id": f"{segment_id}:pedestrian:{event_index:05d}",
                "segment_id": segment_id,
                "t_after_entry_s": time_after_entry,
                "trigger_dist_m": params.trigger_dist_m,
                "side": side,
                "walk_speed_mps": params.walk_speed_mps,
                "will_cross": will_cross,
            })
            event_index += 1

    return rolls
