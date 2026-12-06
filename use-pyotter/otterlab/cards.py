"""Cards: a PNG beside each file in the library that shows what the file holds.

The card of `NAME.SHORT.json.gz` is `NAME.SHORT.png`. A run has two cards:
`RUN-telemetry.png` draws its signals and `RUN-evaluation.png` its safety
requirements. A card carries the short
fingerprint of the file it shows, so it always matches the file's bytes. A
caption along its bottom says which pyotter version and which commit drew it.
"""

from __future__ import annotations

import subprocess
from datetime import date
from functools import cache
from pathlib import Path
from typing import Callable

from pyotter import Visualize
from pyotter.core import WorldHazardLibrary, WorldRoadGraph
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver import DrivingSafetyEvaluation, DrivingScenarioTelemetry
from pyotter.modules.planner import PlannerComputedWaypoints
from pyotter.modules.world import WorldHazardSpawns

from .console import LabError
from .settings import REPO

CARD_SUFFIX = ".png"
DATA_SUFFIXES = (".json.gz", ".json")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def card_path(path: Path) -> Path:
    """Where the card of a file is kept: beside it, with `.png` in place of `.json` or `.json.gz`.

    Raises:
        LabError: If the path is not a JSON file.
    """
    path = Path(path)
    for suffix in DATA_SUFFIXES:
        if path.name.endswith(suffix):
            return path.with_name(path.name.removesuffix(suffix) + CARD_SUFFIX)
    raise LabError(f"{path} is not a file that has a card.")


def label_of(path: Path) -> str:
    """The name a card gives its file: the file name without `.json` or `.json.gz`."""
    return card_path(path).name.removesuffix(CARD_SUFFIX)


def check_card(path: Path) -> None:
    """Refuse a card that is not a PNG image.

    Raises:
        LabError: If the file is missing or does not start like a PNG.
    """
    try:
        with open(path, "rb") as file:
            start = file.read(len(PNG_SIGNATURE))
    except OSError as error:
        raise LabError(f"Cannot read the card {path} ({error}).") from error
    if start != PNG_SIGNATURE:
        raise LabError(f"{path} is not a PNG card.", "Draw it again with `uv run otter TYPE card NAME`.")


@cache
def commit() -> str:
    """The commit of the repository the lab runs from, marked when the working tree has changes."""
    try:
        head = _git("rev-parse", "--short=7", "HEAD")
        changed = _git("status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.CalledProcessError):
        return "commit unknown"
    if changed:
        return f"commit {head} with local changes"
    return f"commit {head}"


def caption(label: str) -> str:
    """What a card says along its bottom: the file it shows, and the pyotter and commit that drew it."""
    return f"{label} · drawn by pyotter {CONFIG.version} at {commit()} on {date.today().isoformat()}"


def draw_forecast(path: Path, graph: WorldRoadGraph) -> Path:
    """Draw the card of a forecast file. Returns the card's path."""
    figure = Visualize.hazards(graph, WorldHazardLibrary(), title=label_of(path))
    return Visualize.save_card(figure, card_path(path), caption(label_of(path)))


def draw_spawns(path: Path, graph: WorldRoadGraph, spawns: WorldHazardSpawns) -> Path:
    """Draw the card of a spawns file, on the forecast it was rolled from. Returns the card's path."""
    figure = Visualize.spawns(graph, WorldHazardLibrary(), spawns)
    return Visualize.save_card(figure, card_path(path), caption(label_of(path)))


def draw_route(path: Path, graph: WorldRoadGraph, route: PlannerComputedWaypoints) -> Path:
    """Draw the card of a route file, on the forecast it was planned on. Returns the card's path."""
    figure = Visualize.routes(graph, route)
    return Visualize.save_card(figure, card_path(path), caption(label_of(path)))


def draw_scenario(path: Path, graph: WorldRoadGraph, spawns: WorldHazardSpawns,
                  route: PlannerComputedWaypoints) -> Path:
    """Draw the card of a scenario file: its route over its roll. Returns the card's path."""
    figure = Visualize.scenario(graph, WorldHazardLibrary(), spawns, route)
    return Visualize.save_card(figure, card_path(path), caption(label_of(path)))


def draw_telemetry(path: Path, run_id: str, telemetry: DrivingScenarioTelemetry,
                   evaluation: DrivingSafetyEvaluation | None = None) -> Path:
    """Draw the card of a run's telemetry file: its signals. Returns the card's path."""
    figure = Visualize.telemetry(telemetry, evaluation=evaluation, title=run_title(path, run_id))
    return Visualize.save_card(figure, card_path(path), caption(f"{path.parent.name}/{label_of(path)}"))


def draw_evaluation(path: Path, run_id: str, telemetry: DrivingScenarioTelemetry,
                    evaluation: DrivingSafetyEvaluation) -> Path:
    """Draw the card of a run's evaluation file: its safety requirements. Returns the card's path."""
    figure = Visualize.evaluation(telemetry, evaluation=evaluation, title=run_title(path, run_id))
    return Visualize.save_card(figure, card_path(path), caption(f"{path.parent.name}/{label_of(path)}"))


def run_title(path: Path, run_id: str) -> str:
    """A run's card title: the run's folder, which names its scenario, and the run's id."""
    return f"{path.parent.name} · run {run_id}"


def ensure(path: Path, draw: Callable[[], Path]) -> Path:
    """The card of a file, drawn with `draw` only when the file has none yet."""
    card = card_path(path)
    if card.is_file():
        return card
    return draw()


def _git(*arguments: str) -> str:
    done = subprocess.run(["git", "-C", str(REPO), *arguments], capture_output=True, text=True, check=True,
                          timeout=10)
    return done.stdout.strip()
