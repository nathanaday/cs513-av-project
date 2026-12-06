# Spawns

Spawns say what actually happens in one run. The world rolls a forecast with a seed: it decides whether each weather condition shows up and how strong it is, and where and when each pedestrian appears. Some pedestrians wait at the curb and step out when the car gets close.

On a forecast with traffic, the roll also places every traffic car and draws its model, its speed and each turn it takes, and decides when and where a car runs a red light. Every traffic car is on the road when the run starts. A red-light runner is the only car that appears during a run: it starts 40 m before its junction, out of the car's sight.

The same forecast and seed always give the same spawns. Change the seed to get a different run of the same forecast.

Notebook: [spawns.ipynb](spawns.ipynb)

## Make One

```bash
uv run otter spawns make heavy-rain --seed 1        # one roll
uv run otter spawns make heavy-rain --seed 1 2 3    # three rolls
uv run otter spawns make                            # every named forecast, the seeds in otter.yaml
```

A roll covers `build.duration_s` seconds, set in `otter.yaml`.

## Look at It

```bash
uv run otter spawns list
uv run otter spawns show heavy-rain-seed1
```

`show` prints the weather that was rolled, the sun, how many pedestrians appear and how many wait for the car, the traffic cars and red-light runners, and which forecast the roll came from, and gives the path of the card. The card draws one map per hazard, with a dot where each pedestrian starts and each condition at the strength it was rolled, and a timeline of when each pedestrian starts. The traffic map has a dot where each traffic car starts, and the red-light-runner map a dot at each junction lane a runner enters. The notebook draws the same figure.

## Share It

```bash
uv run otter spawns push
uv run otter spawns pull heavy-rain-seed1
```

## Use It in Python

```python
from otterlab import build
from otterlab.library import Library, read

path = build.make_spawns("heavy-rain", seed=1)
spawns = read(path)                       # a pyotter WorldHazardSpawns

Library().push(path)
```

## The File

`runs/v1/spawns/town10-FORECAST-seedN.SHORT.json.gz` holds the rolled conditions, the sun, each pedestrian's place, start time and behavior, and each traffic car's start, model, speed and itinerary. It records the hash of the forecast it was rolled from. Its card is `town10-FORECAST-seedN.SHORT.png`, drawn on that forecast.

The planner never reads spawns. Keeping them in their own file makes that rule easy to keep.
