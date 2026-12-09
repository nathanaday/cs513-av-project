"""Record one study run in the Rerun viewer as 1920x1080 video, for part 5.

    cd use-pyotter
    hf download otter-usc/otter-library --repo-type dataset --local-dir analysis/video/assets/library \
        --include "v1/telemetry/town10-morning-sun-seed10-naive.0e224059be35/*"
    uv run --extra notebook python analysis/video/record_replay.py            # both clips, in feedback/
    uv run --extra notebook python analysis/video/record_replay.py --still 60 152.4

Writes the recording with `Visualize.replay`, opens it in a headless Rerun viewer, and saves one
screenshot per video frame with the time cursor and the camera set for that frame. Needs FFmpeg with
libx264 on the path and the scenario in `runs/` (`uv run otter scenario pull`).
"""
import argparse
import copy
import shutil
import subprocess
import time
from pathlib import Path

import numpy
import rerun.blueprint as rrb
from rerun.experimental import ViewerClient

from pyotter import Visualize
from pyotter.modules.driver.models.driving_safety_evaluation import DrivingSafetyEvaluation
from pyotter.modules.driver.models.driving_scenario_telemetry import DrivingScenarioTelemetry, Signal
from pyotter.modules.driver.scenario_store import ScenarioStore

ROOT = Path(__file__).resolve().parent
LAB = ROOT.parents[1]
SCENARIO = "town10-morning-sun-seed10-naive.0e224059be35"
RUN = "20261207T065131Z-15839311"
RECORDING = ROOT / "assets" / "rerun" / "town10-morning-sun-seed10-naive.rrd"
OUTPUT = ROOT / "feedback"
PORT = 9911
SIZE = (1920, 1080)
FPS = 30
ZOOM_STEPS = 3
TIMELINE = "sim"
# The camera, in the recording's frame (x east, y north, z up, meters).
OVERVIEW_TARGET = (0.0, -50.0, 0.0)
OVERVIEW_OFFSET = (0.0, -100.0, 205.0)
FOLLOW_OFFSET = (0.0, -75.0, 105.0)
FOLLOW_SMOOTH_S = 4.0
OVERVIEW_HOLD_S = 3.0
MOVE_IN_S = 6.0
# The cut with the last two close calls, and the fixed time range of its charts.
CUT_S = (135.0, 175.6)
CUT_AXIS_S = (131.0, 178.0)


def load_run():
    manifest = LAB / "runs" / "v1" / "scenarios" / f"{SCENARIO}.json"
    scenario = ScenarioStore.of(manifest).load(manifest)
    folder = ROOT / "assets" / "library" / "v1" / "telemetry" / SCENARIO
    telemetry = DrivingScenarioTelemetry.load(folder / f"{RUN}-telemetry.json.gz")
    evaluation = DrivingSafetyEvaluation.load(folder / f"{RUN}-evaluation.json")
    return scenario, telemetry, evaluation


def chart(name, origin, axis_s):
    axis = None
    if axis_s:
        start = rrb.TimeRangeBoundary.absolute(seconds=axis_s[0])
        end = rrb.TimeRangeBoundary.absolute(seconds=axis_s[1])
        axis = rrb.TimeAxis(view_range=rrb.TimeRange(start, end), zoom_lock=True)
    return rrb.TimeSeriesView(name=name, origin=origin, axis_x=axis, plot_legend=rrb.Corner2D.LeftTop)


def layout(axis_s):
    """The drive and its evaluation on the left, four charts on the right, and a slim time bar."""
    world = rrb.Spatial3DView(name="Drive replay", origin="world", line_grid=False,
                              contents=["$origin/**", "- /world/collisions/**"],
                              eye_controls=rrb.EyeControls3D(position=OVERVIEW_OFFSET, look_target=OVERVIEW_TARGET))
    evaluation = rrb.TextDocumentView(name="Safety evaluation", origin="evaluation")
    charts = rrb.Vertical(
        chart("Speed (km/h)", "signals/speed", axis_s),
        chart("Pedals and steering", "signals/controls", axis_s),
        chart("Requirement: gap to the nearest road user (m)", "requirements/min_gap", axis_s),
        chart("Requirement: braking (m/s²)", "requirements/braking_comfort", axis_s),
    )
    return rrb.Blueprint(
        rrb.Horizontal(rrb.Vertical(world, evaluation, row_shares=[13, 7]), charts, column_shares=[3, 2]),
        rrb.TimePanel(state="collapsed", timeline=TIMELINE, play_state="paused"),
        rrb.BlueprintPanel(state="hidden"),
        rrb.SelectionPanel(state="hidden"),
        rrb.TopPanel(state="hidden"),
    )


class Camera:
    """An eye that opens on the whole map, then follows the car from above and behind."""

    def __init__(self, telemetry, opening):
        signals = telemetry.signals
        self.times = numpy.array(signals[Signal.TIME_S])
        width = max(1, int(FOLLOW_SMOOTH_S / telemetry.delta_s) | 1)
        self.x = self.smooth(numpy.array(signals[Signal.X]), width)
        self.y = self.smooth(-numpy.array(signals[Signal.Y]), width)
        self.opening = opening

    @staticmethod
    def smooth(values, width):
        padded = numpy.pad(values, width // 2, mode="edge")
        return numpy.convolve(padded, numpy.ones(width) / width, mode="valid")

    def eye(self, t):
        """The eye's position and the point it looks at, at sim time `t`."""
        follow_target = numpy.array([numpy.interp(t, self.times, self.x), numpy.interp(t, self.times, self.y), 0.0])
        follow = follow_target + FOLLOW_OFFSET
        if not self.opening:
            return follow, follow_target
        moved = min(1.0, max(0.0, (t - OVERVIEW_HOLD_S) / MOVE_IN_S))
        blend = moved * moved * (3 - 2 * moved)
        overview_target = numpy.array(OVERVIEW_TARGET)
        overview = overview_target + OVERVIEW_OFFSET
        return overview + blend * (follow - overview), overview_target + blend * (follow_target - overview_target)


class Viewer:
    """A headless Rerun viewer showing the recording, driven one frame at a time."""

    def __init__(self, axis_s):
        command = [shutil.which("rerun"), "--headless", "--window-size", f"{SIZE[0]}x{SIZE[1]}", "--port", str(PORT),
                   "--hide-welcome-screen", str(RECORDING)]
        self.process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.client = self.connect()
        application = self.client.get_state().active_recording.split(":")[1]
        layout(axis_s).connect_grpc(application, url=f"rerun+http://127.0.0.1:{PORT}/proxy", make_default=False)
        time.sleep(1.0)
        # The viewer keeps its zoom between sessions, and applies one command per painted frame.
        for command in ["ui.reset_ui_zoom"] + ["ui.zoom_in_ui"] * ZOOM_STEPS:
            self.client.run_command(command)
            self.client.take_screenshot()
        self.blueprint = self.client.get_blueprint().blueprint
        self.eye_path = next(path for path in self.blueprint if path.endswith("/EyeControls3D"))

    def connect(self):
        for _ in range(60):
            time.sleep(0.5)
            try:
                client = ViewerClient.connect(f"rerun+http://127.0.0.1:{PORT}/proxy")
                if client.get_state().active_recording:
                    return client
            except Exception:
                continue
        self.process.kill()
        raise RuntimeError("the Rerun viewer did not open the recording")

    def frame(self, t, eye):
        """A PNG of the viewer at sim time `t`, seen from `eye`."""
        position, target = eye
        blueprint = copy.deepcopy(self.blueprint)
        blueprint[self.eye_path]["EyeControls3D"] = {"eye_up": [0.0, 0.0, 1.0], "position": list(map(float, position)),
                                                     "look_target": list(map(float, target))}
        self.client.set_blueprint(blueprint, of="recording")
        self.client.set_time(TIMELINE, duration=float(t), play_state="paused")
        return self.client.take_screenshot()

    def close(self):
        """Put back the zoom and the recording's own layout, which the viewer would otherwise remember."""
        for command in ["ui.reset_ui_zoom", "recording.reset_blueprint_to_default"]:
            self.client.run_command(command)
            self.client.take_screenshot()
        self.process.terminate()
        self.process.wait(timeout=10)


def record(telemetry, span_s, axis_s, opening, path):
    viewer = Viewer(axis_s)
    camera = Camera(telemetry, opening)
    command = ["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-c:v", "png", "-r", str(FPS), "-i", "-", "-an",
               "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)]
    try:
        viewer.frame(span_s[0], camera.eye(span_s[0]))
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for number in range(int(round((span_s[1] - span_s[0]) * FPS)) + 1):
                t = span_s[0] + number / FPS
                encoder.stdin.write(viewer.frame(t, camera.eye(t)))
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("the video encode failed")
    finally:
        viewer.close()
    print("wrote", path)


def stills(telemetry, times, axis_s, opening, folder):
    viewer = Viewer(axis_s)
    camera = Camera(telemetry, opening)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        for t in times:
            viewer.frame(t, camera.eye(t))
            path = folder / f"replay-{t:06.1f}.png"
            path.write_bytes(viewer.frame(t, camera.eye(t)))
            print("wrote", path)
    finally:
        viewer.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--still", type=float, nargs="+", metavar="SECONDS", help="write these moments as PNG files instead")
    parser.add_argument("--cut", action="store_true", help="with --still, use the layout of the close-call cut")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    options = parser.parse_args()
    scenario, telemetry, evaluation = load_run()
    Visualize.replay(telemetry, scenario, RECORDING, evaluation=evaluation)
    if options.still:
        stills(telemetry, options.still, CUT_AXIS_S if options.cut else None, not options.cut, options.output)
    else:
        options.output.mkdir(parents=True, exist_ok=True)
        end_s = telemetry.signals[Signal.TIME_S][-1]
        record(telemetry, (0.0, end_s), None, True, options.output / "part5-rerun-full.mp4")
        record(telemetry, CUT_S, CUT_AXIS_S, False, options.output / "part5-rerun-close-calls.mp4")
