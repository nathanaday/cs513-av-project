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


### Maps

A map is a template in `templates/`: `NAME.json.gz`, a WRG with no forecast, and `NAME.signals.json`, the junction lanes its traffic lights control, each with its light's green time and cycle time. On the four maps every light is green for 10 s, and a junction's cycle is 30, 45 or 60 s for two, three or four lights that take turns. `WorldRoadGraph.from_template(NAME)` loads one.

| Template | CARLA map | Segments | Junctions | Junctions with lights |
|---|---|---|---|---|
| `town01` | Town01_Opt | 124 | 12 | 12 |
| `town03` | Town03_Opt | 417 | 31 | 11 |
| `town05` | Town05_Opt | 486 | 21 | 15 |
| `town10` | Town10HD_Opt | 168 | 9 | 5 |

`python -m pyotter export-map MAP NAME` reads a template from a running CARLA server, which loads the map first. The export of Town10HD_Opt gives the `town10` template segment for segment. `driver/map_export.py` holds the export and takes the server's world, so it imports no `carla`.

Three facts of an exported map differ from the map in CARLA:

- Every segment has a limit of 50 km/h (`driver.map_export.speed_limit_kmh`), the usual limit of a city street. Town01, Town03 and Town05 have speed signs of 30 to 90 km/h, which change a car's limit by the route it has driven. A limit per segment cannot hold that, so the signs are not used. The limit says nothing about bends: the driver slows for those by itself, and the planner counts the time they cost (`bends` in `config.yaml`).
- The car obeys traffic lights and no stop sign. Town03 has 20 stop signs and Town05 has 33, so a junction without lights is uncontrolled for the car.
- A successor that starts more than 1 m to the side of its lane's end is left out, because the car follows centerlines. Town03 has one, a lane merge from `r1608.s0.l-2` to `r1608.s1.l-1`. The export prints each one it leaves out.


### World module

The world module handles risk modelling and world generation.

World module entities:
- world hazard spawns (WHS) - the hazards that occur in one run, rolled from the probabilities and a seed

The forecast is stored on the WRG, not in a separate entity. Event probabilities are per segment. Condition forecasts (chance, severity, variability) and the time of day are per world. `World.summarize(graph)` gives a forecast in a few numbers, and `World.identify_forecast(graph)` names the forecast in `config.yaml` that a graph carries, if any.

A forecast places more pedestrians at named places. `hotspots` multiplies the rate in a junction, and `road_hotspots` multiplies it on every lane of a road outside the junctions, for people who cross mid-block. `ahead_on_road` sets the share of those who wait at the curb and step out in front of the car.

A forecast can also put traffic on the map. `traffic_per_km` on a segment is the density of traffic cars there, and `signal_lanes` on the WRG lists the junction lanes whose traffic lights are in force. The lanes a map's lights control are a fact of the map, kept in `templates/MAP.signals.json`. The roll places each traffic car and draws its blueprint, its speed and every turn it takes, so a run draws nothing. A red-light runner is an event on a light-controlled junction lane that carries the car that runs the light.

A run resets every traffic light, so with nothing else every junction of every run starts at the start of its cycle, and a route's driven time depends on the pattern of phases it happens to meet. On Town01 with that reset alone, one route took 194 s in every undisturbed run and a route 120 m longer took 152 s. A forecast's `signal_lead_s` removes the pattern: for each junction with lights, the roll draws a time from 0 to the lead, and the run lets the lights run in the empty world until each junction's have run for its time, before it places the car. One lead shared by all junctions is not enough, because it moves only the wait at the first light. Traffic Manager is set up before those ticks, because seeding it restarts every light's cycle. A forecast with a lead also holds `signal_cycles`, each signal lane's green and cycle time from the map's signals file, because the wait at a light met at an unknown point of its cycle depends on them.


### Planning module

The planning module creates a risk-optimized waypoint route given the enviornmental probability model.

Planning module entities:
- Planner computed waypoints (PCW) - a list of navigation segments and their target speeds

Traffic and traffic lights lengthen the planned time, in every route mode, and leave the predicted penalty as it is. On a road the time grows with the chance of being held behind a traffic car, and a junction lane with a light adds a mean wait and a wait for the queue before it. On a forecast with a signal lead the mean wait comes from the light's cycle: the car arrives outside the green for the share (cycle - green) / cycle of the time, then waits half the red time on average and loses `stop_loss_s` to the stop. That is 16 s at a light with a 45 s cycle and 23 s at one with a 60 s cycle. On a forecast without a lead it is the constant `signal_delay_s`, 9.1 s, which is the wait of the one fixed phase its calibration drives met. The constants are `planner.traffic` in `config.yaml`, fit by `use-pyotter/calibrate_traffic.py` and `use-pyotter/calibrate_lights.py`. With the present `stop_loss_s` of 1.0 s, fit at 50 km/h, the two waits are 14 s and 22 s.

A bend lengthens the planned time too. The planner reads each segment's bends from its centerline: a piece whose radius allows less than the chosen speed, at the lateral acceleration `bends.lateral_mps2`, is driven at the speed it allows, and a segment with such a piece loses the time of slowing from its limit to its tightest bend and speeding up again (`planner.speed_changes`). The predicted penalty of a bend is priced at the speed the car drives in it. A route's first and last steps count the start from rest and the stop. On a straight road with no traffic and no lights the time is the length over the speed, plus those two.


### Driving module

The driving module runs ego actors in CARLA based on the provided entities and configurations

Driving module entities:
- Driving scenario telemetry (DST) - the telemetry (speed, acceleration, bounds) of a scenario run
- Driving safety evaluation (DSE) - evaluated score based on the safety critera 

In a run, CARLA's Traffic Manager drives the traffic cars along their rolled itineraries, and pyotter's controller drives the car. The car follows a vehicle ahead in its lane, stops for a vehicle about to cross its route, and stops at a red light. On yellow it stops if it can at its planned braking, or if it cannot reach the line within the yellow time at its speed. It takes each bend of its route at a lateral acceleration of 3 m/s2 or less and brakes ahead of the bend, with the gentler braking it uses for traffic, and it speeds up at 2 m/s2 at most. `driver/traffic.py` holds those rules with no simulator in them, and `driver/traffic_actors.py` holds the Traffic Manager and the lights. A run with traffic first reloads the map, which makes a run with traffic alone repeat exactly. With traffic and many pedestrians together, 7 of 45 runs differed from their repeats by up to 1.6 m in some vehicle's track, with every requirement's verdict unchanged (`docs/traffic-design.md`, Scenario Drives). The target is a run that repeats within a few meters in every track, with the same verdicts: the simulator's physics does not repeat to the last digit, and pyotter does not try to make it.

An evaluation also lists the run's close calls: the moments the car had to brake hard to stay clear of a road user. The requirements can all hold through one, because a stop from low speed is over before the comfort requirement's half second. At every tick the driver records the road user it must stay clear of (`conflict_kind`: a pedestrian, a vehicle ahead, or a crossing vehicle) and the room the car's front has left before touching it (`conflict_room_m`). Only road users count, so a red light, a bend and the destination never make a close call. `driver/close_calls.py` reads the two signals:

- **When one happens:** keeping the safety's minimum gap from that road user would take more braking than the safety's comfort threshold, for at least 0.1 s.
- **How severe it is:** the braking that stops the car in the room it had when the close call began, as a share of the car's braking limit on that run's road (`braking_demand`). The severity is read at the start because the room runs to nothing afterwards whenever the predicted point slides up to the bumper.
- **Its level:** `yield` when comfortable braking was enough to avoid touching, `hard_stop` when it took more, and `beyond_braking` when it took more than the car has, so the car stayed clear only because the road user was not there yet. For that last level `speed_left_mps` is the speed the car would still have had at the road user under full braking, which separates a stop from walking pace from one at 40 km/h.
- **False alarms:** a close call whose conflict lasted under 0.5 s, or whose road user never came within 10 m of the car's center. The driver predicts a vehicle along its velocity for 3 s, so a car that turns can cross the route on paper for a tick or two.

The severity says how hard the car had to brake, and `nearest_m` says how near the road user came. They can disagree: a car that pulls away from a light at 10 km/h needs little braking to stop for a red-light runner that then passes a meter from its bumper. The room is also to the nearest point the road user is predicted to occupy within 3 s, whenever it gets there, so the severity of a crossing vehicle does not count how soon it arrives.

`evaluation.close_calls` holds them, `evaluation.real_close_calls` leaves out the false alarms, and `evaluation.summary()` prints them. Close calls do not change `evaluation.satisfied`. A run driven before the two signals existed has `close_calls` of None. The constants are `driver.evaluation.close_calls` in `config.yaml`.

Traffic Manager listens on a port of the machine that drives, `carla.traffic_manager_port` in `config.yaml` (8000). Two drives at once on one machine, each on a server of its own, need different ports: `python -m pyotter drive SCENARIO --traffic-manager-port N`, or `Driver.run(scenario, traffic_manager_port=N)`.

Telemetry records the path of each pedestrian while it is in the run, as `road_users`. Traffic cars and red-light runners are recorded the same way, sampled every half second. `Driver.road_users(telemetry, graph)` returns those paths. For a run recorded before pedestrians were tracked, it rebuilds them from the run's start and end events and marks them `rebuilt`. A rebuilt walker walks the straight line it was sent on, with this version's walker settings.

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
- Traffic is a density: cars per km of lane on each segment, with a level that varies from run to run. It costs time and carries no penalty
- A red-light runner is an event on a junction lane with a traffic light: a car that enters against a red light. It needs the traffic lights in force, and its weight in the planner is set like any event's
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
