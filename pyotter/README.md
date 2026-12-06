<p align="center">
  <img src="../docs/assets/otter_static.jpg" alt="The OTTER mascot: an otter in driving goggles at the wheel of a small blue car" width="360">
</p>

# pyotter


## OTTER

**Optimizing Travel Through Environmental Risk**

A python library for risk-aware navigation in CARLA

## Architecture

### Global / Base Class

Global entities:
- world hazard library (WHL)- specifies all hazards supported in OTTER
- world road graph (WRG) - a list of road segments in the provided CARLA map
- driving safety requirements (DSR) - the driving safety requirement spec (stopping distance, aceeleration)


### World module

The world module handles risk modelling and world generation.

World module entities:
- world hazard spawns (WHS) - the hazards that occur in one run, rolled from the probabilities and a seed

The forecast is stored on the WRG, not in a separate entity. Event probabilities are per segment. Condition forecasts (chance, severity, variability) and the time of day are per world. `World.summarize(graph)` gives a forecast in a few numbers, and `World.identify_forecast(graph)` names the forecast in `config.yaml` that a graph carries, if any.


### Planning module

The planning module creates a risk-optimized waypoint route given the enviornmental probability model.

Planning module entities:
- Planner computed waypoints (PCW) - a list of navigation segments and their target speeds


### Driving module

The driving module runs ego actors in CARLA based on the provided entities and configurations

Driving module entities:
- Driving scenario telemetry (DST) - the telemetry (speed, acceleration, bounds) of a scenario run
- Driving safety evaluation (DSE) - evaluated score based on the safety critera 

Telemetry records the path of each pedestrian while it is in the run, as `road_users`. `Driver.road_users(telemetry, graph)` returns those paths. For a run recorded before pedestrians were tracked, it rebuilds them from the run's start and end events and marks them `rebuilt`. A rebuilt walker walks the straight line it was sent on, with this version's walker settings.

`ScenarioStore(root)` keeps scenarios on disk. `store.save(scenario)` writes the forecast, the spawns and the route each to a file of its own, then a small manifest that names them by fingerprint and holds the driver, and returns the manifest's path. `store.load(path)` reads a manifest and its files back into a `DrivingScenario`, and refuses one whose files are missing or changed. `ScenarioStore.of(path)` finds the store a manifest is kept in.

`Driver.catalog(paths)` reads stored scenarios for viewing and groups them by the forecast file they share, then by the spawns file they share. It reads a scenario whose driver has fields this version does not know, which `ScenarioStore.load` refuses.

`Driver.run(scenario, record=folder)` also records the drive from a camera on the car's hood, writing one PNG per simulation tick into `folder`. It needs a CARLA server that renders. `Driver.video(folder, delta_s)` encodes those frames with ffmpeg to an mp4 beside the folder, at one frame per tick, so the video plays in real time. On the command line, `python -m pyotter drive SCENARIO --record` does both, and `python -m pyotter video SCENARIO` encodes a recorded drive's frames again, for example on a machine that has ffmpeg. Add `--hud` to either command to also write `NAME-hood-hud.mp4`, the video with the run's telemetry drawn over it by `Visualize.hud`. `video --hud` also works on a recording whose frames were already encoded and removed, since it draws over the mp4.


### Visualize module

The visualize module draws every figure: the map, the forecast, a roll, planned routes, and driven runs. It reads the entities of the other modules, and none of them import it.

```python
from pyotter import Visualize

Visualize.topology(graph)
Visualize.hazards(graph, library)
Visualize.spawns(graph, library, spawns)
Visualize.routes(graph, routes)
Visualize.scenario(graph, library, spawns, route)   # one route over one roll, on one map
Visualize.speed(runs)
Visualize.gap(runs)
Visualize.acceleration(runs)
Visualize.requirements(runs)   # one figure per safety requirement
Visualize.telemetry(run)       # one run's signals, one panel above the other
Visualize.evaluation(run)      # one run against each safety requirement, one panel above the other
Visualize.save_card(figure, "card.png", caption)   # a PNG with a caption along its bottom; closes the figure
Visualize.replay(run, scenario, "run.rrd")   # a Rerun recording; open it with `rerun run.rrd`
Visualize.hud(run, "run-hood.mp4")   # the hood video with telemetry drawn over it, as run-hood-hud.mp4
Visualize.hud_frame(run, index)      # one frame of that display, to preview it
```

Labels, colors, layout, and plotting code belong here and nowhere else. The colors and sizes are the `view` section of `config.yaml`. matplotlib is optional (`pip install 'pyotter[view]'`) and is imported only when a figure is made. The heads-up display is drawn with Pillow, which comes with matplotlib, and needs ffmpeg and ffprobe on the PATH to lay it over a video. rerun is optional in the same way (`pip install 'pyotter[replay]'`, Python 3.11 or later).


## Concepts

### Hazards

- Events are modeled per segment using a probability vs. time distribution (e.g. probability of a pedestrian spawning on that segment at that second)
- Conditions are modeled at the world level: one forecast per condition (chance, severity, how much severity can vary), and applies to the whole run
- Sun is a time-of-day setting whose glare is computed per lane from the lane's heading, and scaled down by rain/fog.
- Night uses the same time-of-day setting: once the sun is below the horizon, visibility drops everywhere
- Some pedestrians wait at the curb and step out when the car gets close. The chance is in the forecast so the planner can use it, and the distance is part of the roll
- Named forecasts in config.yaml make the scenario set, from clear-noon to storm-crowds, and `otter scenario make` in use-pyotter rolls seeds of each for all three route modes

## Guidelines

### Modules

Each module should follow a template:
- models - contains all schema, entities
- api - contians runnable entrypoints for module usage
- tests - contains module-specific tests
- docs - contains module-specific usage
- utilities.py - for internal module utilities (private to the module, no export)
- {classname}.py - include a dedicated python file per class

### Core

- For public utilies used in all classes, define and export them in `core/utilities/`
- For public schema, models, include them in `core/models/`

### Configuration

`config.yaml` defined the library + schema version and all tunable value.

Example

```python
from pyotter.core.utilities.config import CONFIG

CONFIG.safety.min_gap_m
CONFIG.driver.controller.speed_gain
```

- A model's default comes from the config (`min_gap_m: float = CONFIG.safety.min_gap_m`)
- A stored scenario keeps the driver values in its manifest and the planner values in its route file
- Names with a fixed set of values are enums

### Files

- Every entity saves to JSON, compressed when the path ends in `.gz`. The same entity always gives the same bytes, so a file's fingerprint (the SHA-256 of its bytes) identifies its content
- A `ScenarioStore` keeps each file as `ROOT/vN/KIND/NAME.SHORT.SUFFIX`, where KIND is `forecasts`, `spawns`, `routes` or `scenarios` and SHORT is the first 12 characters of the fingerprint. A file whose bytes are already kept is not written again, so scenarios that share a roll or a route share its file
- A scenario's fingerprint is that of its manifest (`scenario.fingerprint`), and `scenario.inputs` holds those of its forecast, spawns and route files. Telemetry records them as `scenario_fingerprint` and `scenario_inputs`, and evaluations record `scenario_fingerprint`, so a run names the exact files it drove

### Code Style

- Use google style python docstrings
- Do not declare tunable parameters as globals in the same file; use the yaml config
- Keep classes short, reable, and favor clarity over compacted synatx
