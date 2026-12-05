# Run

A run is what happened when a scenario was driven. Its telemetry records the car's speed, gaps, braking and every event, tick by tick. Its evaluation checks that telemetry against six safety requirements: no collision, a safe gap to people, a safe gap ahead, comfortable braking, gentle acceleration, and the speed limit.

Runs come from driving, so there is no `make`. See [scenario.md](scenario.md#drive-it).

Notebook: [run.ipynb](run.ipynb)

## Look at It

```bash
uv run otter run list                         # every run, here and in the library
uv run otter run list heavy-rain-seed1        # the runs of one roll
uv run otter run show 20261205T              # one run, by the start of its id
```

`show` prints the outcome, the time and distance, the collisions, and whether each requirement held. The notebook draws speed, gaps and acceleration, compares the three drivers, and can write a replay to watch in Rerun.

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

`runs/v1/telemetry/SCENARIO/RUN-telemetry.json.gz` holds the signals and events. `RUN-evaluation.json` beside it holds the verdict for each requirement. SCENARIO is the scenario's name and short fingerprint. Cluster run IDs contain the UTC start time and job ID. Imported run IDs use the telemetry file’s modification time in UTC followed by `-local`.

Driving a stored scenario records its full manifest fingerprint in `scenario_fingerprint` and the forecast, spawns and route fingerprints in `scenario_inputs`.
