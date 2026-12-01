# Pedestrian hazard model: research notes

**Scope:** Task 1 research for the Town10 pedestrian hazard model. This is a
literature and test-design summary, not a calibrated model. The project-specific
probability contract remains the one in [Risk API format](../risk_api/FORMAT.md):
each `p_*` is the per-second probability that an incident starts while the car
is on a segment. The Planner receives odds, not scenario rolls or actor state
([Planner conventions](planner.md#risk-api-forecast)).

## Summary

There is useful evidence about crossing behaviour, pedestrian speed, and how
to construct controlled VRU tests. There is not a generally transferable
pedestrian-arrival probability for a road segment. Arrival counts depend on
the observation site and period; studies of crossing choices describe
conditional behaviour, not a universal chance that a pedestrian appears or
crosses in front of a particular vehicle.

Accordingly, use an explicit stochastic arrival model as an engineering
baseline, and treat its parameters as uncalibrated until measured against
Town10 or another stated target population. Do not present default odds,
feature multipliers, or a jaywalking proportion as field estimates.

## Findings

### Pedestrian arrivals: Poisson is a model choice, not a universal field law

A homogeneous Poisson process is a convenient first model when arrivals can
reasonably be treated as independent and the rate is roughly constant over the
observation period. Its defining assumption is a constant intensity and
independent increments. That gives a simple way to turn dwell time into
exposure. It does **not** establish that pedestrian arrivals at every road,
junction, or time of day actually follow that process.

Pedestrian volume is specific to the facility and its surrounding activity.
Land use, access to destinations and transit, crossing opportunity, and
observation period are plausible explanatory factors, but the reviewed
sources do not justify generic numerical multipliers for these factors in
Town10. Junction versus mid-block comparisons also need a clear denominator:
people passing a location, people attempting to cross, and pedestrians who
enter the ego vehicle's path are different quantities.

**Evidence gap:** no sufficiently transferable arrival-rate table or
Town10-specific counts were verified for this task. Day/night and peak/off-peak
effects should not be encoded as invented factors. If the project later gets
pedestrian counts, estimate segment/time-bin rates from those counts and
document the observation window and exposure denominator.

**Defensible starting point:** an explicitly labelled homogeneous Poisson
baseline, with one parameter per relevant segment class only when the catalog
or map supplies a defensible class. Keep it a simulation assumption until
calibration data exists.

### Crossing decisions: gap and time-to-arrival matter; distance alone is weak

Mid-block gap-acceptance research treats a crossing decision as a choice made
in relation to available gaps and approaching traffic, not merely a fixed
distance from a vehicle. Yannis, Papadimitriou, and Theofilatos study
pedestrian gap acceptance at mid-block crossings. Lawrence et al. describe a
simulation model in which pedestrian decisions account for the frequency and
speed of approaching vehicles and spacing between them; it distinguishes
one-stage crossing from a risk-taking, lane-by-lane rolling-gap behaviour.
These sources support considering vehicle arrival time and gap availability
when modelling crossing decisions. They do not provide a single universally
valid trigger distance or response probability for this project.

Speed and distance are linked through time-to-arrival (TTA), approximately
distance divided by vehicle speed when speed is steady. A fixed distance
therefore gives different response time at different speeds. Conversely, a
TTA-based decision needs a documented rule for how the pedestrian's
probability of crossing changes with that time. The reviewed sources do not
establish that every pedestrian yields, or that yielding follows one simple
function of vehicle speed and distance.

**Defensible starting point:** use a controlled and documented crossing rule
for simulation, and report it as a scenario assumption rather than a
population-level behavioural law. Later calibration should distinguish
available gap/TTA, vehicle speed, and driver yielding.

### Jaywalking: prevalence is not a portable parameter

“Jaywalking” can mean crossing outside a marked crossing, crossing against a
signal, or another locally defined violation. Those definitions and
opportunities vary. The studies and datasets reviewed here can inform
crossing behaviour, but do not establish a general percentage of pedestrians
who jaywalk that can be applied to all Town10 segments.

The JAAD annotations include pedestrian behaviour, crossing point, and
crossing characteristics for annotated pedestrians. This makes JAAD useful
for studying observed behaviour in its recorded clips, but not a direct
unbiased estimate of jaywalking prevalence across roads: it is a curated
driving-video dataset, not a census of pedestrian arrivals.

**Defensible starting point:** do not apply a global jaywalking fraction.
Model the particular crossing type the scenario intends to represent, and
label that scenario explicitly (for example, controlled mid-block crossing
versus crossing at an intersection).

### Walking speed: distributions exist, but no Town10 distribution is selected

Chandra and Bharti's study explicitly examines pedestrian speed-distribution
curves for walking and crossing. It is evidence that speed should be treated
as a distribution when population realism is required, rather than assuming
that one value represents everyone. A distribution from one study or
population is not automatically suitable for a different location, age mix,
or crossing task.

**Evidence gap:** no local or population-matched speed sample was verified
for Town10. No empirical mean, range, or distribution is adopted here.

**Defensible starting point:** use a fixed, declared speed for a controlled
scripted test, or a documented distribution only when its source population
and sampling method are appropriate. Record the chosen value/distribution
as an assumption; do not call it calibrated.

### Standard tests and datasets: useful for reproducibility, not arrival rates

- **Euro NCAP VRU protocols:** the Euro NCAP protocol index includes a
  vulnerable-road-user protection section and multiple protocol generations.
  The primary protocols are relevant sources for controlled VRU test design,
  not for natural pedestrian arrivals per road segment. Consult the specific
  test-year documents before adopting test details.
- **NHTSA pre-crash typology and CARLA Leaderboard:** the CARLA Leaderboard
  says its traffic scenarios are based on the NHTSA typology and lists
  examples including coping with pedestrians and cyclists. This is useful
  scenario taxonomy/context, not evidence for pedestrian arrival
  probabilities or behavioural distributions. The Leaderboard page links
  the NHTSA report; the report PDF itself was not retrievable during this
  research pass, so no detailed claims about its taxonomy are made here.
- **CARLA ScenarioRunner:** its documentation describes Python/OpenSCENARIO
  scenario definition and execution, with example scenarios. The repository
  lists a ScenarioRunner 0.9.16 release compatible with CARLA 0.9.16.
  ScenarioRunner is a way to make scripted tests repeatable; scenario
  templates do not calibrate natural pedestrian behaviour.
- **JAAD:** its annotations cover video attributes, pedestrians, occlusion,
  activities, traffic, and selected pedestrian attributes such as crossing
  point/characteristics. It is relevant to observed pedestrian behaviour
  and visibility, subject to dataset selection and annotation scope.
- **PIE:** Rasouli et al.'s *PIE: A Large-Scale Dataset and Models for
  Pedestrian Intention Estimation and Trajectory Prediction* is a dataset
  and modelling reference for pedestrian intention and trajectories. It can
  inform behavioural analysis, but should not be treated as a calibrated
  segment-level incidence table without a separate sampling analysis.

These resources serve different purposes: protocol test cases for controlled
vehicle response, scenario taxonomies for coverage, and observational datasets
for behaviour. None should be silently substituted for a Town10 exposure
calibration dataset.

## Task 2: design recommendations and trade-offs

The recommendations below resolve the requested design questions for a first
implementation. Numerical values identified as defaults or examples are
engineering choices for controlled experiments, not field-calibrated facts.

### A. Space versus time: use seeded arrival times after segment entry

Use a per-segment time process, not a single pedestrian fixed at a distance
along the road. For each segment, pre-roll an ordered sequence of arrival
times after entry from an independent seeded stream, for example
`np.random.default_rng([seed, zlib.crc32(segment_id.encode()), PED_CODE])`
with a stable integer hazard code. Never use Python's `hash()`. A Poisson
baseline with rate `lambda_appear` has exponential inter-arrival times. The
schedule and pedestrian attributes are constructed at scenario start and held
fixed for all drivers. Every time in the schedule is relative to that
segment's entry; the same segment always has the same schedule, even if a
driver reaches it at a different simulation time.

A driver that spends longer on a segment consumes more of that fixed schedule
before exiting. Thus longer dwell raises exposure without moving the pre-rolled
events or drawing a new event because of the driver's speed. A fixed-position
walker instead gives no additional exposure just for longer dwell, so it
does not match the Risk API's per-second meaning as directly.

**Trade-off:** the schedule is a reproducible scenario process, not a claim
that a human pedestrian arrives in response to ego-segment entry. It also
requires the World/scenario layer to materialize the fixed schedule before
drivers run. Generate to a shared scenario horizon (or extend a deterministic
per-segment stream without depending on traversal/evaluation order). Do not
let the Planner read the schedule.

### B. Composition: publish only crossing-start odds

Let `p_appear` be the internal per-second probability of a pedestrian arrival
on the segment (not a separate published column), and let `q = p_cross(n)` be
the probability that an arriving pedestrian is assigned to cross when the ego
is within the fixed trigger distance. Treat crossing as independent
marking/thinning of the arrival process. Convert appearance probability to
rate, thin the rate, then convert back:

```text
r_appear = -ln(1 - p_appear)                 [arrivals per second]
r_pedestrian = r_appear * q                  [crossing starts per second]
p_pedestrian = 1 - exp(-r_pedestrian)
              = 1 - (1 - p_appear)^q          [per-second probability]
```

`q` is dimensionless, `r_*` is in events per second, and the published
`p_pedestrian` is a per-second probability of a crossing incident starting,
not the probability of a pedestrian merely being present. This rate-thinning
formula assumes each arrival receives an independent, fixed crossing mark;
it is not a model of adaptive yield behaviour. When the incident is assigned
to cross, the CARLA scenario waits for the trigger condition before starting
the scripted walk. Non-crossing arrivals may be represented as people on the
sidewalk, but they do not count as `p_pedestrian` crossing incidents.

**Illustrative uncalibrated values:** `p_appear = 0.01 / s` and `q = 0.5`
give `p_pedestrian = 1 - sqrt(0.99) = 0.00501 / s`, inside the requested
0.001–0.05 / s range. These are demonstration parameters, not measured
rates. In general choose a target `p_pedestrian` in range, select/estimate
`q`, then solve
`p_appear = 1 - (1 - p_pedestrian)^(1/q)` for `q > 0`. Keep the published
odds and generator parameters consistent.

Publish `p_pedestrian` for **every** Planner catalog segment, including
junction connectors and mid-block lane spans. With no segment-level count
data, use the same baseline formula and parameters for both classes; do not
silently assume a junction multiplier or zero out mid-block segments.
The catalog's `junction` boolean can support separate calibrated classes
later. A crosswalk polygon from the CARLA map can guide the scripted crossing
location or support a future stratum, but does not itself justify changing
the arrival odds. Keep `p_cyclist` separate: cyclists are a distinct actor,
motion profile, and crossing hazard, and no evidence here supports merging
their counts into pedestrian odds.

### C. Trigger: fixed distance, not speed-dependent

For the first implementation, use one fixed trigger distance `n` for all
pedestrians, rather than sampling `n` per pedestrian or computing it from
ego speed. A concrete test candidate is `n = 18 m`, measured along the ego
approach to the pedestrian's crossing conflict point. This is a scenario
parameter to validate in CARLA, not a literature-derived behavioural
threshold.

The scenario layer checks the ego's physical distance and starts the
pre-assigned crossing when it reaches `n`; it does not expose the spawn map
to the driver. Because the trigger and crossing mark are the same in each
paired run, each driver faces the same pedestrian and trigger observation.
Speed still changes time-to-arrival, braking distance, and whether a scripted
crossing overlaps the ego's path.

**Trade-off:** a fixed `n` avoids a driver-dependent event definition and
keeps paired runs simple, but it does not model pedestrians adapting their
decision to vehicle speed. A sampled per-pedestrian `n` would retain pairing
if sampled once from the seed map, at the cost of more scenario variance. A
speed-dependent probability can remain deterministic by pre-rolling one
uniform `u_i` per pedestrian from the seed map, then evaluating
`will_cross_i = (u_i < q(v, d))` with a deterministic `q` based on observed
speed and distance. The same latent `u_i` is reused by every run; never draw
again at trigger time. But if drivers have different `v` or `d`, one may
cross while another does not, so pairing is only by common random numbers,
not identical pedestrian behaviour. Do not add that behaviour until
explicitly wanted and calibrated.

### D. Heterogeneity: use exposed map features conservatively

Use segment-specific rates only when the feature is present in the shared
catalog/map and a parameter is deliberately configured. The current Planner
catalog includes `junction` and `length_m`; the CARLA scene format also
records crosswalk polygons. Neither is pedestrian-count data.

| Feature | First-version recommendation | Reason / trade-off |
|---|---|---|
| Junction flag | Same baseline rate as mid-block by default; permit a separate multiplier only after calibration. | The flag is available, but no verified evidence here supports its direction or size. |
| Segment length | Do not multiply per-second rate by length. Use length for geometry and segment traversal time. | Longer spans already create more exposure because the car spends longer there. A length multiplier as well would double-count length in a time-based model. |
| Crosswalk | Use map polygons to place/shape a crossing; leave arrival rate unchanged unless counts justify a separate crosswalk class. | The polygon describes infrastructure/location, not pedestrian volume. It may affect where a walker starts, not by itself how often one appears. |
| Traffic | No generic rate multiplier in v1. A measured, scenario-fixed traffic class could be a future input. | Dynamic traffic intensity is not an authoritative static catalog feature; using the ego's observed traffic or traversal order risks breaking paired rolls. |
| Time of day | No multiplier in v1. If the scenario later supplies a global time bin, use explicit calibrated odds windows and verify Planner forecast semantics first. | No local rates were verified, and the Planner currently selects one forecast for a trip. A changing rate also needs a clearly defined time basis for the seed map. |

These are multiplicative modelling choices, not inferred rates. If calibrated
factors are introduced, apply them to the rate before converting to
probability, and publish the resulting per-second `p_pedestrian` for every
catalog segment. Reject or flag combinations outside 0.001–0.05 / s rather
than silently clipping odds and making the published model disagree with the
scenario generator.

### E. Visibility: filter observations, do not erase or duplicate demand

Keep the pedestrian crossing-start process independent from the driver's
visibility. The Risk API's `p_pedestrian` represents the demand-side crossing
incident. Runner's common visibility filter controls whether the driver
observes the spawned pedestrian; it must apply the same way to every driver.
The driver reacts only to actors that pass that filter and must not query the
spawn map or CARLA ground truth directly.

Visibility hazards (fog, low light, glare) describe reduced capability, such
as detection range. Do not multiply `p_pedestrian` by visibility odds or
remove a pre-rolled crossing when the driver cannot see it. Conversely, do
not add a second visibility incident for the very same pedestrian crossing
if that would count one event as both a pedestrian demand and a separate
hidden-object event. For paired tests, visibility may change the observation
of the same pedestrian, while the seed map's crossing schedule remains
unchanged. Evaluation should measure the physical outcome from CARLA state,
not the Planner's risk penalty.

### F. Calibration and threat/avoidance checks

First choose a measurable target crossing-start probability `p` in the
required 0.001–0.05 / s range from data if available; otherwise label it as
an engineering scenario setting. The corresponding rate is
`r = -ln(1-p)`. If appearance and crossing are parameterized separately,
use `r_pedestrian = r_appear * q` and `p = 1 - exp(-r_appear*q)` above.
Do not tune the published odds independently of the seeded generator.

Across many seeds, check the crossing-start count per occupied simulated
second against the published `p` (or equivalently the rate against `r`),
with a binomial/Poisson confidence interval appropriate to the statistic.
Also check the survival probability over `T` seconds against
`1 - (1-p)^T`. Use repeated one-second exposure windows when checking the
per-second probability; report sample size and uncertainty rather than
expecting a short test to equal `p` exactly.

For scenario sanity, hold seed, segment, spawn point, crosswalk/trajectory,
walker speed, trigger, and visibility conditions fixed. Run at least (1)
30 km/h with pedestrian braking disabled, and (2) 20 km/h with the braking
driver enabled. Confirm collision in (1) and collision avoidance in (2)
from CARLA ground truth; also record minimum separation and time-to-collision.
Then run the same braking driver at 30 km/h as a control, so speed and braking
effects are not conflated. Sweep the crossing phase/trigger and walker speed
to find a reproducible conflict window rather than selecting a seed after
seeing the desired result.

The supplied rough stopping-distance targets are consistent with
`d = v*t_reaction + v^2/(2*a)` using `t_reaction = 0.5 s`, dry braking
deceleration about `5.5 m/s^2`, and wet braking deceleration about
`3.5 m/s^2`:

| Speed | Reaction distance | Dry stopping distance | Wet stopping distance |
|---|---:|---:|---:|
| 30 km/h | 4.17 m | 10.48 m | 14.09 m |
| 20 km/h | 2.78 m | 5.58 m | 7.19 m |

These are kinematic checks, not Town10 measurements. The candidate 18 m
trigger is outside those estimated stopping distances, leaving the slower
braking vehicle a margin if it detects the actor promptly. CARLA braking,
tick timing, visibility, actor footprint, and crossing phase can change the
outcome; validate the exact case in simulation and report any failure rather
than adjusting the Planner's penalty model.

## Task 3: implementation specification

The initial implementation uses these values. They are exposed as
`PedestrianParams` in `risk_api/pedestrian_model.py`; only the final
`p_pedestrian` column is Planner-facing.

| Parameter | Default | Unit / meaning |
|---|---:|---|
| `p_appear_per_s` | 0.01 | Per-second probability of a pedestrian arrival starting on the segment. Internal generator parameter, not a separate risk CSV column. |
| `p_cross` | 0.5 | Dimensionless Bernoulli mark on each arrival. An assigned crosser waits for the fixed trigger. |
| `horizon_s` | 180 | Maximum time after a segment entry represented by the pre-rolled arrival schedule. |
| `trigger_dist_m` | 18 | Fixed ego-to-conflict-point distance that starts the scripted crossing. |
| `walk_speed_mps` | 1.4 | Fixed scripted walker speed; borrowed as a controlled value from the existing jaywalker demo, not claimed as a population estimate. |
| `PEDESTRIAN_HAZARD_CODE` | 1 | Stable integer stream discriminator for this hazard. Never use Python's `hash()`. |

The published odds use the thinning formula above:
`p_pedestrian = 1 - (1 - 0.01)^0.5 = 0.0050125629` per second. The
generator uses exponential appearance inter-arrival times with rate
`-ln(1 - p_appear_per_s)`, then independently marks each arrival with
`p_cross`. It returns records with `event_id`, `segment_id`,
`t_after_entry_s`, `trigger_dist_m`, `side`, `walk_speed_mps`, and
`will_cross`. Side is equiprobable left/right. The schedule horizon is fixed
before a run and must not be extended as a side effect of route evaluation.

```python
# Run with carla-work/risk_api on PYTHONPATH.
from pedestrian_model import PedestrianParams, pedestrian_odds_column, pedestrian_rolls

params = PedestrianParams()
odds = pedestrian_odds_column(catalog["segments"], params)
rolls = pedestrian_rolls(seed=7, segment_ids=catalog["segments"], params=params)
# Write odds[sid] to the existing p_pedestrian cell for each catalog row.
```

`pedestrian_odds_column` returns one value for every input catalog segment,
including segments with no sampled event in this finite schedule. The seeded
streams are generated as
`np.random.default_rng([seed, zlib.crc32(segment_id.encode("utf-8")), 1])`;
they depend on neither route, speed, driver, nor evaluation order. The
NumPy dependency is already present in `requirements-carla.txt`; the
Planner-facing [risk_api.py](../risk_api/risk_api.py) remains standard-library
only.

`risk_api/carla_pedestrians.py` realizes those records. The World/scenario
caller supplies a map-specific resolver from a roll (including its `side`)
to a `CrossingPath`, calls `enter_segment(segment_id, entry_time_s)` when the
ego enters a catalog segment, and calls `step(ego, timestamp_s)` after each
CARLA tick. A `CrossingPath` contains curb start, conflict point, curb end,
normalized crossing direction, and path length. The module spawns a walker
when a scheduled appearance becomes
due, leaves `will_cross = false` actors waiting at the curb, and starts
assigned crossings only when the ego is ahead of the conflict point and
within that record's fixed trigger distance. It accepts a required
`event_sink(kind, timestamp, **detail)` callback; an existing `RunLog.event`
method can record `pedestrian_spawned`, `pedestrian_crossing_started`, and
`pedestrian_crossing_completed` events without changing the run-record
structure. Register `controller.close` with the caller's cleanup mechanism.

The adapter deliberately does not resolve map geometry or wire itself into
Runner callbacks. The standalone scenario below uses its event sink and path
resolver seams without changing Planner or Runner. The CARLA module raises on
missing blueprints, invalid paths, or spawn failure rather than silently
dropping a seeded event.

### Standalone CARLA integration

`risk_api/pedestrian_scenario.py` is an executable integration path that owns
its synchronous drive loop and `RunLog`; it does not modify Planner or Runner
callbacks. From `carla-work`, run it with the CARLA 0.9.16 wrapper and a
Town10 Planner catalog:

```sh
scripts/carla-python risk_api/pedestrian_scenario.py \
  --catalog planner-data/town10-mac.json.gz --seed 7 --speed 30
```

The script selects a deterministic destination from the seed, maps each live
ego waypoint to the catalog's `r<road>.s<section>.l<lane>` ID, enters the
segment schedule on transitions, and advances the crossing adapter after each
tick. It resolves a test crossing at the segment's final OpenDRIVE `s` value
and uses lane width plus lane orientation to define a curb-to-curb `WalkerControl`
path. It writes the adapter's spawn, crossing-start, completion, and removal
events into the existing run log. Empty-roll catalog segments are valid.
Walkers waiting from a prior segment are not newly triggered after the ego
leaves that segment; crossings already underway are allowed to finish.

This is a minimal standalone test scenario, not yet a production integration
with the normal Runner: it uses `BasicAgent`, has no background traffic or
collision sensor, and its segment-end crossing geometry is a deterministic
fallback rather than a crosswalk-aware resolver. The in-memory odds are
computed from the same default parameters as the generator and recorded in
run settings; the script does not read or write a shared risk odds CSV. A live
CARLA 0.9.16 run is still needed to verify map resolution, spawning, triggering,
and cleanup on Town10.

## Task 4: automated test coverage

`risk_api/tests/test_pedestrian_model.py` covers:

- identical seed/segment streams under reordered and subset segment lists,
  plus different-seed variation;
- matching odds formula and rejection outside the target odds range;
- empirical one-second crossing occurrence over 30,000 seeds;
- more scheduled crossing events during a longer dwell using one fixed roll
  schedule;
- `RiskAPI.rate_by_mode` versus the Planner's `1 - exp(-rate)` conversion;
- CARLA adapter spawn, trigger, event logging, path completion, and cleanup
  using test doubles, including empty-roll segments and not triggering a
  waiting pedestrian after leaving its segment;
- standalone scenario Planner segment-ID construction and catalog-to-crossing
  path resolution using test doubles;
- the 30 km/h unbraked conflict timing and the 20 km/h stopping margin, plus
  dry/wet stopping-distance arithmetic.

The empirical check observed 161 crossing incidents in 30,000 one-second
trials (`0.005367`) against the published `0.005013 / s`, within the test's
declared tolerance. CARLA bindings/server are not available in the local
Python environment, so adapter lifecycle and scenario timing are unit-level
checks; the collision/avoidance case has **not** been validated in CARLA 0.9.16.
Run that integration case with the actual WalkerControl, ego braking driver,
and CARLA ground-truth collision/near-miss logging before treating it as
scenario-verified.

## Recommended research-backed defaults and limits

1. **Arrival process:** begin with a homogeneous Poisson process as a declared
   engineering baseline, not a claim that real traffic is Poisson. Replace or
   stratify it only with measured counts.
2. **No unsupported spatial/time multipliers:** do not infer rates from
   “junction”, “mid-block”, land use, or time of day without corresponding
   data. If a distinction is needed for a controlled experiment, describe it
   as a scenario-design choice.
3. **Crossing behaviour:** use a transparent controlled rule for scripted
   tests. Avoid claiming a universal yielding or jaywalking rate. A later
   fitted model should be based on observations with vehicle speed, gap/TTA,
   pedestrian action, and crossing context recorded.
4. **Walking speed:** no numerical population default is supported by this
   research pass. Prefer a fixed declared test parameter for repeatability;
   use a population distribution only after selecting and documenting an
   appropriate source or collecting local samples.
5. **Use test protocols for safety response, not exposure calibration:**
   Euro NCAP-style controlled tests and CARLA/Leaderboard scenarios can test
   repeatability and response. They do not determine `p_pedestrian`.
6. **Keep the probability meaning intact:** under the Risk API contract, odds
   remain per-second incident-start probabilities. Scenario observations and
   sampled outcomes belong outside the Planner-facing odds file.

## Sources checked

1. Project [Risk API format](../risk_api/FORMAT.md), [hazard registry](../risk_api/hazards.csv),
   and [Planner Risk API notes](planner.md#risk-api-forecast). These establish
   the project-specific probability units, segment coverage, and odds/rolls
   boundary.
2. [Euro NCAP protocol index](https://www.euroncap.com/en/for-engineers/protocols/vulnerable-road-user-vru-protection/).
   The page redirects to the current protocol index, which lists protocol
   generations and a VRU protection section.
3. G. Yannis, E. Papadimitriou, and A. Theofilatos, “Pedestrian gap acceptance
   for mid-block street crossing,” *Transportation Planning and Technology*,
   36(5), 450–462 (2013).
   [https://doi.org/10.1080/03081060.2013.818274](https://doi.org/10.1080/03081060.2013.818274).
4. P. Lawrence, V. Pellacini, D. Blackshields, and L. Filippidis, “The
   Development of Pedestrian Gap Acceptance and Midblock Pedestrian Road
   Crossing Behavior Utilizing SUMO,” *SUMO Conference Proceedings* (2022).
   [https://doi.org/10.52825/scp.v2i.90](https://doi.org/10.52825/scp.v2i.90).
   The publisher page and abstract were checked.
5. S. Chandra and A. K. Bharti, “Speed Distribution Curves for Pedestrians
   During Walking and Crossing,” *Procedia - Social and Behavioral Sciences*,
   104, 660–667 (2013).
   [https://doi.org/10.1016/j.sbspro.2013.11.160](https://doi.org/10.1016/j.sbspro.2013.11.160).
   Bibliographic metadata and the study title were checked; no numeric
   distribution values are asserted here.
6. CARLA [Autonomous Driving Leaderboard](https://leaderboard.carla.org/),
   including its overview of routes and scenario examples. The page links to
   the NHTSA report, but that report was not retrieved in this pass.
7. CARLA [ScenarioRunner documentation](https://scenario-runner.readthedocs.io/en/latest/)
   and [ScenarioRunner repository](https://github.com/carla-simulator/scenario_runner).
   The repository README lists the 0.9.16 release as compatible with CARLA 0.9.16.
8. Y. Kotseruba et al., [JAAD annotations and Python interface](https://github.com/ykotseruba/JAAD).
   The repository description and annotation categories were checked.
9. A. Rasouli, I. Kotseruba, T. Kunic, and J. K. Tsotsos, “PIE: A Large-Scale
   Dataset and Models for Pedestrian Intention Estimation and Trajectory
   Prediction,” ICCV (2019).
   [https://doi.org/10.1109/ICCV.2019.00636](https://doi.org/10.1109/ICCV.2019.00636).
   Bibliographic metadata was checked; no dataset statistics are asserted here.

## Not verified in this pass

- A transferable field arrival intensity (overall or stratified by land use,
  junction/mid-block, or time of day) suitable for Town10.
- A general jaywalking prevalence or pedestrian-yielding probability.
- A Town10-representative pedestrian walking-speed distribution.
- The detailed contents of the linked NHTSA pre-crash typology report and
  individual Euro NCAP test-case parameters. Consult the current primary
  documents before using exact scenario geometry, speeds, or test tolerances.
