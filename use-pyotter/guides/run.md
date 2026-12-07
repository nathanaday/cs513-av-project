# Run

A run is what happened when a scenario was driven. Its telemetry records the car's speed, gaps, braking and every event, tick by tick. Its evaluation checks that telemetry against seven safety requirements: no collision, a safe gap to people, a safe gap ahead, comfortable braking, gentle acceleration, the speed limit, and no entry into a junction on red.

The evaluation also lists the run's close calls: the moments the car had to brake hard to stay clear of a pedestrian or a vehicle, each with a level (`yield`, `hard_stop` or `beyond_braking`) and the share of the car's braking it needed. They do not change the verdict. `pyotter/README.md` defines them under Driving module.

Runs come from driving, so there is no `make`. See [scenario.md](scenario.md#drive-it).

Notebook: [run.ipynb](run.ipynb)

## Look at It

```bash
uv run otter run list                         # every run, here and in the library
uv run otter run list heavy-rain-seed1        # the runs of one roll
uv run otter run show 20261205T              # one run, by the start of its id
uv run otter run card                         # draw the cards that runs here lack
```

`show` prints the outcome, the time and distance, the collisions, whether each requirement held, and each close call, and gives the paths of the run's two cards:

- **`RUN-telemetry.png`:** the speed against the plan and the limit, the throttle and brake, the acceleration against its limits, the gap to the nearest road user in the car's path against the driver's sight, and the gap to the nearest road user in any direction.
- **`RUN-evaluation.png`:** one chart per safety requirement, with its threshold and an arrow at the moment of least margin. The title names the requirements the run breached. The last chart is the braking the car needed to stay clear of other road users, with each close call shaded in the color of its level.

The notebook compares the three drivers on the same charts and can write a replay to watch in Rerun.

## Share It

```bash
uv run otter run push                         # upload every new local run
uv run otter run push my-telemetry.json.gz    # add a run driven outside CARC
uv run otter run pull heavy-rain-seed1        # download the runs of one roll
```

A drive on CARC uploads its own run. Pass the telemetry path to import a Mac or Docker run and generate its evaluation. Its scenario must already be in the library. With no arguments, `push` retries result files in the local telemetry folders.

## Use It in Python

```python
from otterlab.library import RunLibrary, read
from pyotter import Driver

runs = RunLibrary()
for run in runs.pull("town10-heavy-rain-seed1"):
    telemetry = read(run.local)           # a pyotter DrivingScenarioTelemetry
    print(Driver.evaluate(telemetry).summary())
```

## The Files

`runs/v1/telemetry/SCENARIO/RUN-telemetry.json.gz` holds the signals and events. `RUN-evaluation.json` beside it holds the verdict for each requirement. `RUN-telemetry.png` and `RUN-evaluation.png` are their cards. A run driven with `otter-drive --record` also has `RUN-hood.mp4`, the video from the car's hood camera, and with `--hud` it has `RUN-hood-hud.mp4`, the same video with the telemetry drawn over it. `show` prints their paths, `push` uploads them, and `pull` leaves them in the library. SCENARIO is the scenario's name and short fingerprint. Cluster run IDs contain the UTC start time and job ID. Imported run IDs use the telemetry file’s modification time in UTC followed by `-local`.

Driving a stored scenario records its full manifest fingerprint in `scenario_fingerprint` and the forecast, spawns and route fingerprints in `scenario_inputs`.
