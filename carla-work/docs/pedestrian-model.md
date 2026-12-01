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
