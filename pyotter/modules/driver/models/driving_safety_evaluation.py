"""Driving safety evaluation: whether a run kept each safety requirement, and by how much."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ....core.utilities.json_file import write_bytes
from ....core.utilities.stl import Formula, Trace, always
from .close_call import CloseCall, CloseCallLevel
from .driving_scenario_telemetry import Outcome, Signal


@dataclass(frozen=True)
class SafetyRequirement:
    """One safety requirement, as a condition that must hold at every sample of a run.

    Attributes:
        unit: The unit of the condition's robustness.
        limit: The size of the limit, for comparing margins across requirements.
        watched: The signal to report at the moment of least margin.
        condition: The formula that must always hold.
        threshold: The value the condition compares against.
        stay_above: Whether the condition holds at or above the threshold, or at or below it.
    """

    name: str
    unit: str
    limit: float
    watched: Signal
    condition: Formula
    threshold: float
    stay_above: bool

    @property
    def formula(self) -> Formula:
        """The requirement over a whole run: the condition, always."""
        return always(self.condition)

    def margins(self, trace: Trace) -> list[float]:
        """The condition's robustness at each sample: positive is the room left to the threshold."""
        return self.condition.robustness(trace)

    def values(self, trace: Trace) -> list[float]:
        """The quantity the condition compares against the threshold, at each sample.

        It is the threshold plus or minus the margin. For a plain comparison
        that is the watched signal itself. For a limit that must be exceeded
        for a sustained time, it is the signal's mildest value over that time.
        """
        sign = 1.0 if self.stay_above else -1.0
        return [self.threshold + sign * margin for margin in self.margins(trace)]


@dataclass(frozen=True)
class RequirementResult:
    """One requirement checked against one run.

    Attributes:
        formula: The requirement, written in signal temporal logic.
        robustness: In the requirement's unit. Positive is the spare margin,
            and negative is how far past the limit the run went.
        margin_ratio: The robustness divided by the limit, so that requirements
            in different units can be compared.
        worst_time_s: When the run came closest to, or went furthest past, the limit.
        worst_value: The watched signal at that time.
    """

    name: str
    formula: str
    unit: str
    limit: float
    robustness: float
    margin_ratio: float
    worst_time_s: float
    worst_value: float

    @property
    def satisfied(self) -> bool:
        return self.robustness >= 0.0


@dataclass(frozen=True)
class DrivingSafetyEvaluation:
    """Every requirement checked against one run, and the run's close calls.

    Attributes:
        close_calls: Where the car had to brake hard to stay clear of a road
            user, in the order they happened. None for a run driven before
            conflicts were recorded. Close calls do not change the verdict.
    """

    scenario_name: str
    outcome: Outcome
    duration_s: float
    distance_m: float
    collisions: int
    requirements: tuple[RequirementResult, ...]
    scenario_fingerprint: str = ""
    close_calls: tuple[CloseCall, ...] | None = None

    @property
    def satisfied(self) -> bool:
        return all(result.satisfied for result in self.requirements)

    @property
    def breached(self) -> list[RequirementResult]:
        return [result for result in self.requirements if not result.satisfied]

    @property
    def closest(self) -> RequirementResult:
        """The requirement with the least margin: the worst breach, or else the nearest miss."""
        return min(self.requirements, key=lambda result: result.margin_ratio)

    @property
    def real_close_calls(self) -> tuple[CloseCall, ...]:
        """The close calls that were not false alarms. Empty for a run that recorded none."""
        return tuple(call for call in self.close_calls or () if not call.false_alarm)

    @property
    def worst_close_call(self) -> CloseCall | None:
        """The real close call that needed the most braking, or None if there was none."""
        return max(self.real_close_calls, key=lambda call: call.needed_deceleration_mps2, default=None)

    def close_calls_of(self, level: CloseCallLevel) -> tuple[CloseCall, ...]:
        """The real close calls of one level."""
        return tuple(call for call in self.real_close_calls if call.level == level)

    def close_call_summary(self) -> str:
        """The run's close calls as one line: how many, of which levels, and how often."""
        if self.close_calls is None:
            return "close calls: not recorded in this run"
        real = self.real_close_calls
        false_alarms = len(self.close_calls) - len(real)
        text = f"close calls: {len(real)}"
        if real:
            levels = []
            for level in CloseCallLevel:
                count = len(self.close_calls_of(level))
                if count:
                    levels.append(f"{count} {level.value.replace('_', ' ')}")
            text += f" ({', '.join(levels)})"
            if self.distance_m > 0.0:
                text += f", {len(real) / (self.distance_m / 1000.0):.1f} per km"
            text += f", worst braking demand {self.worst_close_call.braking_demand:.0%}"
        if false_alarms:
            text += f", and {false_alarms} false alarm" + ("s" if false_alarms > 1 else "")
        return text

    def get(self, name: str) -> RequirementResult:
        """The result of the requirement of that name.

        Raises:
            KeyError: If there is none.
        """
        for result in self.requirements:
            if result.name == name:
                return result
        raise KeyError(name)

    def summary(self) -> str:
        """The evaluation as text: one headline, then one line per requirement."""
        verdict = "all requirements kept" if self.satisfied else "BREACHED"
        lines = [
            f"{self.scenario_name or 'run'}: {self.outcome}, {self.duration_s:.1f} s, {self.distance_m:.0f} m, "
            f"{self.collisions} collisions, {verdict}"
        ]
        for result in self.requirements:
            kept = "sat  " if result.satisfied else "unsat"
            lines.append(
                f"  {result.name:15} {kept} margin {result.robustness:+8.2f} {result.unit:6} "
                f"({result.margin_ratio:+7.0%}) worst at {result.worst_time_s:6.1f} s   {result.formula}"
            )
        lines.append(f"  {self.close_call_summary()}")
        for call in self.close_calls or ():
            lines.append(f"    {call.summary()}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["outcome"] = self.outcome.value
        data["satisfied"] = self.satisfied
        for raw in data["close_calls"] or ():
            raw["level"] = raw["level"].value
        for raw, result in zip(data["requirements"], self.requirements):
            raw["satisfied"] = result.satisfied
        return data

    @classmethod
    def load(cls, path: str | Path) -> DrivingSafetyEvaluation:
        """Read the recorded verdicts without re-evaluating them under today's requirements."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("expected an evaluation object")
        verdict = data.pop("satisfied")
        results = []
        for raw in data.pop("requirements"):
            stored = dict(raw)
            satisfied = stored.pop("satisfied")
            result = RequirementResult(**stored)
            if result.satisfied is not satisfied:
                raise ValueError(f"inconsistent verdict for {result.name}")
            results.append(result)
        data["outcome"] = Outcome(data["outcome"])
        stored_calls = data.pop("close_calls", None)
        if stored_calls is not None:
            data["close_calls"] = tuple(CloseCall.from_dict(raw) for raw in stored_calls)
        evaluation = cls(requirements=tuple(results), **data)
        if not results or evaluation.satisfied is not verdict:
            raise ValueError("inconsistent evaluation verdict")
        return evaluation

    def save(self, path: str | Path) -> None:
        """Write the evaluation as indented JSON, for reading."""
        text = json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n"
        write_bytes(Path(path), text.encode("utf-8"))
