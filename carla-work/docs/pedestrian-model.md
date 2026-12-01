# Pedestrian hazard model

**Scope:** Initial Town10 pedestrian hazard model. This is an engineering
baseline, not a calibrated field model. It follows the project
[Risk API format](../risk_api/FORMAT.md): `p_pedestrian` is the per-second
probability that a crossing incident starts while the ego is on a segment.
The Planner receives odds, while the scenario generator owns actor rolls
([Planner conventions](planner.md#risk-api-forecast)).

## Summary

Pedestrian arrival rates are location-, time-, and population-specific.
Crossing studies explain behaviour, but do not provide a transferable
arrival probability for a Town10 segment. Consequently:

- use a homogeneous Poisson process as an explicitly labelled default;
- keep default parameters and feature multipliers separate from field estimates;
- use seeded, segment-independent schedules for repeatable paired tests;
- publish only crossing-start odds to the Planner;
- do not add unverified junction, crosswalk, time-of-day, or jaywalking
  multipliers.

## Research findings

### Arrivals

A homogeneous Poisson process assumes independent arrivals at a constant
rate. It is a convenient exposure model, but it does not establish that real
pedestrian arrivals follow it. Arrival counts depend on the facility,
surrounding activity, observation period, and who is counted: people passing,
people crossing, or people entering the ego's path.

No Town10 or sufficiently portable arrival-rate table was found. Day/night
and peak/off-peak effects should therefore remain unset until local counts
are available.

### Crossing behaviour

Gap-acceptance research indicates that crossing decisions depend on available
gaps and time-to-arrival (TTA), not only distance. G. Yannis,
E. Papadimitriou, and A. Theofilatos studied mid-block gap acceptance; P.
Lawrence and colleagues modelled vehicle-frequency, speed, and rolling-gap
behaviour.

Use a documented scripted crossing rule for this implementation. This is a
scenario assumption, not a population-level yielding model. A later calibrated
model should record TTA/gaps, vehicle speed, pedestrian action, and crossing
context.

### Jaywalking and walking speed

"Jaywalking" has context-dependent definitions, and JAAD is an annotated
driving-video dataset rather than an unbiased pedestrian-arrival census. It
does not justify a global jaywalking fraction.

Pedestrian walking speed varies by population and task. No Town10-representative
distribution or numeric field default was verified. Use a fixed value for
repeatable tests or a documented distribution from an appropriate study.

### Test protocols and datasets

Euro NCAP VRU protocols, NHTSA/CARLA scenario taxonomies, ScenarioRunner,
JAAD, and PIE are useful for controlled tests or behavioural research. They
do not supply per-road-segment pedestrian arrival probabilities.

## Design

### 1. Generate a time process

Pre-roll an ordered pedestrian arrival schedule for each segment:

```text
arrival interval ~ Exponential(1 / appearance_rate)
time_after_entry += interval
```

Times are relative to segment entry. The schedule is constructed with a stable
seed and `segment_id`, independent of route, speed, driver, and evaluation
order. Never use Python's `hash()`.

Using time exposure rather than fixed pedestrian positions keeps the model
consistent with the Risk API: longer dwell creates more opportunities for an
incident. The schedule is scenario data, not a claim that pedestrians respond
to ego segment entry.

### 2. Publish crossing-start odds only

Let:

- `p_appear` = per-second probability of an internal pedestrian appearance;
- `q = p_cross` = probability that an appearance is assigned to cross;
- `p_pedestrian` = published per-second crossing-start probability.

```text
r_appear = -ln(1 - p_appear)
r_pedestrian = r_appear * q
p_pedestrian = 1 - exp(-r_pedestrian)
             = 1 - (1 - p_appear)^q
```

For the default `p_appear = 0.01` and `q = 0.5`:

```text
p_pedestrian = 1 - sqrt(0.99) = 0.0050125629 / s
```

These values are demonstration assumptions, not measured rates. Publish
`p_pedestrian` for every catalog segment and keep its value consistent with
the seeded generator.

### 3. Use a fixed trigger

The first implementation uses `trigger_dist_m = 18 m`, measured from the ego
to the crossing conflict point. It starts a pre-assigned crossing once the ego
is ahead of the conflict point and within that fixed distance.

The trigger is a scenario parameter, not a literature-derived threshold.
Speed-dependent crossing decisions would require calibration and would break
the strongest form of paired-run reproducibility. Do not add them in this
version.

### 4. Use map features conservatively

| Feature | First-version treatment |
|---|---|
| Junction | Use the baseline rate until calibrated segment counts support separate junction and mid-block rates. |
| Segment length | Do not multiply the per-second rate by length. Longer traversal time already creates more exposure. |
| Crosswalk | Use polygons for crossing geometry only; do not change arrival odds without counts. |
| Traffic | No generic multiplier. Dynamic traffic or ego-observed traffic would compromise paired rolls. |
| Time of day | No multiplier until explicit calibrated windows and forecast semantics exist. |

If calibrated multipliers are later introduced, apply them to the rate before
converting to probability. Reject or flag published values outside
`0.001–0.05 / s` rather than silently clipping them.

### 5. Separate demand from visibility

`p_pedestrian` represents crossing demand. Visibility filtering determines
whether a driver observes the actor and must be applied equally to paired
runners.

- Do not multiply demand odds by fog or low-light visibility.
- Do not remove or delay the seeded crossing after it is assigned.
- Do not count one crossing as both pedestrian demand and a separate
  hidden-object incident.
- Evaluation of hazard outcomes should use CARLA state, not the Planner
  penalty.

## Implementation

The initial implementation is in
[`risk_api/pedestrian_model.py`](../risk_api/pedestrian_model.py).

| Parameter | Default | Meaning |
|---|---:|---|
| `p_appear_per_s` | 0.01 | Internal appearance probability per segment-second |
| `p_cross` | 0.5 | Bernoulli crossing mark for each appearance |
| `horizon_s` | 180 | Schedule horizon after segment entry |
| `trigger_dist_m` | 18 | Fixed ego-to-conflict-point trigger |
| `walk_speed_mps` | 1.4 | Scripted test speed, not a population estimate |
| `PEDESTRIAN_HAZARD_CODE` | 1 | Stable hazard stream discriminator |

```python
# Run with carla-work/risk_api on PYTHONPATH.
from pedestrian_model import PedestrianParams, pedestrian_odds_column, pedestrian_rolls

params = PedestrianParams()
odds = pedestrian_odds_column(catalog["segments"], params)
rolls = pedestrian_rolls(seed=7, segment_ids=catalog["segments"], params=params)
```

`pedestrian_odds_column()` returns `p_pedestrian` for every catalog segment.
`pedestrian_rolls()` emits records containing `event_id`, `segment_id`,
`t_after_entry_s`, `trigger_dist_m`, `side`, `walk_speed_mps`, and
`will_cross`. Left/right side is equiprobable. The schedule is fixed for the
full scenario horizon.

The streams use:

```text
np.random.default_rng([seed, zlib.crc32(segment_id.encode("utf-8")), 1])
```

### CARLA adapter

[`risk_api/carla_pedestrians.py`](../risk_api/carla_pedestrians.py) realizes
seeded rolls. The caller provides a map-specific `CrossingPath` resolver and
reports `pedestrian_spawned`, `pedestrian_crossing_started`, and
`pedestrian_crossing_completed` events through `event_sink`.

The adapter spawns due appearances, leaves non-crossing actors at the curb,
starts assigned crossings at the fixed trigger, and cleans up controllers and
actors. It raises for missing blueprints, invalid paths, or spawn failures.

### Standalone scenario

[`risk_api/pedestrian_scenario.py`](../risk_api/pedestrian_scenario.py) is an
executable Town10 test path. From `carla-work`, run:

```sh
scripts/carla-python risk_api/pedestrian_scenario.py \
  --catalog planner-data/town10-mac.json.gz --seed 7 --speed 30
```

It currently uses `BasicAgent`, has no background traffic or collision sensor,
and uses a deterministic segment-end crossing fallback. It is an integration
test tool, not a production Runner integration. Live CARLA verification is
still required.

## Validation

### Statistical checks

For each run, verify that crossing-start counts in occupied one-second
windows match the published probability. Report sample size and confidence
intervals rather than requiring a short test to equal `p` exactly. The survival
probability over `T` seconds is `1 - (1-p)^T`.

Do not tune published odds independently of the generator. A 30,000-seed
unit check observed 161 crossings (`0.005367`) against
`0.005013 / s`, within the test tolerance.

### Scenario checks

Hold seed, segment, spawn point, trajectory, walker speed, trigger, and
visibility fixed. Compare:

1. 30 km/h with pedestrian braking disabled; expect a conflict/collision;
2. 20 km/h with the braking driver enabled; expect avoidance;
3. 30 km/h with the braking driver enabled as a speed/control check.

Record collision state, minimum separation, and time-to-collision. Sweep
crossing phase and walker speed to establish a reproducible conflict window;
do not select a seed after seeing the desired result.

Estimated stopping distance, using a 0.5 s reaction and dry/wet deceleration
of 5.5/3.5 m/s², is only a kinematic check:

| Speed | Dry | Wet |
|---|---:|---:|
| 30 km/h | 10.48 m | 14.09 m |
| 20 km/h | 5.58 m | 7.19 m |

CARLA braking, tick timing, visibility, actor footprint, and crossing phase
can change outcomes. The 30 km/h and 20 km/h scenarios have not yet been
validated with the live Town10 server or real ego braking.

## Automated tests

[`risk_api/tests/test_pedestrian_model.py`](../risk_api/tests/test_pedestrian_model.py)
covers deterministic seed streams, odds-range and odds/roll consistency,
30,000-seed occurrence checks, dwell-time exposure, CARLA adapter behavior
using test doubles, standalone segment/path resolution, and stopping-distance
arithmetic.

CARLA bindings and a server are unavailable in the local Python environment,
so collision/avoidance lifecycle and live map triggering remain unverified.

## Sources

1. [Risk API format](../risk_api/FORMAT.md), [hazard registry](../risk_api/hazards.csv),
   and [Planner Risk API notes](planner.md#risk-api-forecast).
2. [Euro NCAP protocol index](https://www.euroncap.com/en/for-engineers/protocols/vulnerable-road-user-vru-protection/)
   for controlled VRU test design.
3. G. Yannis, E. Papadimitriou, and A. Theofilatos, "Pedestrian gap acceptance
   for mid-block street crossing," *Transportation Planning and Technology*
   36(5), 450-462 (2013).
   [DOI](https://doi.org/10.1080/03081060.2013.818274).
4. P. Lawrence, V. Pellacini, D. Blackshields, and L. Filippidis,
   "The Development of Pedestrian Gap Acceptance and Midblock Pedestrian Road
   Crossing Behavior Utilizing SUMO," *SUMO Conference Proceedings* (2022).
   [DOI](https://doi.org/10.52825/scp.v2i.90).
5. S. Chandra and A. K. Bharti, "Speed Distribution Curves for Pedestrians
   During Walking and Crossing," *Procedia - Social and Behavioral Sciences*
   104, 660-667 (2013).
   [DOI](https://doi.org/10.1016/j.sbspro.2013.11.160).
6. [CARLA Autonomous Driving Leaderboard](https://leaderboard.carla.org/) and
   [CARLA ScenarioRunner](https://github.com/carla-simulator/scenario_runner).
7. [JAAD annotations](https://github.com/ykotseruba/JAAD).
8. A. Rasouli, I. Kotseruba, T. Kunic, and T. S. Tsotsos,
   "PIE: A Large-Scale Dataset and Models for Pedestrian Intention Estimation
   and Trajectory Prediction," ICCV (2019).
   [DOI](https://doi.org/10.1109/ICCV.2019.00636).

### Not verified

- Town10 or transferable pedestrian arrival intensity;
- general jaywalking prevalence or yielding probability;
- Town10-representative walking-speed distribution;
- detailed NHTSA report contents or exact Euro NCAP test tolerances.
