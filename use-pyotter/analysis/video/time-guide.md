# Video Time Guide

Working outline for a 10-minute presentation. Times below are planning targets, not timestamps from the draft. The current draft video is 8:53; its final timing will change with the new intro and recording. The opening covers motivation and problem definition; the remaining sections follow [narration.md](narration.md).

| Target | Section | Purpose and content | Boundary with other sections |
|---|---|---|---|
| 0:00–1:00 | 1. Motivation | Introduce fastest-route planning and reactive driving. Show why risk varies across roads using sun, dangerous junctions, and pedestrians. Ask whether a route can account for safety before departure. | Establish the problem; save the two-driver experiment and results for later. Illustrate the opening with animation rather than simulator footage. |
| 1:00–3:00 | 2. Problem Definition | Define the road network, origin and destination, hazard forecast, and unknown actual events. State the outputs: route and target speeds. Explain the tension between travel time and safety, and introduce the safety requirements and robustness at a conceptual level. | Introduce what is measured and why; leave the pipeline, cost formula, implementation, and numerical findings to later sections. |
| 3:00–3:50 | 3. Approach: Pipeline | Introduce the CARLA-based pipeline, world forecast, scenario generation, seeds, and paired comparisons. | Build on the intro's forecast concept; explain how scenarios are generated and why both drivers share a seed. |
| 3:50–5:15 | 4. Approach: Planner | Compare the naive and risk-aware drivers. Explain the penalty, time model, joint lane-and-speed search, and example routes. | This section owns the cost formula, Dijkstra's algorithm, and quantitative route example. |
| 5:15–5:55 | 5. Approach: Evaluation | Explain the recorded telemetry, seven requirements, robustness calculation, close-call categories, and independence of evaluation from the planner's penalty. | Expand the intro's safety definition into the evaluation procedure; reserve outcomes for results. |
| 5:55–7:40 | 6. Results: Driving and Safety | Describe the scenarios, paired runs, close calls, safety requirements, robustness, and travel-time results. | Report study outcomes here, not in the motivation. |
| 7:40–8:25 | 7. Results: Predicted Risk | Compare predicted penalties with observed close calls; explain ranking and calibration. | Focus on the prediction's agreement with observations, distinct from the main driver comparison. |
| 8:25–9:35 | 8. Challenges and Conclusion | Discuss the time-model gap, hand-set weights, and limitations of slowing alone. Summarize contributions and the takeaway. | Keep detailed limitations and final claims here. |
| 9:35–10:00 | Timing Margin | Allow for pauses, transitions, and recording variation. | Reallocate after a timed read-through. |

## Intro Handoff

The intro should leave the viewer knowing **what the planner is asked to do**, what information it has, and how safety will be judged. Part 3 can then begin with how the project builds and tests that solution. Explain signal temporal logic and robustness briefly enough that the later evaluation and results can refer to them without repeating the full definition.

The introductory script belongs in [intro-narration.md](intro-narration.md). The two intro sections have been removed from `narration.md`; before rendering, the assembly pipeline will need to read or combine both script files because it currently reads only `narration.md`.
