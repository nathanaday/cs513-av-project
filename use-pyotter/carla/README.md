# Driving Scenarios in CARLA

This folder holds the launch scripts for driving a pyotter scenario on a CARLA 0.9.16 server. The reader is a teammate who has a stored scenario and wants its telemetry.

One command does the driving in every environment:

```bash
python -m pyotter drive runs/v1/scenarios/NAME.SHORT.json -o runs/
```

It connects to a running CARLA server, drives the scenario, writes `NAME-telemetry.json.gz` to the `-o` folder (beside the manifest without it), and prints the safety evaluation. Add `--record` to also save a video from a hood camera, on a server that renders (see [Recording a Hood Camera Video](#recording-a-hood-camera-video)). Docker starts and stops the server. On macOS and CARC, start the server separately.

A scenario is stored as a small manifest that names a forecast file (the road graph with its forecast), a spawns file (the rolled hazards) and a route file by fingerprint, and holds the driver. `drive` finds those files in the same store, `runs/v1/forecasts/`, `runs/v1/spawns/` and `runs/v1/routes/`, and refuses to drive if one is missing or changed. Make scenarios with `uv run otter scenario make`, or download them with `uv run otter scenario pull SCENARIO`. Both put them in `use-pyotter/runs/`. See [guides/scenario.md](../guides/scenario.md).

| Environment | Status on November 22, 2026 |
|---|---|
| macOS with the Wine wrapper | Driven: three scenarios arrived and produced telemetry |
| CARC Discovery | Rehearsed against stand-ins for Slurm and Apptainer, not yet run on the cluster |
| Docker on Linux with an NVIDIA GPU | Written, not yet run |

## CARC Discovery

See [the lab's README](../README.md). In short, from `use-pyotter/` on a login node:

```bash
uv sync
uv run carla-server
uv run otter-drive SCENARIO
```

To drive many scenarios in parallel, each shard with a server of its own: `uv run otter-drive SCENARIO ... --shards`. The lab's README covers it under [Drive Many Scenarios in Shards](../README.md#drive-many-scenarios-in-shards).

To record the hood camera there, start the server with `uv run carla-server --render` and drive with `uv run otter-drive SCENARIO --record`, with `--hud` for the display. The lab's README covers it under [Record a Drive](../README.md#record-a-drive).

## The Toolchain Image

`image/` builds one image for CARC and Docker: the `carlasim/carla:0.9.16` server, a `carla-server` command that starts it without a window, a Python 3.10 at `/opt/otter/venv` with the CARLA client, PyYAML and matplotlib, and ffmpeg. It also holds `nvidia_icd.json`, which names the NVIDIA driver to Vulkan when CARLA renders under Apptainer. pyotter is not in the image. It is imported from the checkout through `PYTHONPATH`.

`.github/workflows/toolchain-image.yml` builds the image and pushes it to the GitHub container registry under the name in `use-pyotter/otter.yaml`.

## macOS with the Wine Wrapper

From the repository root, use the manifest produced by the heavy-rain example in the scenario guide.

```bash
use-pyotter/carla/wine/server start
use-pyotter/carla/wine/pyotter drive use-pyotter/runs/v1/scenarios/town10-heavy-rain-seed1-naive.*.json -o use-pyotter/runs/
use-pyotter/carla/wine/server stop
```

`server start` returns once the server answers, which takes a few minutes. The server runs without rendering, so the weather has no visible effect, and camera sensors are not available. `server stop` ends every Wine process of the wrapper. Set `CARLA_APP` if the wrapper is not at `~/Applications/Sikarugir/CARLA.app`.

The same wrapper exports a map as a pyotter template. The server loads the map, and the template and its signals file go to `pyotter/templates/`:

```bash
use-pyotter/carla/wine/pyotter export-map Town05_Opt town05
```

### Recording a Hood Camera Video

A drive can also be recorded from a camera on the car's hood, as a video that plays in real time:

```bash
use-pyotter/carla/wine/pyotter drive use-pyotter/runs/v1/scenarios/town10-heavy-rain-seed1-naive.*.json -o use-pyotter/runs/ --record
```

Recording needs a CARLA server that renders, such as CARLA started with its window. The server that `server start` runs uses `-nullrhi` and crashes when a client spawns a camera, so recording is off unless `--record` is given.

The drive writes one PNG per simulation tick to `NAME-hood/` beside the telemetry, then encodes them to `NAME-hood.mp4` at one frame per tick (20 frames per second for a 0.05 s tick). The Windows Python cannot run the Mac's ffmpeg, so after a recorded drive the wrapper runs `python -m pyotter video` on the Mac with the same scenarios and `--output`. That step uses the repo's `.venv` Python, or `PYOTTER_HOST_PYTHON` if set, and needs ffmpeg on the PATH (`brew install ffmpeg`). Without ffmpeg the frames stay in place and the ffmpeg command that would encode them is printed. At the default 1280 by 720, each frame takes on the order of a megabyte, so the frames are deleted once the video is written; pass `--keep-frames` to keep them. The camera's mount, image size, and field of view are under `driver.runner.camera` in `pyotter/config.yaml`.

Add `--hud` to also write `NAME-hood-hud.mp4`: the same video with the run's telemetry drawn over each frame. The display shows the speed against the planned speed, the driver's chosen speed and the limit; the acceleration against the comfort threshold and the car's braking limit; throttle, brake and steering; the time, progress along the route, the gap ahead and how far the driver can see; and a banner for each event, such as a pedestrian coming into sight or a collision, for 3 seconds after it happens. Frame k of the video shows the world at telemetry sample k, so each frame gets the values of its own tick. Under Wine the display is drawn in the encoding step on the Mac. To add a display to a drive recorded earlier, run `python -m pyotter video SCENARIO --hud` with the drive's scenarios and `--output`; it draws over `NAME-hood.mp4` when the frames are gone. The display's colors and layout are under `view.hud` in `pyotter/config.yaml`.

The camera only renders: the physics, and therefore the telemetry, are the same as in an unrecorded drive. The telemetry's `provenance.hood_camera` names the frames folder.

The wrapper's Windows Python runs pyotter from this repo, so it needs PyYAML, which pyotter reads its config with. The toolchain image has it for CARC and Docker. In the wrapper, install it once with that Python's own pip (`python.exe -m pip install pyyaml`) if `import yaml` fails.

## Docker

On Linux with Docker and the NVIDIA container toolkit:

```bash
use-pyotter/carla/docker/run use-pyotter/runs/v1/scenarios/town10-heavy-rain-seed1-naive.*.json
```

The scenarios must be stored in `use-pyotter/runs/`, and their telemetry is written there. The script starts the server and the client from the toolchain image, building it first if it is not available, then drives and stops the server.

## Evaluating Telemetry

Evaluation needs no simulator and no extra packages:

```bash
python -m pyotter evaluate use-pyotter/runs/*-telemetry.json.gz
```

For runs in the library mirror, use `use-pyotter/runs/v1/telemetry/*/*-telemetry.json.gz`. The command prints each run's verdict per safety requirement, and for several runs the share that kept each requirement. The exit status is 1 if any run breached a requirement. Add `--save` to write each evaluation as JSON.

## What a Rolled Hazard Does in the Simulator

| Hazard | Effect |
|---|---|
| `wet_road` | Lowers the car's tire friction in proportion to its severity |
| `low_visibility` | Shortens how far ahead the driver notices other road users |
| Sun glare | Shortens that distance further while the car heads toward the sun |
| `pedestrian` event | Places a walker at the event’s time and location. Its motion specifies whether it stands, walks along the road or crosses, and when it starts moving |

The weather is also set to match, but that changes only what a camera would see.
