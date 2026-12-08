# CS513 final video: narration (about 10 minutes)

Follows the presentation rubric: motivation 1 min, problem 2 min, approach 3 min, results 3 min, challenges and conclusion 1 min.
One recording per part, named partN.m4a. One line below = one subtitle.
Pause about half a second between lines; that pause is what times the subtitles.

## part1 Motivation [clip: town03-evening-sun seed 3, side by side; then motivation slide]
Two cars, one evening, the sun low over the road.
Both face exactly the same hazards: every pedestrian appears at the same place and time in both runs.
On the left, a car that takes the quickest route.
Here it has to stop for a pedestrian with less room than its brakes need.
On the right, a car that planned around the risk before it left. It never has to brake hard.
Risk on the road is not spread evenly. Jaywalkers gather near markets, some junctions have drivers who run the red, and low sun blinds one street but not the next.
Much of this is predictable before a trip starts.
Today, route planners mostly minimize travel time, and safety systems react in the moment.
We asked whether the route itself can be a safety decision.

## part2 Problem definition [problem slide, then STL requirements slide]
Here is the problem we set ourselves, before any solution.
The world is a road graph of lanes, between an origin and a destination.
We are given a forecast for that graph: for every lane, the rate per second at which a pedestrian steps out or a car runs a red light, plus traffic, weather, and the time of day, which sets the sun.
The output is a route: a sequence of lanes, and a target speed on each one, up to the speed limit.
The key assumption is uncertainty. The planner sees only the forecast, the rates. What actually happens on a given day is a random draw from it, and the planner never sees that draw.
The car then drives the plan, and reacts only to what it can see, up to 60 meters ahead.
The objective has two parts that pull against each other: arrive quickly, and drive safely.
To make "safely" precise, we write seven requirements in signal temporal logic, each of the form "always, some condition holds".
Always no collision while moving. While moving, always at least 2 meters from any road user, and 5 meters to whatever is ahead. No braking harder than 3.4 meters per second squared, and no acceleration above 3, for longer than half a second. No speeding, and no entering a junction on red.
Each requirement has a robustness: the smallest margin to its limit over the whole run. Positive means it held, and by how much. Negative means it failed, and by how much.
That margin is why we chose signal temporal logic: it tells us not just whether a run was safe, but how close it came, so two plans can be compared run by run.
So the question becomes: can planning on the forecast make these requirements hold more often, at a small cost in time?
That is hard for three reasons: the planner must act on probabilities, not events; safety and time conflict; and the answer only shows up after driving the plan in a full simulator, many times.

## part3 Approach: the pipeline [novelty slide, pipeline, forecast and seed animation]
What is new is the combination: planning routes and speeds on a probabilistic forecast of hazards, and judging every plan by formal requirements in a closed-loop simulator.
Our solution is a pipeline of five modules, built around CARLA. Each one writes a file the next one reads.
The World Generator writes the forecast for a CARLA map.
In this night forecast, pedestrians are rare, but at one junction a car runs the red about every three seconds.
The Scenario Generator rolls the forecast with a seed: who appears, where, and when.
The same forecast and seed always give the same roll, and both of our drivers face exactly that roll.
That pairing is deliberate. Every comparison we make is between two plans on the same day, so the randomness of the hazards cancels out.

## part4 Approach: the planner [two drivers, cost formula and search, routes]
The planner has two modes, and they are our two drivers.
The naive driver takes the quickest trip at the speed limits.
The risk-aware driver minimizes planned time plus twice a predicted penalty.
The penalty is the expected harm of exposure. On each lane, the forecast rates, weighted by how bad each hazard is and raised by glare, rain or fog, give a hazard score.
The car pays that score for every second it spends on the lane, scaled by a quarter plus the square of its speed over 30 kilometers per hour.
The square is there because stopping distance grows with the square of speed. The quarter means that crawling through danger is never free.
Planned time comes from a model of traffic, the mean wait at each light, bends, and starting and stopping, with its constants fit to measured CARLA drives.
Each lane can be taken at several speeds, so the search runs Dijkstra's algorithm over lane and speed choices together, which returns the plan of least cost exactly, for the model.
On the night with the dangerous junction, the naive route goes straight through it: 141 seconds, penalty 416.
The risk-aware route goes around the block: 27 seconds longer, penalty 12.

## part5 Approach: evaluation [hood clip with HUD, telemetry card, safety slide]
The Driver runs each plan in CARLA and records the run twenty times a second: speed, pedals, acceleration, and the gap to every road user.
The Safety Evaluation computes the robustness of all seven requirements on that recording.
It also finds close calls: moments when the car had to brake hard to stay clear of someone, graded as a yield, a hard stop, or beyond braking.
Crucially, the evaluation never sees the planner's penalty. The planner's model predicts, and the formal requirements judge, independently.

## part6 Results [scenario grid, close calls and STL results, robustness, time, town10-morning-sun clip]
We built 13 scenarios across four CARLA towns. Each has a quick road, a detour, and a story the forecast sets up: red-light runners, jaywalkers, low sun, rain, crowds, a jam, and a quiet control.
Each was rolled with 12 seeds and driven by both drivers: 312 runs on USC's Discovery cluster, and every run arrived.
In 11 of the 13 scenarios, the two drivers took different roads. That gives 132 paired runs.
On those, the naive driver had 1.47 close calls per run. The risk-aware driver had 0.51, about a third.
In formal terms, all seven requirements held in 34 percent of naive runs, and in 67 percent of risk-aware runs. The two-meter gap to other road users held in 83 percent versus 95 percent, and there were three collisions versus one.
Robustness says by how much. On the braking requirement, the median naive run failed by 0.3 meters per second squared, the median risk-aware run held with 0.8 to spare, and risk-aware had more room in 98 of 132 pairs.
The cost in time was small. Risk-aware trips were 8 seconds longer on average, and the 95 percent interval, from minus 2 to plus 20 seconds, includes zero.
Sometimes the safer road was even faster, because pedestrians slow the quick road in ways the planner does not model.
In this morning run, the risk-aware car had no close calls and arrived about 20 seconds earlier.

## part7 Results: did the planner predict the risk? [penalty vs close calls scatter]
We also checked the planner's model against what happened.
In order, it is right. In 11 of 12 scenarios, the route with the higher predicted penalty had more close calls.
Within a route, the stretches the planner rated riskiest were a quarter of the length, but held 58 percent of the close calls.
In size, it is off. Ten times the penalty meant only about 1.8 times the close calls, and the red-light-runner weight is far larger than the close calls runners caused.
So the penalty is a good ranking of risk, but not yet a calibrated estimate of it.

## part8 Challenges and conclusion [challenges slide, then opening clip and end card]
Our hardest challenge was making the planner's model of time agree with the simulator.
It leaves out yielding to pedestrians and slowing in low visibility. On the quick town10 roads, pedestrians alone cost 30 to 80 seconds a run that the plan never counted.
With that time counted, the naive planner would take the safer road in four of five town10 scenarios, so part of the contrast there comes from this gap.
Two more limitations: the penalty weights were set by hand so that each scenario works as designed, not measured from data; and slowing down on risky lanes, without changing roads, showed no clear effect.
Our contributions are a pipeline that plans on hazard forecasts, a risk-aware planner that chooses lanes and speeds together, and a paired, formally evaluated study of 312 runs.
The takeaway: a forecast of who will be on the road lets a car choose a safer route before it leaves, often for only a few seconds more.
Our code and all 312 runs are open. Thanks for watching.
