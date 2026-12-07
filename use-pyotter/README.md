# use-pyotter

This folder holds the commands that make scenarios with pyotter, store them in a shared library on Hugging Face, and drive them in CARLA 0.9.16 on CARC Discovery. It is written for a teammate who wants to make a forecast, plan a route, roll a scenario, or collect runs.

## Data Flow

Five modules pass files to each other. Each module reads the files above it and writes one file below it.

<img src="images/data-flow.png" width="560" alt="The five modules and the files between them">

### World Generator

<img src="images/flow-world.png" width="300" alt="The map goes into the World Generator, which writes a forecast">

The World Generator reads a map and writes a **forecast**. A forecast gives every lane a chance per second that a pedestrian or a red-light runner starts there. It also gives each weather condition a chance and a strength, and it sets the time of day. Its file contains the map, so the later modules read the road graph from it.

### Planner

<img src="images/flow-planner.png" width="420" alt="The forecast and the graph go into the Planner, which writes a route">

The Planner reads the forecast and writes a **route**: the lanes to drive and a target speed on each. It has three modes.

| Mode | Plans |
|---|---|
| `naive` | The quickest trip at the speed limits |
| `risk-aware` | The lowest sum of travel time and predicted risk |
| `cautious` | The naive trip with a lower speed cap |

The Planner never reads spawns.

### Scenario Generator

<img src="images/flow-scenario.png" width="420" alt="The forecast and a seed go into the Scenario Generator, which writes spawns">

The Scenario Generator rolls a forecast with a seed and writes **spawns**: what happens in one run. Spawns hold the weather, the sun, and where and when each pedestrian, traffic car and red-light runner appears. One forecast and one seed always give the same spawns. It then writes a **scenario**: a small file that names one forecast, one spawns file and one route by fingerprint and holds the driver's settings.

### Driver

<img src="images/flow-driver.png" width="520" alt="The route, the graph and the spawns go into the Driver, which writes telemetry">

The Driver runs one scenario in CARLA and writes **telemetry**: the car's speed, pedals, acceleration, gaps to other road users and every contact, 20 times per second. A drive can also be recorded as a video from the car's hood.

### Safety Evaluation

<img src="images/flow-evaluation.png" width="300" alt="Telemetry goes into the Safety Evaluation, which writes results">

The Safety Evaluation reads telemetry and writes an **evaluation**, which the diagram calls results. It holds the outcome of the run, a verdict and a margin for each of seven safety requirements, and the run's close calls. A close call is a moment the car had to brake hard to stay clear of a road user. A telemetry file and its evaluation together are a **run**.

## The Library

The library is one Hugging Face dataset, [otter-usc/otter-library](https://huggingface.co/datasets/otter-usc/otter-library). Files made or downloaded on a machine go in `runs/`, which has the same layout and which git ignores.

```
v1/
  forecasts/   NAME.SHORT.json.gz             NAME.SHORT.png
  spawns/      NAME-seedN.SHORT.json.gz       NAME-seedN.SHORT.png
  routes/      NAME-MODE.SHORT.json.gz        NAME-MODE.SHORT.png
  scenarios/   NAME-seedN-MODE.SHORT.json     NAME-seedN-MODE.SHORT.png
  telemetry/
    NAME-seedN-MODE.SHORT/
      RUN-telemetry.json.gz                   RUN-telemetry.png
      RUN-evaluation.json                     RUN-evaluation.png
      RUN-hood.mp4, RUN-hood-hud.mp4          recorded drives only
```

- **`v1`** is pyotter's schema version. Files of a later schema go to a folder of their own.
- **`NAME`** is the map and the forecast, such as `town01-night-runners`.
- **`SHORT`** is the first 12 characters of the SHA-256 of the file's bytes. A changed file gets a new name, and a file is stored once however many scenarios use it.
- **`RUN`** is the UTC time the drive started and its job ID, such as `20261207T055530Z-15839198`.

Every file is checked against pyotter's schema before upload and after download.

## Cards

Every file has a card beside it: a PNG of what the file holds. `make` and a drive draw the cards of the files they write, and `push` and `pull` move each card with its file. A card's caption names its file and the commit that drew it. The cards below come from `town01-night-runners`.

### Forecast

![Forecast card](images/card-forecast.png)

The forecast card has one map per hazard. Each lane is shaded by the chance per second that an event starts there, and the weather maps are shaded by expected severity. In this forecast, red-light runners are likely at one junction only.

### Route

<img src="images/card-route.png" width="480" alt="Route card">

The route card draws the route on the map from A to B, shaded by target speed, with the target speed along the route below it. This route is the risk-aware one, which goes around the junction with the runners.

### Spawns

![Spawns card](images/card-spawns.png)

The spawns card has the same maps as the forecast card, with a dot where each event starts and each weather condition at its rolled strength. Its timeline shows when each event starts.

### Telemetry

<img src="images/card-telemetry.png" width="640" alt="Telemetry card">

The telemetry card plots five signals over the time of the run:

- Speed, against the plan and the limit
- Throttle and brake
- Acceleration, against its limits
- The gap to the nearest road user ahead
- The gap to the nearest road user in any direction

A scenario card draws the route over the spawns on one map. An evaluation card has one chart per safety requirement.

## Quick Start

Run every command from `use-pyotter/`.

```bash
uv sync
uv run hf auth login      # a token with write access to the otter-usc organization
uv run otter-check        # lists what is set up and what is missing
```

The `otter` command has the same verbs for every file type:

```bash
uv run otter TYPE make    # TYPE is forecast, spawns, route or scenario
uv run otter TYPE list    # every file, here and in the library
uv run otter TYPE show NAME
uv run otter TYPE push    # upload new files
uv run otter TYPE pull NAME
```

Runs come from driving, so `otter run` has no `make`. [guides/](guides/README.md) has a page and a notebook for each type.

### Create a Forecast

Add the forecast under `world.forecasts` in `pyotter/config.yaml`, then make it by name:

```bash
uv run otter forecast make heavy-rain
uv run otter forecast show heavy-rain
```

A study scenario has its forecast in `study.yaml`, with its map and the story its routes must show. `uv run otter study check` plans every study scenario and reports the ones whose routes do not show their story.

### Plan a Route

```bash
uv run otter route make heavy-rain --mode risk-aware
uv run otter route make heavy-rain                    # all three modes
uv run otter route show heavy-rain-risk-aware
```

The trip, the risk scale and the hazard weights are under `build` in `otter.yaml`, and under `planner` and `trips` in `study.yaml` for study scenarios. Other constants of the Planner are under `planner` in `pyotter/config.yaml`. A changed setting gives a route with a new fingerprint, and the forecasts and spawns stay as they are.

### Roll a Scenario

```bash
uv run otter spawns make heavy-rain --seed 1 2 3          # spawns only
uv run otter scenario make heavy-rain --seed 1 --mode naive
uv run otter scenario make heavy-rain --seed 1            # every mode on one roll
uv run otter scenario push
```

`scenario make` also makes the forecast, spawns and route it needs. The drivers of one roll share their forecast and spawns files, so they meet the same hazards.

To roll the study again:

```bash
uv run otter study lock        # makes the 312 study scenarios and lists them in study.lock
uv run otter scenario push
git add study.lock && git commit && git push
```

Make scenarios on one machine, the laptop. The same inputs give files with other fingerprints on Linux, so CARC only drives what `study.lock` names.

### Run on CARC

Set up once per account on a Discovery login node:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone https://github.com/nathanaday/cs513-av-project.git && cd cs513-av-project/use-pyotter
uv sync
uv run hf auth login
uv run otter-check
```

Drive one scenario on a server:

```bash
uv run carla-server                          # queues a GPU job and waits until CARLA answers
uv run otter-drive town01-night-runners-seed1-naive
tail -f logs/JOB.log
uv run carla-server stop                     # frees the GPU
```

To record the drive, start the server with `--render` and add `--record --hud` to `otter-drive`.

Drive the study in shards. Each shard is one GPU job that starts its own CARLA server and drives 20 scenarios, and 10 shards run at once:

```bash
uv run otter-drive --study --shards --limit 3     # a trial shard of three scenarios
uv run otter-drive --study --new --shards         # every scenario that has no run yet
squeue --me
grep -h "done:" logs/JOB_*.log                    # one line for each shard that has ended
```

Wait until the queue is empty before running `--new` again, because it counts finished runs only.

Each drive saves its run under `runs/v1/telemetry/` and uploads it. Afterwards:

```bash
uv run otter run push     # upload any run a job could not
uv run otter run list
uv run otter run pull     # on the laptop, download every run
```

`otter.yaml` holds the Slurm account, the job sizes and the shard sizes. [carla/README.md](carla/README.md) covers driving on a Mac or with Docker.

## Open Items for the Planner Team

Round 1 drove the 13 study scenarios with 12 seeds and both drivers, 312 runs. On the 132 pairs where the two drivers took different roads, the risk-aware driver had 0.51 close calls per run and the naive driver had 1.47. We changed the Planner's risk model as little as we could to get there. These items are open.

1. **The weights are placeholders.** The study uses a risk scale of 2, a pedestrian weight of 50 and a red-light-runner weight of 1000 (`planner` in `study.yaml`). The other forecasts use a pedestrian weight of 20 (`build` in `otter.yaml`). We picked these values so that each scenario's routes show its story, and nothing else supports them. After a change, `uv run otter study check` reports which scenarios still show their stories.
2. **The planned time leaves out pedestrians and short sight.** The time model has no term for yielding to pedestrians or for the lower speed the driver holds in fog and at night. Four of the naive routes on town10 were planned at 108 to 112 s and took 166 to 207 s on average. The Planner predicted the risk-aware road to be 4 to 40 s slower in all five town10 scenarios, and it was faster in four of them.
3. **Slowing down on the same road did not help.** In `town03-market-crowd` both drivers take the same road and the risk-aware driver slows to 20 km/h on some lanes. It had 23 severe close calls where the naive driver had 16. Twelve pairs are too few for a claim, so check whether the speed choice lowers measured risk.
4. **Three traffic constants are out of date.** `k_ref`, `signal_delay_s` and `queue_delay_s` in `pyotter/config.yaml` were fit at a 30 km/h limit, and the limit is now 50 km/h. `stop_loss_s` was fit from 8 drives. `calibrate_traffic.py` and `calibrate_lights.py` fit them again.
5. **Predicted risk has not been compared with measured risk.** Each route file records its predicted penalty, and each evaluation records margins and close calls. No analysis yet says whether a higher predicted penalty goes with more close calls.
