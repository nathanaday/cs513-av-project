"""Tables of the telemetry library: each pulled run with its evaluation, and each requirement's margin."""

from __future__ import annotations

from dataclasses import dataclass

from rich.table import Table

from pyotter import Driver
from pyotter.modules.driver import DrivingSafetyEvaluation, DrivingScenarioTelemetry
from pyotter.modules.planner import RouteMode

from .console import table
from .library import RunEntry, RunLibrary

DRIVER_ORDER = [RouteMode.NAIVE.value, RouteMode.CAUTIOUS.value, RouteMode.RISK_AWARE.value]


@dataclass(frozen=True)
class EvaluatedRun:
    """One pulled run: where it is kept, its telemetry, and its evaluation by this version of pyotter."""

    entry: RunEntry
    telemetry: DrivingScenarioTelemetry
    evaluation: DrivingSafetyEvaluation

    @classmethod
    def load(cls, entry: RunEntry) -> EvaluatedRun:
        telemetry = RunLibrary.read_result(entry.local)
        return cls(entry, telemetry, Driver.evaluate(telemetry))

    @property
    def driver(self) -> str:
        return self.telemetry.route_mode

    @property
    def short(self) -> str:
        """The short fingerprint of the scenario the run drove."""
        return self.entry.scenario.rpartition(".")[2]


def evaluate_runs(entries: list[RunEntry]) -> list[EvaluatedRun]:
    """Load and evaluate each run, sorted by driver and then by when it was driven."""
    runs = [EvaluatedRun.load(entry) for entry in entries]
    return sorted(runs, key=lambda run: (_driver_rank(run.driver), run.entry.run_id))


def latest_by_driver(runs: list[EvaluatedRun]) -> dict[str, EvaluatedRun]:
    """The most recently driven run of each driver, in the order naive, cautious, risk-aware."""
    latest: dict[str, EvaluatedRun] = {}
    for run in sorted(runs, key=lambda run: run.entry.run_id):
        latest[run.driver] = run
    return {driver: latest[driver] for driver in sorted(latest, key=_driver_rank)}


def run_table(runs: list[EvaluatedRun]) -> Table:
    """One row per run: how it ended, how long it took, and whether it kept every requirement."""
    listing = table("driver", "scenario", "run", "outcome", "time", "distance", "collisions", "verdict",
                    "closest to its limit")
    for run in runs:
        evaluation = run.evaluation
        closest = evaluation.closest
        verdict = "[green]kept all[/green]"
        if not evaluation.satisfied:
            names = ", ".join(result.name for result in evaluation.breached)
            verdict = f"[red]breached {names}[/red]"
        listing.add_row(f"[bold]{run.driver}[/bold]", run.short, run.entry.run_id, str(evaluation.outcome),
                        f"{evaluation.duration_s:.1f} s", f"{evaluation.distance_m:.0f} m", str(evaluation.collisions),
                        verdict, f"{closest.name} {closest.margin_ratio:+.0%}")
    return listing


def margin_table(runs: list[EvaluatedRun]) -> Table:
    """One row per run and one column per requirement, holding its least margin: red where it was breached."""
    if not runs:
        return table("driver", "run")
    names = [result.name for result in runs[0].evaluation.requirements]
    listing = table("driver", "run", *names)
    for run in runs:
        cells = [_margin_text(run.evaluation, name) for name in names]
        listing.add_row(f"[bold]{run.driver}[/bold]", run.entry.run_id, *cells)
    return listing


def _margin_text(evaluation: DrivingSafetyEvaluation, name: str) -> str:
    result = evaluation.get(name)
    unit = f" {result.unit}" if result.unit else ""
    text = f"{result.robustness:+.2f}{unit}"
    if result.satisfied:
        return text
    return f"[red]{text}[/red]"


def _driver_rank(driver: str) -> int:
    if driver in DRIVER_ORDER:
        return DRIVER_ORDER.index(driver)
    return len(DRIVER_ORDER)
