"""The driver: follow a route through a rolled world, record the run, and check it against the safety requirements."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from ...core.models.driving_safety_req import DrivingSafetyReq
from ...core.models.world_road_graph import WorldRoadGraph
from ...core.utilities.config import CONFIG
from ...core.utilities.stl import eventually, signal
from ..planner.models.planner_computed_waypoints import PlannerComputedWaypoints
from ..world.models.world_hazard_spawns import WorldHazardSpawns
from .close_calls import find_close_calls
from .hood_video import count_frames, encode, video_path
from .models.driver_model import DriverModel
from .models.driving_safety_evaluation import DrivingSafetyEvaluation, RequirementResult, SafetyRequirement
from .models.driving_scenario import DrivingScenario
from .models.driving_scenario_telemetry import DrivingScenarioTelemetry, Signal, TelemetryEventKind
from .models.road_user_track import RoadUserTrack
from .models.scenario_catalog import ScenarioCatalog
from .road_users import road_users_of

KMH_PER_MPS = 3.6
# A collision or red-entry signal is 0 or 1, so the midpoint separates the two with equal margin.
COLLISION_THRESHOLD = 0.5
RED_ENTRY_THRESHOLD = 0.5


class Driver:
    @staticmethod
    def scenario(graph: WorldRoadGraph, spawns: WorldHazardSpawns, route: PlannerComputedWaypoints, *,
                 driver: DriverModel | None = None, name: str = "") -> DrivingScenario:
        """Bundle one run: the rolled world, the route, and the driver.

        Args:
            graph: The world the run takes place in.
            spawns: The hazards that occur, rolled on that graph.
            route: The route to follow, planned on that graph.
            driver: What the driver can see and how it brakes. Defaults to `DriverModel()`.
            name: A label for the run.

        Raises:
            RoadGraphError: If the spawns, the route and the graph do not belong together.
        """
        return DrivingScenario(graph, spawns, route, driver or DriverModel(), name)

    @staticmethod
    def catalog(paths: Iterable[str | Path]) -> ScenarioCatalog:
        """Read stored scenarios and group them by the forecast they share, then by the roll they share.

        Args:
            paths: Scenario manifests, each kept in a `ScenarioStore`.

        Scenarios are read for viewing, so one whose driver this version of
        pyotter does not fully know is still listed.

        Raises:
            RoadGraphError: If a scenario's world, roll or route is missing or malformed.
        """
        return ScenarioCatalog.read(paths)

    @staticmethod
    def run(scenario: DrivingScenario, *, host: str = CONFIG.carla.host, port: int = CONFIG.carla.port,
            timeout_s: float = CONFIG.carla.drive_timeout_s, record: Path | None = None,
            traffic_manager_port: int = CONFIG.carla.traffic_manager_port) -> DrivingScenarioTelemetry:
        """Drive the scenario on a running CARLA server and return what was recorded.

        Args:
            scenario: The run to drive.
            host: Where the server is.
            port: The server's port.
            timeout_s: The client's timeout for one call to the server.
            record: A folder for the hood camera's frames, one per tick, or None
                to record nothing. Needs a server that renders.
            traffic_manager_port: The port Traffic Manager listens on, on this machine.
                Two drives at once on one machine need different ports.
        """
        from .carla_runner import run_scenario

        return run_scenario(scenario, host=host, port=port, timeout_s=timeout_s, record=record,
                            traffic_manager_port=traffic_manager_port)

    @staticmethod
    def export_map(map_name: str, *, host: str = CONFIG.carla.host, port: int = CONFIG.carla.port,
                   timeout_s: float = CONFIG.carla.load_timeout_s,
                   ) -> tuple[WorldRoadGraph, dict[str, tuple[float, float]]]:
        """Read a map's road graph, and the lanes its traffic lights control, from a running CARLA server.

        Args:
            map_name: The map as CARLA names it, such as "Town05_Opt". The server loads it.

        Returns:
            The graph, and each lane under a traffic light with its light's
            (green seconds, cycle seconds).
        """
        from .carla_runner import export_map

        return export_map(map_name, host=host, port=port, timeout_s=timeout_s)

    @staticmethod
    def video(frames: Path, delta_s: float, keep_frames: bool = False) -> bool:
        """Encode a recorded drive's frames to an mp4 beside their folder, playing in real time.

        Args:
            frames: The folder the hood camera wrote, such as `run-hood/`. The
                video is `run-hood.mp4`.
            delta_s: The tick the drive ran at; the video shows one frame per tick.
            keep_frames: Keep the frames once the video is written. They are
                removed otherwise.

        Returns:
            Whether the video was written. Without ffmpeg it is not; the frames
            are kept and the ffmpeg command that would encode them is printed.
        """
        return encode(frames, video_path(frames), 1.0 / delta_s, keep_frames=keep_frames)

    @staticmethod
    def video_of(frames: Path) -> Path:
        """The mp4 that `Driver.video` writes for a frames folder: `run-hood/` gives `run-hood.mp4`."""
        return video_path(frames)

    @staticmethod
    def has_frames(frames: Path) -> bool:
        """Whether a frames folder still holds a recording to encode."""
        return count_frames(frames) > 0

    @staticmethod
    def road_users(telemetry: DrivingScenarioTelemetry, graph: WorldRoadGraph) -> list[RoadUserTrack]:
        """The path of each other road user in a run.

        Runs recorded before road users were tracked have their pedestrians
        rebuilt from the run's start and end events, walking where this version
        of pyotter sends a walker. Those tracks are marked `rebuilt`.

        Args:
            telemetry: The run.
            graph: The road graph the run was driven on, from its scenario.
        """
        return road_users_of(telemetry, graph)

    @staticmethod
    def requirements(safety: DrivingSafetyReq) -> list[SafetyRequirement]:
        """Write the safety limits as conditions that must hold at every sample of a run.

        Acceleration is the change in speed from one tick to the next, so a
        single tick can spike when the car's gears engage or it touches
        something. The two acceleration limits therefore count as breached only
        when exceeded for the configured sustained time without a break.
        """
        settings = CONFIG.driver.evaluation
        sustained_s = settings.sustained_s
        impact_mps = settings.least_impact_speed_mps
        tolerance_mps = safety.speed_tolerance_kmh / KMH_PER_MPS
        acceleration = signal(Signal.ACCELERATION_MPS2)
        return [
            # A contact while the car stands still is a walker walking into it, not a collision.
            SafetyRequirement(
                name="no_collision",
                unit="m/s",
                limit=impact_mps,
                watched=Signal.SPEED_MPS,
                condition=(signal(Signal.COLLISION) >= COLLISION_THRESHOLD).implies(
                    signal(Signal.SPEED_MPS) <= impact_mps),
                threshold=impact_mps,
                stay_above=False,
            ),
            SafetyRequirement(
                name="min_gap",
                unit="m",
                limit=safety.min_gap_m,
                watched=Signal.GAP_M,
                condition=signal(Signal.GAP_M) >= safety.min_gap_m,
                threshold=safety.min_gap_m,
                stay_above=True,
            ),
            SafetyRequirement(
                name="min_gap_ahead",
                unit="m",
                limit=safety.min_gap_ahead_m,
                watched=Signal.GAP_AHEAD_M,
                condition=signal(Signal.GAP_AHEAD_M) >= safety.min_gap_ahead_m,
                threshold=safety.min_gap_ahead_m,
                stay_above=True,
            ),
            SafetyRequirement(
                name="braking_comfort",
                unit="m/s2",
                limit=safety.comfort_deceleration_mps2,
                watched=Signal.ACCELERATION_MPS2,
                condition=eventually(acceleration >= -safety.comfort_deceleration_mps2, 0.0, sustained_s),
                threshold=-safety.comfort_deceleration_mps2,
                stay_above=True,
            ),
            SafetyRequirement(
                name="acceleration",
                unit="m/s2",
                limit=safety.max_acceleration_mps2,
                watched=Signal.ACCELERATION_MPS2,
                condition=eventually(acceleration <= safety.max_acceleration_mps2, 0.0, sustained_s),
                threshold=safety.max_acceleration_mps2,
                stay_above=False,
            ),
            SafetyRequirement(
                name="speed_limit",
                unit="m/s",
                limit=max(tolerance_mps, settings.least_speed_scale_mps),
                watched=Signal.SPEED_MPS,
                condition=signal(Signal.SPEED_MPS) <= signal(Signal.SPEED_LIMIT_MPS) + tolerance_mps,
                threshold=tolerance_mps,
                stay_above=False,
            ),
            SafetyRequirement(
                name="no_red_entry",
                unit="",
                limit=RED_ENTRY_THRESHOLD,
                watched=Signal.RED_ENTRY,
                condition=signal(Signal.RED_ENTRY) <= RED_ENTRY_THRESHOLD,
                threshold=RED_ENTRY_THRESHOLD,
                stay_above=False,
            ),
        ]

    @staticmethod
    def evaluate(telemetry: DrivingScenarioTelemetry,
                 safety: DrivingSafetyReq | None = None) -> DrivingSafetyEvaluation:
        """Check a run against the safety requirements, each written as `always (condition)`.

        Args:
            telemetry: The run.
            safety: The limits to check. Defaults to those the run was driven with.

        Returns:
            Whether each requirement was kept, by what margin, and when the
            margin was least, and the run's close calls.

        Raises:
            ValueError: If the telemetry has no samples.
        """
        if not len(telemetry):
            raise ValueError("the telemetry has no samples")
        safety = safety or telemetry.driver.safety
        trace = Driver.trace(telemetry)
        results = [_check(requirement, trace) for requirement in Driver.requirements(safety)]
        return DrivingSafetyEvaluation(
            scenario_name=telemetry.scenario_name,
            outcome=telemetry.outcome,
            duration_s=telemetry.duration_s,
            distance_m=telemetry.distance_m,
            collisions=len(_moving_collisions(telemetry)),
            requirements=tuple(results),
            scenario_fingerprint=telemetry.scenario_fingerprint,
            close_calls=find_close_calls(telemetry, safety),
        )

    @staticmethod
    def trace(telemetry: DrivingScenarioTelemetry) -> dict:
        """The run's signals as the requirements see them.

        The two gap signals change in two ways, and every other signal is as recorded.
        The gap ahead counts pedestrians and vehicles in the car's path, so its
        requirement also checks the distance the car keeps when it follows.

        - A gap is capped at `gap_cap_m`, so that no road user at all reads as
          "at least that far" instead of the recorded placeholder `NO_GAP_M`.
        - While the car stands still, a gap reads as the cap. A road user that
          comes close to a stopped car is not a gap the driver left.
        """
        settings = CONFIG.driver.evaluation
        cap_m = settings.gap_cap_m
        speeds = telemetry.signals[Signal.SPEED_MPS]
        trace = dict(telemetry.signals)
        for gap_signal in (Signal.GAP_M, Signal.GAP_AHEAD_M):
            trace[gap_signal] = [
                min(gap, cap_m) if abs(speed) >= settings.moving_above_mps else cap_m
                for gap, speed in zip(telemetry.signals[gap_signal], speeds)
            ]
        return trace


def _check(requirement: SafetyRequirement, trace: dict) -> RequirementResult:
    """Check one requirement against a run's trace, and find the sample where its margin was least."""
    formula = requirement.formula
    robustness = formula.robustness(trace)[0]
    margins = requirement.margins(trace)
    worst = margins.index(min(margins))
    return RequirementResult(
        name=requirement.name,
        formula=str(formula),
        unit=requirement.unit,
        limit=requirement.limit,
        robustness=robustness,
        margin_ratio=robustness / requirement.limit,
        worst_time_s=trace[Signal.TIME_S][worst],
        worst_value=trace[requirement.watched][worst],
    )


def _moving_collisions(telemetry: DrivingScenarioTelemetry) -> list:
    """The collision events at which the car was moving faster than the least impact speed."""
    least_mps = CONFIG.driver.evaluation.least_impact_speed_mps
    events = telemetry.events_of(TelemetryEventKind.COLLISION)
    return [event for event in events if _speed_at(telemetry, event.time_s) > least_mps]


def _speed_at(telemetry: DrivingScenarioTelemetry, time_s: float) -> float:
    """The car's speed at the tick nearest to a moment of the run."""
    times = telemetry.signals[Signal.TIME_S]
    index = min(range(len(times)), key=lambda i: abs(times[i] - time_s))
    return abs(telemetry.signals[Signal.SPEED_MPS][index])
