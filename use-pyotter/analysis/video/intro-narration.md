# Intro Narration

Recording copy for the 3:00 review cut. Record part 1 and part 2 separately. Each spoken line matches one cue in intro-review.srt. The times are targets for the read.

## Citation Opportunities

- **Fastest versus safest route:** [Krumm and Horvitz (2017), Risk-Aware Planning](https://www.microsoft.com/en-us/research/publication/risk-aware-planning-methods-case-study-safe-driving-routes/) studied routes that trade predicted crash risk against travel time. Introduce as prior work, rather than implying this project invented the trade-off.
- **Low sun and visibility:** [Karvat and Givigi (2025), Adver-City](https://arxiv.org/abs/2410.06380) studied object detection under glare, rain, and fog in CARLA. It supports the perception challenge, not a claim that the hypothetical highway is a measured site.
- **Pedestrians and red-light runners:** [Najm, Smith, and Yanagisawa (2007), Pre-Crash Scenario Typology](https://www.nhtsa.gov/sites/nhtsa.gov/files/pre-crash_scenario_typology-final_pdf_version_5-2-07.pdf) documents these types of encounters. The locations in the narration are illustrative, not sourced measurements.
- **Forecasting a hazard:** [Koc et al. (2021), Pedestrian Emergence Estimation](https://ieeexplore.ieee.org/document/9565071/) estimated pedestrian emergence from visible cues and used the estimate to adjust speed. This is a related local-control example; our forecast is supplied before the trip.
- **Safety margins:** [Donzé and Maler (2010), Robust Satisfaction of Temporal Logic](https://doi.org/10.1007/978-3-642-15297-9_9) supports the conceptual explanation of robustness as a quantitative margin.
- **Hazard responses and close calls:** [Amundsen and Hydén (1977), Traffic Conflicts Workshop](https://www.ictct.net/wp-content/uploads/XX-Oslo-1977/1977-Proceedings.pdf) provides context for evaluating conflicts alongside collisions. The later evaluation section explains this project's measure.

## Recording Marks

| Time | Picture |
|---|---|
| 0:00 | Route choice |
| 0:15 | Sun glare |
| 0:27 | Red-light runner |
| 0:39 | City event |
| 0:50 | Route decision |
| 1:00 | Town10 forecast |
| 1:16 | Route and target speed |
| 1:32 | Random seeds |
| 1:38 | Safety from telemetry |
| 1:48 | Contact and clearance |
| 2:10 | Braking and acceleration |
| 2:28 | Speed limit and red signals |
| 2:43 | Safety margin and handoff |

## part1 Motivation [0:00–1:00]

In a simple autonomous driving application, naive path finding chooses the quickest route between the origin and destination. Once en route, safety decisions are made in the moment based on perception and reaction.

However, the fastest route is not guaranteed to be the safest.

Consider the fastest path connecting the destination faces directly into the evening sun, lowering the vehicles visibility range and impacting its ability to perceive hazards.

Or in the middle of a clear night, all routes are relatively quicker, but some take you through intersections where statistical data shows a higher number of auto accidents.

Or a highway that is usually quicker passes a large, outdoor event on this given day, and the chances of jaywalkers are much higher than usual

In each case, the fastest route may come at a safety cost. 

## part2 Problem definition [1:00–3:00]

Let's define the problem in more detail. 

We consider that many hazards can be statistically modeled and planned around to improve safety with a minimal impact on time to destination.

For example, in this scenario we have a statistical distribution of where pedestrians aggregate on this map. Given the time of day, facing east limits visibility due to low sun angle.

So we have an origin and destination, and a probabilistic map of where hazards may occur. We seek a path that minimizes the drive's exposure to certain hazards with a minimal delay to its time of arrival. The algorithm must tell us not only which path to take, but also the target speed along each path. Slowing down on segments with higher hazard probability minimizes the chance of a safety violation.

Multiple random seeds create a set of deterministic scenarios where the hazards are spawned. These scenarios are rolled in CARLA driving simulator.

In order to measure the robustness of a drive's safety, we analyze recorded telemetry against seven requirements written in signal temporal logic.

First, if the car makes contact, we check its speed at that instant. Contact above half a meter per second is considered a collision, and an unsafe drive.

While moving, it must leave two meters to the nearest road user, and five meters to anyone directly ahead.

The next two rules describe how the ride feels to a passanger. We check for sustained hard braking and excessive acceleration. A brief spike can occur. However, if acceleration stays beyond either limit for more than half a second, the corresponding rule fails.

Finally we check that the drive follows posted speed limits and obeys lighting signals.

The recorded telemetry allows us to measure the margin of robustness against each rule. We consider drives with the highest total margin of robustness to be safer.

When we simulate the same random world seed against a naive, speed-motivated driver, and compare it to a drive planned against the hazard forecast, does the hazard-aware route pass with a larger margin of safety

