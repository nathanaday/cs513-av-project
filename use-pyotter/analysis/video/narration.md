# CS513 final video: narration (about 10 minutes)

Follows the presentation rubric: motivation 1 min, problem 2 min, approach 3 min, results 3 min, challenges and conclusion 1 min.
One recording per part, named partN.m4a. One line below = one subtitle.
Pause about half a second between lines; that pause is what times the subtitles.

(Part 1 and Part 2 have moved to intro-narration.md)

## part3 Approach: the pipeline [novelty slide, pipeline, forecast and seed animation]

(( Removed description on how seeds are rolled, since it was briefly touched on in the first 3 mins ))

Our pipeline has five modules built around CARLA, where modules exchange data through shared APIs.
First, the World Generator builds a hazard forecast for a CARLA map.

(( Remvoed the sceanrio example - that was touched on already in the first three mins))

Next, the Scenario Generator samples that forecast using a fixed seed—deciding who spawns, where, and when.
Using the same forecast and seed always produces the exact same traffic roll, and both of our drivers run on it.
That way, we're always comparing two plans under identical conditions.

## part4 Approach: the planner [two drivers, cost formula and search, routes]

Our planner has two modes, which act as our two drivers.
The naive driver just takes the fastest route at the speed limit.
The risk-aware driver minimizes planned travel time plus twice a predicted risk penalty.
That penalty measures expected exposure to hazards. For each lane, we take the forecasted hazard rates, weight them by severity, and scale them up for glare, rain, or fog.
The car accumulates that lane's hazard score for every second it spends there, multiplied by a speed factor: one quarter plus the square of its speed over 30 kilometers per hour.
Squaring the speed reflects how stopping distance grows, while that one-quarter floor means crawling through a dangerous lane is never free.
Planned travel time comes from a model of traffic, average light waits, turns, and acceleration, with constants fit to real CARLA runs.
Since each lane can be driven at several speeds, we run Dijkstra's algorithm over lane-and-speed pairs to find the exact minimum-cost plan under our model.
On the night map with the red-light runner, the naive route cuts straight through the intersection: 141 seconds, penalty 416.
The risk-aware route detours around the block: 27 seconds slower, with a penalty of just 12.

## part5 Approach: evaluation [hood clip with HUD, telemetry card, safety slide]
The Driver executes each plan in CARLA and logs telemetry twenty times a second: speed, pedal inputs, acceleration, and distance to every nearby road user.
Then, our Safety Evaluation checks all seven formal requirements against that log and computes their robustness.
It also flags close calls—moments where the car had to brake hard to avoid someone—and grades them as a yield, a hard stop, or beyond braking.
Importantly, the evaluator never sees the planner's penalty. The planner predicts risk, and the formal requirements grade the actual drive on their own.

## part6 Results [scenario grid, close calls and STL results, robustness, time, town10-morning-sun clip]
We built 13 scenarios across four CARLA towns. Each has a fast road, a detour, and a specific forecast setup: red-light runners, jaywalkers, low sun, rain, crowds, a traffic jam, and a quiet control.
We rolled each scenario with 12 seeds and ran both drivers—312 runs total on USC's Discovery cluster, and every single run finished.
In 11 of the 13 scenarios, the two drivers chose different routes, giving us 132 paired runs.
Across those pairs, the naive driver averaged 1.47 close calls per run, while the risk-aware driver averaged 0.51—roughly a third as many.
On the formal specs, all seven requirements passed in 34 percent of naive runs versus 67 percent of risk-aware runs. The two-meter clearance rule passed 83 percent versus 95 percent of the time, with three collisions dropping to one.
Robustness tells us the safety margin. On the braking requirement, the median naive run failed by 0.3 meters per second squared, while the median risk-aware run passed with 0.8 to spare—beating naive in 98 of the 132 pairs.
And the time cost was small. Risk-aware trips were 8 seconds longer on average, with a 95 percent confidence interval from minus 2 to plus 20 seconds.
Sometimes the safer detour was actually faster, because pedestrians slow down the quick road in ways the planner doesn't model.
In this morning clip, for example, the risk-aware car had zero close calls and arrived about 20 seconds earlier.

## part7 Results: did the planner predict the risk? [penalty vs close calls scatter]
We also checked how well the planner's predicted penalty matched what actually happened.
For ranking, it worked well: in 11 of 12 scenarios, the route with the higher predicted penalty also had more close calls.
Even within a single route, the riskiest quarter of the road accounted for 58 percent of all close calls.
For magnitude, though, it's off. A ten-times jump in penalty only meant about 1.8 times as many close calls, and our red-light-runner weight was much higher than the close calls they actually caused.
So right now, the penalty is useful for ranking routes, but it isn't a calibrated risk estimate yet.

## part8 Challenges and conclusion [challenges slide, then opening clip and end card]
Our biggest modeling challenge was getting the planner's travel-time estimate to match the simulator.
Right now, it doesn't account for yielding to pedestrians or slowing down in low visibility. On the fast Town10 roads, pedestrians alone added 30 to 80 seconds per run that the planner never saw.
If that delay were modeled, the naive planner would already pick the detour in four of the five Town10 scenarios—so part of our contrast there comes from that gap.
Another major hurdle was making our runs deterministic. To keep comparisons fair across pairs, we had to lock down random seeds and modify agent behavior to use deterministic decision-making.
We also made deliberate trade-offs that leave a sim-to-real gap.
First, we left out onboard perception for the main driver. Instead, it uses deterministic rules and a line-of-sight visibility zone that shrinks with bad conditions—which kept vision-model or RL policy noise from muddying the planner comparison.
Similarly, those visibility effects from weather and low sun are proof-of-concept estimates, not calibrated to how real sensors actually degrade.
On the planning side, our penalty weights were hand-tuned rather than learned from data, and slowing down on risky lanes without changing routes didn't show a clear safety benefit.
More broadly, we designed our hazard forecasts to test the concept of risk-aware routing, assuming a real fleet could gather similar stats over time—though building an accurate, real-world hazard model is a dedicated project on its own.
Overall, we built a forecast-driven planning pipeline, a joint lane-and-speed risk planner, and a paired, formally evaluated benchmark of 312 runs.
The main result is simple: knowing what hazards are likely ahead lets a car pick a much safer route before it even leaves, usually for just a few extra seconds.
Our code and all 312 runs are public. Thanks for watching.