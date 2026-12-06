# Traffic and Red-Light Runners: Design

Status: built on December 5, 2026. The design below is as approved. [Measured Answers](#measured-answers) records what the first step found, and [Build Notes](#build-notes) records where the build departs from the draft.

This document proposes two new hazards for pyotter: ordinary traffic and red-light runners. It is written for the World, Planner, and Runner teams, and assumes the architecture in [`pyotter/README.md`](../pyotter/README.md). "The car" is the one pyotter drives. A "traffic car" is any other vehicle.

## Goals

- **Traffic:** forecast a density of traffic cars on each segment, so that the planner can route around congestion. The effect is on arrival time.
- **Red-light runners:** forecast, per junction, the chance per second that a traffic car enters against a red light, so that the planner can avoid that junction or cross it slowly.
- **Repeatable:** one seed gives one world. The naive, cautious, and risk-aware drivers face the same traffic cars on the same itineraries.
- **Fair:** no traffic car appears in the car's path or in its sight.

In scope, all for the report due on December 10, 2026: the traffic hazard, the red-light-runner hazard, the car's new abilities to follow a vehicle and stop at red, the planner's traffic time model, the new safety requirement, the figures, and a scenario set that uses both hazards.

Out of scope: lane changes, overtaking, right of way at junctions without lights, and traffic as a priced risk.

## Decisions

1. CARLA's Traffic Manager drives every traffic car. pyotter's own controller keeps driving the car, because the study measures that controller: it follows the planned speeds and applies the driver model.
2. The car learns two things that Traffic Manager gives traffic cars for free: to follow a vehicle ahead and to stop at a red light.
3. Every random choice is made in the roll. The run draws nothing.
4. Every traffic car exists when the clock starts, and none leaves. A red-light runner is the only car born during a run.
5. The lights belong to CARLA. Each run resets them, so the cycle starts from the same phase.

## Evidence and Unknowns

What we know:

- The first-pass prototype drove Town10 headless with 120 Traffic Manager vehicles. One 315 m trip took 66 s among 120 vehicles and 53 s among 30 (`carla-work/docs/scenarios.md`).
- The same prototype was not repeatable: one seed arrived in two of three runs and jammed in the third. It ran AI walkers, never reloaded the world, and used a different controller for the car, so the cause was never isolated.
- The prototype picked blueprints at random and its car hit a bus in several runs. This design uses a fixed list of ordinary cars.
- CARLA documents a deterministic mode for Traffic Manager: synchronous mode plus `set_random_device_seed`. Its default target speed is 70% of the limit.
- The 0.9.16 client has `set_path`, `set_desired_speed`, `ignore_lights_percentage`, and `auto_lane_change`, per `typings/carla/`.

What we do not know is listed in the next section, as the questions the first step answers.

## First Step: Measure Traffic Manager

A script in `use-pyotter/`, in the style of `measure_braking.py`, answers five questions on a live server before anything else is built.

| # | Question | Measurement | If the answer is no |
|---|---|---|---|
| 1 | Is a run repeatable? | 30 traffic cars with pinned paths, no walkers, the car on a fixed route, three repeats. Compare every track. Try with and without a world reload. | Reload the world before every run. If that fails too, compare drivers over more seeds instead of run by run. |
| 2 | Do traffic cars keep to `set_path`? | Compare each track with its itinerary. Record what a car does when its path ends. | Use `set_route` turn instructions from the roll. |
| 3 | What do the lights do? | List the lights of each junction, the lanes each one controls, and the cycle after a reset, twice. | Store a signal flag per junction in the map template. |
| 4 | Do traffic cars brake for the car and for walkers? | Stop the car in a lane ahead of a traffic car. Walk a pedestrian across one. | Lower the density, or keep walkers off traffic-heavy forecasts. |
| 5 | Does a runner cross on red, and does it brake for a car crossing its path? | Spawn one upstream of a red light at speed with lights ignored. | Promote an existing traffic car instead of spawning one. |

### Measured Answers

Measured on December 5, 2026 with CARLA 0.9.16 on Town10, at a tick of 0.05 s. `use-pyotter/measure_traffic.py` repeats the measurements with the settings the build chose. The comparisons with other settings, which answers 1 and 2 name, came from trials during the build and are not in the script.

| # | Answer | What the build does |
|---|---|---|
| 1 | Yes, after a map reload. With no reload, the traffic cars' tracks matched to the centimeter, but the car's own path differed by up to 0.3 m between runs. With a reload before each run, three runs with 28 traffic cars matched exactly in every signal, every track, and every event, as did two runs with 33 and with 115 traffic cars. A reload took about 6 s. | Reloads the map before every run with traffic (`driver.runner.traffic.reload_world`). With traffic and pedestrians together a run is not always exact: see Scenario Drives. |
| 2 | Only with help. With a path point every 8 m, 9 of 12 cars kept their itineraries. With one point 0.5 m before the end of each junction lane, 28 of 40 did. With that point 3 m before the end, and the next four points sent again every 0.5 s, 40 of 40 did, and in the script's 93 s run 28 of 28 did, none further than 1.3 m from its itinerary. `set_route` turn words cannot tell apart two successors that reach the same road in different lanes. A car whose path ends drives on and chooses its own way. | Sends each car's next four points again every 0.5 s. An itinerary is long enough for the whole roll at the speed limit, so no path ends during a run. |
| 3 | 15 lights in 5 groups, at junctions 23, 189, 468, 532, and 719, control 56 junction lanes, and each maps to one segment of the graph. Junctions 134, 664, 841, and 895 have no lights. A light is green for 10 s, yellow for 3 s, and then every light of its junction is red for 2 s. One approach is green at a time, so a junction with two approaches (468) cycles in 30 s, one with three (23, 532, 719) in 45 s, and one with four (189) in 60 s. After a reset, the 140 changes of 130 s were the same twice. | Keeps the 56 lanes in `templates/town10.signals.json`, and resets every light group at set-up. |
| 4 | Yes to both. A traffic car stopped behind a standing car with their centers 5.8 m apart, whatever the standing car's role name. It stopped for a walker crossing its lane, 3.4 to 4.0 m away, with no collision. | Nothing. Walkers and traffic share a forecast. |
| 5 | It crosses on red: born 40 m upstream at 7 m/s, it entered the junction at 4.6 m/s, and with lights obeyed it stopped. It also brakes for a vehicle in its path: it stopped 4.6 m short of a car standing in the junction, and it stopped for a car crossing at a constant speed, which then hit it. | Spawns the runner upstream, as designed. A runner therefore yields to a vehicle already in its path, and the danger is to a car that arrives as the runner enters. |

## Forecast

The hazard library gains two hazards and one kind.

| Hazard | Kind | Forecast on | Meaning |
|---|---|---|---|
| `traffic` | density (new) | every segment | Expected traffic cars per km of lane |
| `red_light_runner` | event | junction lanes | Chance per second that a runner enters this lane |

A density is neither a condition nor an event: it holds for the whole run, like a condition, and differs by segment, like an event. `RoadSegment` gains `traffic_per_km`, and the forecast hash includes it only when it is above 0, so the six existing forecasts keep their hashes.

The forecast recipe gains these fields:

```yaml
commute:
  time_of_day_h: 8.0
  signals: true                        # the car stops at red; required with traffic or runners
  traffic_per_km: 12.0                 # on every lane
  traffic_hotspots: {189: 3.0, 841: 2.0}   # lanes of, into, and out of these junctions are busier
  traffic_variability: 0.2             # a run's level is drawn evenly from 1 +/- this
  red_light_runs_per_junction_s: 0.005 # shared evenly by the junction's lanes
  runner_hotspots: {189: 4.0}
```

`signals` is part of the forecast. Forecasts without it behave as today, so stored scenarios still reproduce their runs.

The prototype's 120 vehicles are about 20 per km of lane on Town10's 5.9 km. Visible congestion needs hotspots at or above that level.

For scale, TTI reports 5 to 10 red-light runners per 100 signal cycles on a typical approach. At a junction with three approaches and a 60 s cycle, that is 0.003 to 0.005 per second, so the example rate sits at the top of the real range.

## Roll

`WorldHazardSpawns` gains `traffic_level` and `traffic`, a tuple of traffic cars. Each has a start position, a blueprint, a speed factor, and an itinerary of segment ids.

**Placement.** On each segment that is outside a junction, the roll walks from one end margin to the other. Each step is a fixed headway plus an exponential draw, with the mean set so that the expected density matches the forecast times the run's level. This gives the count and the spacing in one pass, and no two cars start closer than the headway.

**Itinerary.** At the end of each segment the car picks a successor with a chance proportional to the forecast density of the road beyond it. Busy roads therefore stay busy, where a uniform choice would spread the cars evenly within a minute. The itinerary is as long as the car could drive at the limit for the whole roll.

**Streams.** Each segment has its own stream for placement, and each car has its own stream for its speed, blueprint, and turns. This follows the existing rule: changing one segment's forecast leaves the starts on every other segment unchanged.

**Runners.** A runner is an `EventSpawn` on a junction lane, rolled per second like a pedestrian. It also carries a traffic car: a birth point about 40 m upstream along the lanes that lead into that lane, and an itinerary that continues past the junction. A forecast's `runners_ahead` is the chance that a runner waits for the car, as `ahead_in_junction` is for a pedestrian. Such a runner's event also carries a trigger time, drawn from `world.red_light_runners.ahead_s`, and a give-up time. The draw uses the event's waiting stream, so it changes no time, place, or car.

## Run

Set-up order: reset all lights, spawn the car, spawn the parked vehicles, then spawn each traffic car at its start. A traffic car whose place is occupied is logged as `hazard_blocked` and skipped. Autopilot is switched on when the clock starts, so the world at time 0 is the roll.

Traffic Manager runs in synchronous mode with the roll's seed, with hybrid physics off. Each traffic car gets its path, its speed, lane changes off, and lights obeyed.

A runner is born at the first tick, at or after its start time, when the light of its approach is red. That delay depends only on the clock. The birth is dropped and logged as `hazard_blocked` if another vehicle is within a clearance distance of the birth point, or if the birth point is in the car's sight. The runner starts at its cruise speed with lights ignored. Once it leaves the junction it obeys lights again and stays in the world as a traffic car.

At set-up the runner module maps each light to the segments it controls, from the light's affected lanes.

## Driver

- **Sight:** the car sees a traffic car under the same rule as a walker: within its detection range, along a clear ray.
- **Following:** a vehicle ahead in the car's lane counts as an obstacle at the point where it would stop if it braked now. The existing stopping rule then gives a following speed with no new control law.
- **Corridor:** vehicles are tested against a corridor narrower than a lane, so that a car in the next lane is not in the path. Walkers keep the wide corridor, because they step in from the side.
- **Crossing:** the car predicts a vehicle's path only when its heading crosses the route. This is what lets a careful driver stop for a runner, and it keeps oncoming cars on a curve from causing false stops.
- **Red light:** each junction lane on the route starts with a stop line. While its light is red, the stop line is an obstacle. On yellow it is an obstacle only if the car can stop at its planned braking.

The car reads a light's state directly, whatever the visibility.

## Planner

Traffic changes the time term only. With `k` the forecast density on a segment and `v` the chosen speed:

```
road segment:   time = L / v * (1 + follow(k) * max(0, v / traffic_speed - 1))
junction lane:  time = L / v + signal_delay + queue_delay * cars expected on the approach
```

`follow(k) = 1 - exp(-k / k_ref)` is the chance that the car is held behind a traffic car. The junction terms apply only when the forecast has signals. With no traffic and no signals both lines reduce to `L / v`, so existing routes do not change.

The three constants (`k_ref`, `signal_delay`, `queue_delay`) live in `config.yaml` and are fit from about 20 recorded drives: one route, a few density levels, a few seeds each.

Runners need no planner change. `Planner.hazard_scores` already prices any event on a segment, and `planner.hazard_weights` sets the runner's weight.

The planner still reads only the forecast. It never sees the traffic cars or the runner events.

## Evaluation and Telemetry

- **Collisions:** unchanged. The sensor already reports any actor.
- **Gap ahead:** `gap_ahead_m` now includes vehicles in the corridor, so `min_gap_ahead` checks the following distance.
- **Gap around:** `gap_m` stays a walker measure. Two cars in adjacent lanes pass closer than `min_gap_m`, so applying it to vehicles would breach on every pass.
- **Red light:** a new signal is 1 on the tick the car's front crosses a stop line on red, and a new requirement `no_red_entry` says it is always 0. Runs recorded before this read as 0.
- **Tracks:** each traffic car gets a `RoadUserTrack`, sampled less often than the tick to keep run files small.

## What Changes Where

| Area | Change |
|---|---|
| `core/models` | `traffic` and `red_light_runner` hazards, the density kind, `traffic_per_km` on a segment, `signals` on the graph |
| `world` | Recipe fields, the traffic roll, runner events, forecast check and summary |
| `planner` | The traffic time model and its three constants |
| `driver` | Traffic Manager set-up, traffic and runner spawning, light mapping, following, red lights, the new signal and requirement |
| `visualize` | Density on the forecast map, traffic starts on the spawns map, traffic cars in the replay |
| `config.yaml` | `world.traffic`, `world.red_light_runners`, `planner.traffic`, the Traffic Manager port, new forecasts |
| `use-pyotter` | The measurement script, the calibration drives, new scenarios |

## Build Order

1. Measure Traffic Manager (the five questions above).
2. The car follows a vehicle and stops at red, tested against hand-placed traffic cars.
3. The traffic forecast and roll, with offline tests.
4. Traffic in the run, then the calibration drives and the planner's time model.
5. Red-light runners.
6. Figures, new named forecasts, and the scenario set.

Every step is in scope for the report due on December 10, and none is held in reserve. The order follows what each step depends on: runners come fifth because they need the lights, the traffic roll, and the Traffic Manager set-up that steps 1 to 4 build.

## Open Decisions

Each has the assumption this draft makes.

1. **Do the naive and cautious routes use traffic-aware times?** Assumed yes. Otherwise the risk-aware driver gains time for a reason unrelated to risk. Built as assumed.
2. **Are some runners timed to the car's arrival, like waiting pedestrians?** Assumed no. Every runner is rolled on the clock alone. ScenarioRunner's `OppositeVehicleRunningRedLight` does stage its runner against the car, so staging has precedent if unstaged runners prove too rare to matter. Built as assumed at first, and staged later: see Staged runners in the Build Notes.
3. **Does traffic also carry a risk price?** Assumed no. It costs time only. Built as assumed.
4. **Does a runner brake for a vehicle crossing its path?** Left to question 5 of the measurement. A runner that never brakes is the sharper hazard, but it may also jam a junction for the rest of a run. Measured: it brakes.
5. **Is a world reload before every run acceptable?** Needed only if question 1 says so. It adds the map's load time to each run. Question 1 says so, and the build reloads: about 6 s per run.

## Build Notes

Where the build departs from the draft, and what it added.

- **Signals:** the graph holds `signal_lanes`, the junction lanes whose lights are in force, and `signals` is true when there are any. The lanes a map's lights control are kept in `templates/town10.signals.json` and looked up by the map's hash. A forecast without signals stores neither field, so its bytes are unchanged.
- **Stored files:** every new field is left out of a file while it is unset, and the forecast hash gains its traffic part only when a forecast has traffic or signals. The six earlier forecasts, their rolls, and their routes keep their bytes. The planner's three constants are read from `config.yaml` and are not stored in a route file.
- **Placement:** the first gap on a segment is drawn from the distribution that a car standing at a random point sees, so the expected count matches the density. Segments shorter than the two end margins hold no car, which leaves the rolled count a little under the forecast.
- **Paths:** see answer 2. Each car's next four points are sent again every 0.5 s while it is outside a junction.
- **Gentler braking for traffic:** the car plans its stop behind a vehicle, or before a red light, with 60% of its planned braking (`driver.runner.traffic.braking_share`). At the full planned braking it followed too closely to stop within the comfort threshold when the car ahead slowed, and three of three runs with 48 to 115 traffic cars breached `braking_comfort`. With the share, the same three runs breached nothing.
- **Runner births:** a runner is born at its rolled time, or as soon after it as the light of its junction lane is red, so every runner runs a red light. A birth is dropped if another vehicle is within 8 m of the birth point, or if the point is within the car's detection range and in a clear line of sight. The runner is handed to Traffic Manager one tick after it is spawned. Handed over on the tick of its spawn, 2 of about 35 runners were never taken up: each coasted in a straight line through its junction, and runs of one scenario stopped matching. With the tick between, none of 100 later runs had such a runner. The likely cause is in Traffic Manager's source: at each step it drops a registered vehicle that is missing from the actor list of the frame it last received. In a run with 115 traffic cars, 4 of 9 rolled runners were dropped as occupied.
- **Removed cars:** a traffic car or runner that the simulator destroys during a run is dropped from the run, and the run logs `hazard_ended` with the reason `removed`. One run had stopped with an error on such a car before the change above.
- **The car and a runner:** in a staged run with no traffic, a runner crossed the car's lane in junction 719 as the car arrived at 30 km/h. The car saw it 21 m away, made a full stop within a second, 14 m short of it, and drove on when the runner had passed. Nothing collided, and the stop breached `braking_comfort`.
- **Runners at an extreme rate:** on Town01 with no traffic, a forecast of 0.3 runners per second at one junction of the car's road bore 21 to 33 runners in a run and dropped 15 to 29 births as occupied. The car saw 2 runners in each of three runs and breached no requirement. At 0.1 per second it saw a runner in one of three runs. A runner is born on the clock, it brakes for a vehicle in its path, and the car stops for a crossing vehicle, so an unstaged runner rarely endangers the car at 30 km/h. Open question 2 names the alternative, a runner staged against the car's arrival.
- **Repeats at night:** each of 18 scenarios with no traffic, on three maps, was driven twice. In 15 pairs every signal, event, and track matched. In the other 3 the car's position differed by at most 0.21 m, or one pedestrian's track by at most 1.2 m; the run lengths were equal and no verdict differed. In each of those pairs the first differing sample follows one where the car's state and controls are equal in both runs.
- **Staged runners:** a runner with a trigger time waits for the car. It is born when its own light is red and the car is within that many seconds of the stop line of the runner's junction at its speed, with a light that is not red and the car moving. The driver computes that arrival time from its route's stop lines (`seconds_to_line` and `runner_due` in `driver/traffic.py`). After its give-up time, 60 s, the runner runs the next red like any other. The rules that drop a birth stay: a vehicle within 8 m of the birth point, or a birth point the driver sees. Of several runners waiting on one lane, the first is born and the others are dropped as occupied. The planner needs no change: it already weighs an event's chance by 1 plus its chance of waiting. In three short drives of `night-runners` with half its runners waiting, two runners were born by the car's approach. In one the car, starting from the red, crept across the junction at 7 to 9 km/h while the runner crossed ahead of it, and no gap was breached. With a give-up time of 20 s only one runner was born that way, because the car stood at the junction's red while the waiting runners gave up.
- **A limit of 50 km/h:** every segment's limit rose from 30 to 50 km/h, in `driver.map_export.speed_limit_kmh` and in the four templates, whose other bytes are unchanged. Four things changed with it. The driver takes a bend at 3 m/s2 of lateral acceleration or less (`bends.lateral_mps2`), reads each bend's radius from the route's line, and brakes ahead of a bend, a slower stretch, or its destination with the gentle braking it uses for traffic (`RouteFollower.slow_ahead`). At 30 km/h it had taken junction turns at 4.3 to 6.4 m/s2. It speeds up at 2 m/s2 at most (`driver.controller.speeding_up_mps2`): asked for the limit of 3 m/s2, the car gave 3.2 m/s2 near 35 km/h. On yellow it also stops if it cannot reach the line within the yellow's 3 s, which matters on a wet road, where the planned braking of 1.8 m/s2 needs 54 m from 50 km/h and the yellow covers 42 m. A waiting pedestrian's trigger distance is now the distance a car at the segment's limit covers in 1 to 3 s (`world.pedestrians.ahead_s`), which is 14 to 42 m at 50 km/h and was 8 to 25 m.
- **Short drives at 50 km/h:** full braking from 50 km/h stopped the car in 13.7 m, 7.0 m/s2 over the distance, and in 17.1 m at the wet grip of 0.4. On the quick roads of Town01 and Town10 with nothing on them and no lights, the car reached 51 km/h, took its turns at 13 to 20 km/h with at most 3.1 m/s2 of lateral acceleration, stayed within 0.6 m of the lane's centerline, and breached no requirement. The planner's times for those two drives are 69.4 and 58.0 s, and the drives took 69.0 and 56.8 s.
- **The planner's time at 50 km/h:** a segment's planned time now counts its bends, from the same radius and lateral acceleration the driver uses: each bent piece at the speed it allows, plus the time lost slowing from the limit to the tightest bend and speeding up again (`planner.speed_changes`, 1.8 and 1.5 m/s2). The loss is charged whatever speed is chosen for the segment, so a lower target speed in a turn saves no time. The predicted penalty of a bent piece is priced at the speed driven in it, so the naive and the risk-aware plans no longer differ on a turn that both take at the bend's speed. A route's first and last steps count the start from rest and the stop. `stop_loss_s` was fit again at 50 km/h from 8 drives with lights on two maps and is 1.0 s, where 48 drives at 30 km/h gave 3.0 s: most lights of those roads are at turns, where the bend already slows the car. Eight drives do not separate the two values, since the spread of one map's drives is 15 to 35 s. `k_ref`, `signal_delay_s`, and `queue_delay_s` were not fit again.
- **Check drives at 50 km/h:** seed 1 of the three night scenarios and of `rain-tips` was driven for both drivers, and seeds 1 and 2 of `event-crowd` for the naive driver. All arrived, with no collision and no entry on red. Two of those runs were driven twice, one with a staged runner and one with 164 road users, and both pairs matched in every sample. `event-crowd` first stood 230 s behind a traffic car in its crowd and now has 2 traffic cars per km, as `morning-sun` does. The other six study scenarios were not driven at the new limit.
- **Nights in rain and fog:** `night-runners-low-vis` and `night-jaywalkers-low-vis` are `night-runners` and `night-jaywalkers` with a wet road at level mid and low visibility at severity 0.65. The lab's `same_crowd_as` check now covers red-light runners as well as pedestrians, and a seed rolls the same events and light phases in both scenarios of a pair. At night that visibility leaves the driver 9 to 12 m of sight, and it drives at 16 to 21 km/h. The level high leaves 5 m and a crawl of 5 km/h, at which the car cannot finish its trip within the roll. Seed 1 of both pairs was driven for both drivers, and all eight runs arrived with no collision. In `night-runners-low-vis` a runner's car appeared 7 m ahead of the naive car, which stopped 4.7 m from it: a breach of the 5 m gap ahead by 0.3 m, where the clear night kept 5.7 m. The driver's sight speed leaves room for the pedestrian gap of 2 m and not for the vehicle gap of 5 m. The planner plans no time for the sight speed, and these runs took 9 to 131 s longer than planned.
- **Stored bytes:** the limit and the time model change the bytes of every forecast, roll, and route built before them, including the pilot's. A stored scenario still loads and drives as it was built.
- **Repeat target:** a run should repeat within a few meters in every track, with the same verdicts. An exact repeat is not a goal: the simulator's physics gives two results for one state in about one run of six.
- **Runners and walkers:** a runner is an event, and the walker spawner takes only the events that carry no vehicle.
- **Planner constants:** named `k_ref`, `signal_delay_s`, and `queue_delay_s` under `planner.traffic`. `use-pyotter/calibrate_traffic.py` drives the calibration and fits them. See Calibration below.
- **Roll length:** `otter.yaml` rolls a forecast with signals for 300 s, twice the 150 s of the others, because the trip takes longer and a run ends when its roll does.
- **Light phase:** a run resets the lights, so every junction of every run started at the start of its cycle, and a route's driven time depended on the pattern of phases it happened to meet. On Town01 one route took 194 s in every undisturbed run, and a route 120 m longer took 152 s. A forecast's `signal_lead_s` now lets the roll draw, for each junction with lights, how long its lights have run when the car starts, from 0 to that lead. The run ticks the empty world for the longest of those times before it places anything, and restarts each junction's cycle when its own time remains. One lead shared by all junctions moved only the wait at the first light: with leads of 55 s and 92 s the same route took 184 s and 193 s. Traffic Manager is set up before those ticks: seeding it (`set_random_device_seed`) restarts every light's cycle at the next tick, which undid the lead when the seed was set after it. A forecast without a lead keeps its bytes, and a pilot scenario driven after the change matched its earlier run sample for sample.
- **Wait at a light in an unknown phase:** `signal_delay_s`, 9.1 s, was fit on drives that all met the lights in one fixed phase, so it is the wait of that phase. With a phase per junction the mean wait is set by the light's cycle, and it is larger. Every light on the four maps is green for 10 s of a cycle of 30, 45 or 60 s (two, three or four lights that take turns), which `export-map` now writes to the signals file. A forecast with a lead holds each signal lane's green and cycle time, and the planner plans the wait as (cycle - green) / cycle times half the red time plus `stop_loss_s`: 16 s for a 45 s cycle and 23 s for a 60 s cycle. `use-pyotter/calibrate_lights.py` fit `stop_loss_s` to 3.0 s from 48 drives with no traffic and no pedestrians, 12 seeds on one road of each map. The plan then matches the mean time the lights added on each map within 13 s (see the table below), where the constant 9.1 s was 22 to 117 s short. A forecast without a lead keeps the constant and its bytes.

  | Map | Lights on the road | Mean added time (s) | Planned added time (s) |
  |---|---|---|---|
  | Town10 | 3 | 49.9 | 55.1 |
  | Town05 | 8 | 189.3 | 179.0 |
  | Town03 | 4 | 61.3 | 63.7 |
  | Town01 | 5 | 67.4 | 79.6 |
- **Traffic in a crowd:** a traffic car stands in a dense crowd, and the cars behind it wait. In a run with 8 traffic cars per km and a pedestrian hotspot of 5.5 times on two Town10 junctions, the car stood behind a traffic car in one junction for about 92 s at a time, four times, and the run ended before it arrived; the simulator removed 7 traffic cars in that run. With 2 traffic cars per km and a hotspot of 5 times, all six runs of that scenario arrived. The planner prices a crowd as risk and adds no time for it, so a forecast with both a strong crowd and traffic plans a time the car cannot keep.
- **Planner weights:** `otter.yaml` gives the planner a hazard's weight only on a forecast that has the hazard, so the runner's weight leaves the earlier route files unchanged.

### Calibration

The calibration drove one route (spawn point 18 to 127, 498 m, four lights) 22 times: once with no lights, once with lights and no traffic, and four seeds each at 5, 10, 15, 20, and 30 cars per km. All 22 drives arrived. The drive with no lights took 62.4 s, and each observation is the time a drive added to it.

| Cars per km | Drives | Mean added time (s) | Planned added time (s) |
|---|---|---|---|
| 0 | 1 | 36.7 | 36.6 |
| 5 | 4 | 48.7 | 48.9 |
| 10 | 4 | 62.8 | 59.7 |
| 15 | 4 | 64.3 | 69.5 |
| 20 | 4 | 81.0 | 78.8 |
| 30 | 4 | 96.4 | 96.3 |

The fitted constants are `k_ref` 10.5 cars per km, `signal_delay_s` 9.1 s, and `queue_delay_s` 5.0 s per expected car on the road into a light. The plan matches the mean at each density within 5 s. A single drive differs from the plan by 21 s (root mean square), because a drive either makes a green light or waits most of a cycle for the next: the added times cluster near 38 s, 82 s, and 124 s, one 45 s cycle apart. The planner plans for the mean and cannot say which cycle a drive will catch.

The whole trip's time cannot separate `k_ref` from the two delays: in a first fit of all three constants to the trip times of 20 of the drives, every `k_ref` from 1 to 60 fit within 0.1 s of the best. The fit therefore takes `k_ref` first from the time each drive spent moving on the 22 s of road that does not lead into a light, where traffic added 0 to 12 s, and then fits the two delays to the whole trip. `k_ref` is the weakest of the three: any value from 6.5 to 16 fits those roads within 0.1 s of the best.

The drives cover one route and a tick of 0.05 s. A route with other light timings, or a density above 30 cars per km, is outside what they support.

### Scenario Drives

`otter.yaml` gives the planner a weight of 1000 for a red-light runner. At that weight the risk-aware route crosses the lights of the two runner-heavy forecasts at 19 to 24 km/h, against the limit of 30, and plans 3 to 7 s more than the naive route. No mode changes its roads for runners, because every route between the two spawn points crosses three lights.

All 45 scenarios of the three forecasts (five seeds, three modes) were driven twice on December 5, 2026. Every run arrived, with no collision and no entry on red.

| Forecast | Mode | Mean driven time (s) | Planned time (s) | Runs that breached a requirement |
|---|---|---|---|---|
| `morning-commute` | naive | 107.7 | 107.7 | 2 of 5 |
| `morning-commute` | risk-aware | 107.7 | 107.7 | 2 of 5 |
| `morning-commute` | cautious | 148.4 | 131.8 | 1 of 5 |
| `rush-hour-traffic` | naive | 131.2 | 133.1 | 2 of 5 |
| `rush-hour-traffic` | risk-aware | 139.2 | 136.6 | 3 of 5 |
| `rush-hour-traffic` | cautious | 158.5 | 154.2 | 3 of 5 |
| `wet-night-runners` | naive | 87.2 | 98.2 | 2 of 5 |
| `wet-night-runners` | risk-aware | 89.5 | 105.0 | 3 of 5 |
| `wet-night-runners` | cautious | 144.7 | 124.8 | 0 of 5 |

The breaches were of `braking_comfort` and, on the two forecasts with more traffic, of `min_gap_ahead`. The planned time comes from constants fit on a different route, and it is within 5 s of the mean driven time on `rush-hour-traffic` and for two modes of `morning-commute`. On `wet-night-runners`, with 4 cars per km, the fast modes arrive 11 to 16 s before the plan and the cautious mode 20 s after it. Five seeds are too few to rank the modes on runners: in the 45 scenarios the car saw a runner in its path, or about to cross it, 4 times.

Of the 45 scenarios, 38 matched their repeats in every signal, event, and track. In the other 7, all on `morning-commute` or `rush-hour-traffic`, some vehicle's track differed by at most 1.6 m, the car's position by at most 0.6 m, and the run's length by at most 0.05 s. No requirement's verdict differed. The cause was not found. Traffic Manager's step is tied to the world's tick, so the order of the two is not it. A comparison of drivers on these two forecasts should therefore rest on several seeds and on verdicts, as the fallback for question 1 says, and not on a tick-by-tick match of two runs.

## Sources

- [CARLA 0.9.16 Traffic Manager](https://carla.readthedocs.io/en/0.9.16/adv_traffic_manager/)
- [CARLA 0.9.16 Traffic Manager tutorial](https://carla.readthedocs.io/en/0.9.16/tuto_G_traffic_manager/)
- [ScenarioRunner list of supported scenarios](https://scenario-runner.readthedocs.io/en/latest/list_of_scenarios/)
- [CARLA 0.9.16 Traffic Manager source, `ALSM.cpp`](https://github.com/carla-simulator/carla/blob/0.9.16/LibCarla/source/carla/trafficmanager/ALSM.cpp)
- [TTI project summary 0-4196-S, red-light-running rates](https://library.ctr.utexas.edu/hostedPDFs/txdot/psr/0-4196-s.pdf)
