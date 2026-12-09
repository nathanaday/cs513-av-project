# Intro Narration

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

We seek a path that optimizes both time and saftey. The algorithm must tell us not only which path to take, but also the target speed along each path. Slowing down on segments with higher hazard probability minimizes the chance of a safety violation.

At drive time, the modeled probability of each hazard becomes a real spawn the driver may have to react to.

In order to measure the robustness of a drive's safety, we analyze recorded telemetry against seven requirements written in signal temporal logic.

First, if the car makes contact, we check its speed at that instant. Contact above half a meter per second is considered a collision, and an unsafe drive.

While moving, it must leave two meters to the nearest road user, and five meters to anyone directly ahead.

The next two rules describe how the ride feels to a passanger. We check for sustained hard braking and excessive acceleration. A brief spike can occur. However, if acceleration stays beyond either limit for more than half a second, the corresponding rule fails.

Finally we check that the drive follows posted speed limits and obeys lighting signals.

The recorded telemetry allows us to measure the margin of robustness against each rule. We consider drives with the highest total margin of robustness to be safer.

When we simulate the same random world seed against a naive, speed-motivated driver, and compare it to a drive planned against the hazard forecast, does the hazard-aware route pass with a larger margin of safety

