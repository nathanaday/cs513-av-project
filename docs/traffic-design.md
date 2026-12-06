# Traffic and Red-Light Runners: Design

Status: draft of December 5, 2026. Nothing here is built.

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

**Runners.** A runner is an `EventSpawn` on a junction lane, rolled per second like a pedestrian. It also carries a traffic car: a birth point about 40 m upstream along the lanes that lead into that lane, and an itinerary that continues past the junction.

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

1. **Do the naive and cautious routes use traffic-aware times?** Assumed yes. Otherwise the risk-aware driver gains time for a reason unrelated to risk.
2. **Are some runners timed to the car's arrival, like waiting pedestrians?** Assumed no. Every runner is rolled on the clock alone. ScenarioRunner's `OppositeVehicleRunningRedLight` does stage its runner against the car, so staging has precedent if unstaged runners prove too rare to matter.
3. **Does traffic also carry a risk price?** Assumed no. It costs time only.
4. **Does a runner brake for a vehicle crossing its path?** Left to question 5 of the measurement. A runner that never brakes is the sharper hazard, but it may also jam a junction for the rest of a run.
5. **Is a world reload before every run acceptable?** Needed only if question 1 says so. It adds the map's load time to each run.

## Sources

- [CARLA 0.9.16 Traffic Manager](https://carla.readthedocs.io/en/0.9.16/adv_traffic_manager/)
- [CARLA 0.9.16 Traffic Manager tutorial](https://carla.readthedocs.io/en/0.9.16/tuto_G_traffic_manager/)
- [ScenarioRunner list of supported scenarios](https://scenario-runner.readthedocs.io/en/latest/list_of_scenarios/)
- [TTI project summary 0-4196-S, red-light-running rates](https://library.ctr.utexas.edu/hostedPDFs/txdot/psr/0-4196-s.pdf)
