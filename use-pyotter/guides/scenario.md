# Scenario

A scenario is one drive, ready to run. It names a forecast, a spawns file and a route by fingerprint, and holds the driver's settings: how far it can see and how hard it brakes. It is a small file that points to the others.

Notebook: [scenario.ipynb](scenario.ipynb)

## Make One

```bash
uv run otter scenario make heavy-rain --seed 1 --mode risk-aware   # one scenario
uv run otter scenario make heavy-rain --seed 1                     # all three drivers on one roll
uv run otter scenario make                                         # the full set: every forecast, seed and mode
```

Making a scenario also makes the forecast, spawns and route it needs. The three drivers of one roll share their forecast and spawns files, so they face exactly the same world.

## Look at It

```bash
uv run otter scenario list
uv run otter scenario show heavy-rain-seed1-risk-aware
```

`show` names the three files the scenario uses and what each holds, and gives the path of the card. The card draws the route over the roll on one map: the route shaded by target speed, a dot where each pedestrian starts or a red-light runner enters its junction, a small gray dot where each traffic car starts, and the rolled weather in the subtitle. Below the map, a timeline marks when each event starts, with a dashed line at the planned arrival, so the starts that fall during the drive stand out. The notebook draws the roll and the three routes.

## Share It

```bash
uv run otter scenario push
uv run otter scenario pull heavy-rain-seed1-risk-aware
```

A push uploads the scenario and whichever of its files the library does not have yet. A pull downloads all of them.

## Drive It

On CARC, `otter-drive` pushes the scenario if needed and queues the drive:

```bash
uv run otter-drive heavy-rain-seed1-risk-aware
```

On a Mac or with Docker, see [carla/README.md](../carla/README.md). The result is a [run](run.md).

## Use It in Python

```python
from otterlab import build
from otterlab.library import Library, read
from pyotter.modules.driver import ScenarioStore
from pyotter.modules.planner import RouteMode

(made,) = build.build(["heavy-rain"], seeds=[1], modes=[RouteMode.RISK_AWARE])
scenario = read(made.path)                # a ScenarioFile: graph, spawns, route and driver, for viewing
ready = ScenarioStore.of(made.path).load(made.path)   # a DrivingScenario, ready for Driver.run

Library().push(made.path)
```

## The File

`runs/v1/scenarios/town10-FORECAST-seedN-MODE.SHORT.json` is plain JSON of about 1 KB. It holds the scenario's name, the driver, the tick length, and the name and fingerprint of its forecast, spawns and route files. Its card is `town10-FORECAST-seedN-MODE.SHORT.png`. A scenario cannot be read or driven if any of those files is missing or changed.
