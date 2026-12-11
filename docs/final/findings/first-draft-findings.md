# First Draft Findings

Review of `docs/final/draft/final_report.tex` (working copy of December 10, 2026) against the CSCI 513 final report rubric and template. Section, table, figure, and equation numbers follow the compiled preview PDF. Claims were checked against `pyotter/`, `use-pyotter/study.yaml`, and the stored routes and forecasts in `use-pyotter/runs/v1/`. The Round 1 telemetry is not stored locally, so measured results were checked only for internal consistency. Citations were not checked against their sources.

## Summary

| Criterion | Points | Likely band as drafted (estimate) | Main reason |
|---|---|---|---|
| Technical rigor | 35 | Low "very good" | Sound proposition and proof, but the STL requirements and the close-call metric are never defined |
| Results | 35 | "Very good" | Honest negative results, but the discussion contradicts itself and the conclusion contradicts the results |
| Context | 20 | "Satisfactory" to low "very good" | Good routing coverage, no novelty statement, one filler paragraph |
| Writing | 10 | "Satisfactory" | Duplicate title, broken formatting, duplicated paragraphs, internal jargon |

Fix first: T1, T2, R1, R2, R4, C1, W1, W2, W5. The always-cautious driver has its own section after the writing findings (A1 to A4).

## Technical Rigor (35 Points)

### T1. The STL Requirements Are Never Stated

- **Stated:** Section 1.2 says drives are judged by "the robustness of safety requirements stated in Signal Temporal Logic (Section 3.1.4)". Section 2.1.5, "Safety requirements", is an empty heading.
- **Issue:** No section gives the seven formulas or defines robustness. Two partial formulas appear inside a parenthesis in Section 6.1, without the outer "always" operator. The thresholds of `speed_limit` and `no_red_entry` are missing. The library already holds all seven as formulas (`Driver.requirements`), so the content exists and only needs to be written. The template asks the report to explain how, where, and why formal reasoning was used.
- **Rubric:** Technical rigor (meaningful use of formal reasoning; precision of the formulation). Writing (organization).

### T2. The Close Call Has No Formal Definition

- **Stated:** Section 6.1: close calls are "stretches (≥ 0.1 s) where maintaining the 2.0 m minimum gap to a detected road user requires deceleration above 3.4 m/s², graded as yield, hard stop, or beyond braking ..., excluding false alarms shorter than 0.5 s or staying beyond 10 m."
- **Issue:** The close call is the primary outcome and it is defined in one parenthetical sentence. The required deceleration, v²/(2(room − gap)), is not given. The grading rule is not given. In the code the grade uses the braking needed to avoid contact, while the trigger uses the braking needed to keep 2 m. That is why a "yield" close call can exist, and the report does not explain it. "Demand" (Section 6.3, "demand 0.21") is never defined. "≥ 0.1 s" and "shorter than 0.5 s" read as a contradiction because they measure two different durations.
- **Rubric:** Technical rigor (precision of the formulation). Results (reproducibility).

### T3. The Objective Is Defined Three Ways

- **Stated:** Eq. (1) gives T = Σ L_e/v_e. Eq. (5) uses 3.6D/v. Eq. (7) adds bends, traffic, and lights. Launch and stop times are added after the search.
- **Issue:** The objective in the problem statement is not the one the planner minimizes or reports. Units change between equations: Eq. (1) has no 3.6 factor although ρ_e takes km/h. The length is L_e in one place and D in another.
- **Rubric:** Technical rigor (precision of the formulation). Writing (consistent notation).

### T4. The Exactness Claim Is Overstated in the Discussion

- **Stated:** Section 6.4: "Algorithm 1 returns the exact global minimum of J_λ". Table 6: "The plan minimizes J_λ over routes and speeds" with basis "Formal". The same paragraph says "Only one property of OTTER rests on a formal guarantee".
- **Issue:** Proposition 1 covers the cost before launch and stop times are added. Section 3.2 says the returned plan is 0 to 4.8 s slower than the optimal plan once they are included. Section 4.2 states this limit correctly, and Section 6.4 and Table 6 drop it. Table 6 also lists two formal claims, not one.
- **Rubric:** Technical rigor (correctness; formal reasoning).

### T5. The Naive Plan Is Not Always at the Speed Limit

- **Stated:** Section 1.2: "With λ = 0, the solution is the quickest route driven at the limit." Table 2 gives the naive target speed as "Road speed limit (50 km/h)".
- **Issue:** The stored naive routes for `event-crowd`, `morning-sun`, and `jam-or-crowd` set the final step to 45 or 42 km/h. In Eq. (7) the traffic factor multiplies the bend time and the bend loss, which do not shrink with speed, so planned time rises with speed on that segment. The report should describe this or the model should change.
- **Rubric:** Technical rigor (correctness of the methods). Results (correctness).

### T6. Table 1 Admits That Key Choices Have No Justification

- **Stated:** Table 1, column "How chosen": η is "Not documented"; v_ref is "retained without a documented reason"; the speed grid's "step size not documented"; b is "A design choice, not tuned"; for λ, "values of 5 and 10 were used for a time and withdrawn".
- **Issue:** The rubric grades justification of design choices, and this column says there is none. The choice of v_ref matters: Section 3.2 shows it moves the slowing threshold from 1.33 to 0.396. Each row needs a reason or a sensitivity result.
- **Rubric:** Technical rigor (justification of design choices).

### T7. The Justification of λ Does Not Hold

- **Stated:** Section 4.3: an offline sweep "selected λ = 2". The same section says routes depend on the weights only through κ_k = λ w_k, and that κ_ped = 100 was chosen because all 13 scenarios give their intended outcome only for κ_ped in [95.5, 108].
- **Issue:** Only the product matters, so the sweep's λ = 2 was chosen under a different pedestrian weight (κ_ped = 40 in Table 4) and does not carry over. The admission check set the effective parameter. The report also presents the product dependence as a scan result ("56 groups"), although it follows from Eq. (3) and (4) in one line, since λ s_e is linear in λ w_k.
- **Rubric:** Technical rigor (justification; formal reasoning).

### T8. The v² Term Cites a Source That Does Not Give It

- **Stated:** Section 4.1: "The rate grows with v² because the risk of injury to a pedestrian rises steeply with impact speed [Rosén and Sander]."
- **Issue:** The source fits a fatality curve to impact speed. It supports "steeply" and does not support a quadratic. The same v² term also prices red-light runners, which the source does not cover. Present v² as a modelling choice and give its reason.
- **Rubric:** Technical rigor (justification). Context (accuracy of citations).

### T9. Methods Cover Only the Planner

- **Stated:** Section 4 has four subsections: hazard scoring, the search, planner parameters, and the planner time model.
- **Issue:** The hazard sampling model, the controller, and the evaluation appear only as prose in Section 3.1. A reader cannot tell how p_{e,k} follows from the pedestrian rate per km, or how an event is drawn each second. Half of the system has no method description.
- **Rubric:** Technical rigor (correctness and precision of the methods). Results (reproducibility).

## Results (35 Points)

### R1. The Always-Cautious Comparison Uses the Planner's Own Penalty

- **Stated:** Section 6.4: "offline, however, always-cautious carries 8.2× higher predicted penalty (161.5 vs. 19.8) ..., showing why spatial avoidance matters more than blanket slow driving."
- **Issue:** Sections 1.2 and 3.1.4 say the penalty must not judge drivers, because the risk-aware planner minimizes it. The only driven evidence points the other way: in Table 4 the cautious driver has 8.3 contacts per 100 drives against 13.0 for the risk-aware driver at the matching κ_ped = 100. Section 1.2 asks "How close does it compare to the safety of an always-cautious driver?" and Round 1 does not answer it.
- **Rubric:** Results (correctness; quality of the analysis).
- **See also:** the section "Always-Cautious Driver" below, which covers why the driver was cut and what the draft still says about it.

### R2. The Conclusion Contradicts the Results

- **Stated:** Section 7: "the plan gets tested through simulation against naive and always-cautious drivers" and "Further testing is needed to determine whether lower predicted risk leads to fewer close calls".
- **Issue:** Round 1 did not drive the always-cautious driver. The abstract and Section 6 report a 65% drop in close calls where the routes differ. The conclusion gives no number and no finding, and reads as written before the results. The template asks it to summarize the principal findings.
- **Rubric:** Results (discussion of results). Writing (organization).

### R3. The Time Cost Is Framed as No Cost

- **Stated:** Sections 6.2 and 6.4: a "modest, statistically indistinguishable time cost" that is "statistically indistinguishable from zero (95% CI [−0.24, +17.03] s)".
- **Issue:** An interval that barely includes zero does not show that the cost is zero. Its upper end is 17 s, or 25.6 s over scenarios, on a 186 s trip. Section 6.4 also says part of the Town10 time advantage comes from the time model's omission of pedestrian and visibility delays. Report the estimate and the interval, and drop "indistinguishable".
- **Rubric:** Results (correctness; quality of the analysis).

### R4. The Scenarios Are Not Independent

- **Stated:** Section 6.1: 13 scenarios × 12 seeds give 156 pairs. Section 6.2 gives intervals "over pairs" and "over scenarios".
- **Issue:** `study.yaml` has one trip per map, so four trips. Three groups of scenarios reuse one pedestrian roll (`same_crowd_as`): `market-crowd`, `rain-tips`, and `evening-sun`; `night-runners` and its low-visibility variant; `night-jaywalkers` and its low-visibility variant. The setup does not say this. Both bootstraps treat scenarios as independent, so the intervals are too narrow.
- **Rubric:** Results (experimental methodology; correctness).

### R5. Scenario Parameters Are Missing and Extreme

- **Stated:** Section 6.1 names the scenario regimes by label only.
- **Issue:** No table gives the forecast values. The hotspot multipliers decide the outcome: pedestrian hotspots of 30× to 100× and runner hotspots of 200× to 300× on the quick road, which is about one red-light runner every 3 s at junction 222. A reader can neither reproduce the scenarios nor judge their realism. The limitations do not mention the size of these multipliers.
- **Rubric:** Results (reproducibility; methodology; limitations).

### R6. The Headline Result Omits Its Design Caveats

- **Stated:** Abstract: naive drives "average 1.47 close calls per trip, while risk-aware drives average 0.68".
- **Issue:** Section 6.1 says scenarios were admitted only if the planned routes showed the intended outcome, and Section 4.3 says the weights were tuned until all 13 passed. The hazards are also drawn from the same forecast the planner reads. The abstract and the conclusion state neither. The passing window for κ_ped is narrow (95.5 to 108), and no drives test another setting.
- **Rubric:** Results (significance of the results; limitations).

### R7. Simulator Noise Is Understated

- **Stated:** Section 6.4, limitation (v): "CARLA physics is slightly non-deterministic". The abstract calls the runs "matched pairs".
- **Issue:** In `quiet-noon` both drivers have the same plan and the same spawns, yet one seed's trip times differ by 51.7 s and the severe close calls differ (9 against 10). That is the noise floor of every paired comparison, and it is not slight. The report gives no repeat-run estimate of it. The same "easy control" has 1.0 close calls per run at a penalty of 3.8, twice the rate of `night-runners` at a penalty of 416, and the report does not discuss what the control shows.
- **Rubric:** Results (methodology; quality of the analysis).

### R8. The Penalty Validation Contradicts Itself

- **Stated:** Section 6.4: "the penalty model ranks risk reliably in order". Figure 2 caption: "Closed-loop validation of the penalty model ... Higher predicted penalty predicts more close calls in 10/12 scenarios".
- **Issue:** The next paragraph says the 10-of-12 count tests the planner's route choice and not the ranking, because the higher-penalty route is always the naive one. Table 6 rates the ranking "Measured, weak" and the size prediction "Not supported". A log-log correlation of 0.378 over 25 routes is weak. Remove "reliably" and "validation".
- **Rubric:** Results (correctness; quality of the analysis).

### R9. Conjectures Are Presented as Explanations

- **Stated:** Section 6.4, on `market-crowd`: "Three factors explain this negative result".
- **Issue:** None of the three is tested, and the next paragraph says "We therefore make no claim about the effect of the speed choice alone". Factor (i) does not follow: a step-out distance fixed by the speed limit gives a slower car more time to stop, which predicts fewer close calls. The template asks the report to separate supported conclusions from conjectures.
- **Rubric:** Results (quality of the analysis).

### R10. The Collision Counts Disagree

- **Stated:** Section 6.4: "Three of the six occurred on the shared seed-9 pedestrian roll" in `evening-sun`, `market-crowd`, and `rain-tips`. Section 6.3: in `market-crowd`, "on seed 9 both drivers collide with a pedestrian".
- **Issue:** Two collisions in `market-crowd` plus at least one in each of the other two scenarios is at least four. Check the counts against the evaluation files. Section 6.2 also lists "Moving collisions fell from 3 to 1" among the gains, and counts this small support no claim.
- **Rubric:** Results (correctness).

### R11. The Speed Choice Is Barely Exercised

- **Stated:** The title and abstract describe a planner that chooses "a route and speeds". Table 5 has no speed column.
- **Issue:** The stored risk-aware routes keep 50 km/h on every step in `night-jaywalkers` and its low-visibility variant, and go no lower than 46 km/h in `bad-junctions`. The only test of speed alone is `market-crowd`, with a negative result. Report how far each plan slowed, and state that the Round 1 gain is a route effect.
- **Rubric:** Results (significance; quality of the analysis). Technical rigor (claims match the method).

### R12. Two Headline Metrics Share One Signal

- **Stated:** Section 6.2: the share of runs satisfying all seven requirements "nearly doubled from 34.1% to 66.7%".
- **Issue:** Three of the seven requirements hold in every run. The all-seven rate tracks `braking_comfort` (36.4% to 67.4%). That requirement and the close call share the 3.4 m/s² threshold and both grow with speed. The two numbers are presented as separate evidence and are largely one.
- **Rubric:** Results (quality of the analysis).

### R13. The Supporting Study Is Underspecified

- **Stated:** Section 6.1: the Mac comparison "comprises 300 drives per driver" and "its intervals resample the 50 (trip, seed) clusters".
- **Issue:** 300 drives in 50 clusters is six drives per cluster, and the report does not say what the six are. The numbers of trips, seeds, and forecasts are not given. The name describes a laptop and not a study design.
- **Rubric:** Results (reproducibility). Writing (clarity).

### R14. Reproducibility Pointers Are Missing

- **Stated:** Section 5.1.4: parameters are read from `config.yaml` "at the ultimate commit, frozen on December 8, 2026". Section 6.1: files "are archived in `otter-usc/otter-library`".
- **Issue:** The report gives no repository URL, no commit hash, no host for the archive, no cluster hardware or container details, and no command that reruns the study.
- **Rubric:** Results (technical details for reproducibility).

### R15. No Figure Shows a Measured Result or a Drive

- **Stated:** Section 6.3 gives four text-only observations. Figure 2 shows predicted quantities and one scatter of predicted against measured.
- **Issue:** The main result, close calls and travel time by scenario with their spread, exists only in tables. No map shows the quick road and the detour. No speed profile, requirement margin, or replay frame appears, although the template asks for representative demonstrations and the library draws them.
- **Rubric:** Results (quality of the analysis). Writing (figures).

## Context, Related Work, and Novelty (20 Points)

### C1. The Report Has No Novelty Statement

- **Stated:** Section 2.2.6 gives one sentence: "OTTER is the only one to combine probabilistic hazard forecasts with joint route and segment-speed selection". The line that points to a novelty section is commented out.
- **Issue:** The template requires a "Novelty" part in Methods that separates the team's contributions from existing methods and tools. The report never lists what the team built (the hazard model, the scoring rule, the seeded scenario roll, the controller, the STL monitor, the close-call metric) against what it reused (Dijkstra, CARLA, Traffic Manager).
- **Rubric:** Context (clear articulation of novel contributions).

### C2. The "Other Layers" Paragraph Is Filler

- **Stated:** Section 2.2.5: "The four papers in the project repository address other layers."
- **Issue:** The paragraph cites two sensor-fusion surveys, a control paper, and a lane-selection preprint, then says none of them relates to the project. "In the project repository" means nothing to a reader. Three of the four are preprints with no venue.
- **Rubric:** Context (relevance of references). Writing (conciseness).

### C3. The Evaluation Method Has No Related Work

- **Stated:** STL is cited once, to Maler and Nickovic (2004).
- **Issue:** That paper gives the Boolean semantics. Robustness comes from later work, such as Fainekos and Pappas (2009) and Donzé and Maler (2010); confirm these before citing. The report cites no prior work on testing driving systems against temporal-logic requirements in simulation, or on surrogate safety measures such as required deceleration, which the close call resembles. The evaluation is half of the contribution.
- **Rubric:** Context (understanding of prior work; accuracy of citations).

### C4. Citation Details Need a Check

- **Stated:** `ref.bib` titles Krumm and Horvitz (2017) "Risk-Aware Planning: Methods and Case Study on Safe Driving Routes". Section 2.2.3 says "Speed is a decision in all three" after describing four works.
- **Issue:** The published title is, to my recollection, "... Methods and Case Study for Safer Driving Routes"; confirm it. The count "three" does not match the four works above it, and the next sentence leaves Norstad et al. out of the comparison.
- **Rubric:** Context (accuracy of references and citations).

## Clarity and Quality of Technical Writing (10 Points)

### W1. The Title Repeats a Phrase

- **Stated:** "... Risk-Aware Route and Speed Planning for Autonomous Driving for Autonomous Driving".
- **Issue:** "for Autonomous Driving" appears twice.
- **Rubric:** Writing (clarity).

### W2. Markdown and Unicode Break the Formatting

- **Stated:** Backticks around `use-pyotter/study.yaml`, `study.lock`, `world.pedestrians.ahead_s`, `evening-sun`, `market-crowd`, `rain-tips`, and `admission.py`. A Unicode em dash in Section 6.2.
- **Issue:** LaTeX prints backticks as mismatched quote marks. The em dash is dropped, so the PDF reads "risk-aware planningexcept". The page footer also reads "Preprint. Under review."
- **Rubric:** Writing (quality of presentation).

### W3. Appendix References Point Into the Body

- **Stated:** Section 4.2 cites "(Appendix 4.4)". Section 4.3 says "Table 1 in the appendix".
- **Issue:** Section 4.4 is in Methods and still carries its "APPENDIX BLOCK" comment. The appendix is empty.
- **Rubric:** Writing (logical organization).

### W4. Internal Jargon Is Undefined

- **Stated:** "Round 1" (first used in Section 3.2), "the Mac comparison" (used in Section 5.2.2, defined in Section 6.1), "story", "the roll", "spawns", "Planner team", "World team", "Risk API", "the `carla-work` directory", "junction 222", "seed 1227", and config keys such as `driver.map_export.speed_limit_kmh`.
- **Issue:** These are team terms. "Round 1" is never defined, and no later round exists. Section 3.2 also says "the 13 study trips", while Section 6.1 and `study.yaml` have one trip per map, so four.
- **Rubric:** Writing (clarity; precision of technical explanations).

### W5. Section 6.4 Says Everything Twice

- **Stated:** Paired paragraphs: "Formal guarantees versus empirical findings" and "Basis of each planner claim"; "Why slowing down on the same road did not help" and "Statistical weight of the same-road result"; "Validation and calibration of the hazard model" and "What the penalty comparison tests"; "Gaps in the travel-time model" and "Size of the travel-time omission".
- **Issue:** Each pair covers one topic in two voices, and the second often corrects the first (see R8 and R9). The report runs 21 pages. The rubric says generic or verbose AI-assisted content loses points.
- **Rubric:** Writing (logical organization; conciseness).

### W6. The Implementation Section Covers Only the Planner

- **Stated:** Every subsection of Section 5 starts with "Planner".
- **Issue:** The section says nothing about the world, driver, and evaluation modules, the cluster, the container, or the launchers. It spends space on line counts and file names. Two sentences are unclear: "The module was then ported into pyotter from the Planner team's design. The module's travel-time model was writen for bends, traffic, and traffic lights."
- **Rubric:** Writing (organization). Results (reproducibility).

### W7. Figure 2 and Table 5 Are Hard to Read

- **Stated:** Figure 2 is drawn with hand-placed coordinates. Table 5 is scaled to the page width.
- **Issue:** In panel (a) the "Cautious" label runs into panel (b)'s axis title, "λ=16" overlaps "Study (λ=2)", and the ticks 190 and 200 collide. In panel (b) the legend covers a data point, the trend label overlaps "Runner routes" and leaves the panel, and the gray point and lines are missing from the legend. Table 5 prints too small to read. Table 4 lands inside a paragraph.
- **Rubric:** Writing (quality and readability of figures and tables).

### W8. Terms and Symbols Vary

- **Stated:** λ = 2 and λ = 2.0; w_ped and w_pedestrian; w_rlr and w_red_light_runner; "driver", "mode", and "planner" for the same thing; "close calls" and "real close calls"; "contacts", "collisions", and "moving collisions"; "penalty", "risk", "risk rate", "hazard score", and "risk measure".
- **Issue:** A reader cannot tell which words are synonyms. ρ denotes both the risk rate ρ_e and the Spearman correlation. ℓ = 30 m is justified by "the median Town10 junction lane length" in Table 1 and by "the median length of the pedestrian crossing" in Section 5.2.2.
- **Rubric:** Writing (precision and consistency of explanations and notation).

### W9. Typos and Garbled Sentences

- **Stated:** "sucha as"; "guaranty" and "guaranties"; "writen"; "multiplicate"; "conditions are multiplies with events"; "ℓ=30-m"; "Probability of a red-light-runner are"; "hazards forecasts"; "offers and advantage"; "at the ultimate commit"; a double period in Section 7.
- **Issue:** Several sentences also need a rewrite. "Ethical evaluation is also inherently difficult" (Section 1.1) probably means "empirical". Section 1.2 misplaces a parenthesis in the list of outcomes and states the research questions twice. Section 2.1.4 defines events as "the probability that one may occur at that particular instance per second". Section 6.1 says "Because both drivers share the exact forecast ..., each pair shared the same forecast".
- **Rubric:** Writing (clarity).

## Always-Cautious Driver

This section follows up on R1 and R2. The numbers below come from re-planning all 13 scenarios in the cautious mode against the stored forecasts.

### Background: What the Driver Is and Why It Was Cut

The always-cautious mode keeps the naive route and re-prices each stretch at min(20 km/h, limit) (Algorithm 1, line 10). It chooses nothing: the re-planned cautious route has the same segments as the naive route in all 13 scenarios.

The original plan (`docs/plan.md`) included it as the safe-and-slow end of the comparison: "Without the always-cautious driver, nobody can tell a smart planner from a slow one." The team removed it from the study on December 6, 2026, and `study.yaml` lists only `[naive, risk-aware]`. The likely reasons, from the project notes and the team's account:

- It is the naive driver at a lower speed. It tests the cost of driving slowly everywhere and tests nothing about choosing a route or a speed. The scenario plan says it "measured the price of driving slowly everywhere and nothing about choosing".
- It is not a maximally cautious driver. That driver would take the lowest-exposure route as slowly as allowed. The 20 km/h cap on the quickest route still crosses every hotspot the naive driver crosses.
- Its outcome is known in advance: slower, with fewer and milder conflicts. The Mac comparison already shows this (8.3 contacts per 100 drives against 20.7, for 43.6% more time).
- The freed runs paid for more seeds and scenarios (12 seeds, 13 scenarios, 312 runs).

The draft still carries the driver from the plan. The paper notes hold an open task for this: "Remove references to the cautious driver; or explain why it was dropped".

### A1. The Stated Reason for the Cut Is Incomplete

- **Stated:** Section 6.1: closed-loop evaluation of always-cautious "was omitted from Round 1 due to cluster compute budget".
- **Issue:** Compute budget alone reads as a gap, and a grader can ask why the team did not run fewer seeds. The design reason is stronger and is the one on record: the mode keeps the naive route, so it cannot test route or speed choice, and its result is known before it runs. The draft should state that reason. It should also answer the question the plan raised, whether the planner is smart or only slow. Round 1 answers it without the cautious driver: the risk-aware plans mostly keep the limit (see R11), and the gain comes from the route.
- **Rubric:** Technical rigor (justification of design choices). Results (experimental methodology, baselines).

### A2. The 8.2× Figure Comes From Three Scenarios

- **Stated:** Section 6.4: always-cautious "carries 8.2× higher predicted penalty (161.5 vs. 19.8)". Figure 2 caption: "routing around hotspots cuts predicted penalty far more effectively than uniform slowing".
- **Issue:** The means reproduce (183.7 s and 161.5), but three red-light-runner scenarios carry about 80% of the cautious total (penalties of 409, 633, and 635). Their size comes from the runner weight of 1000, which Section 6.4 calls over-priced. Across the 13 scenarios the median ratio is 2.3×. In `market-crowd` and `quiet-noon` the cautious plan has the lower predicted penalty (47.0 against 52.7, and 2.4 against 3.8). The comparison also rests on the planner's own penalty (R1).
- **Rubric:** Results (correctness; quality of the analysis).

### A3. The Explanation of the Cautious Penalty Is Wrong

- **Stated:** Section 6.2: the cautious plan keeps a penalty of 161.5 "because slowing down without rerouting increases exposure duration ... through high-rate junctions where baseline risk b = 0.25 still accrues".
- **Issue:** Under Eq. (4) the penalty per meter falls as speed falls, down to 15 km/h, so longer exposure is not the cause. The cap lowers the penalty by 30% to 41% in eleven scenarios. It lowers it by under 2% in the two `night-runners` scenarios: the runner penalty sits on junction lanes where the cap barely changes the driven speed, most likely because bends already hold the car near it. The real cause is the route: 95% of the naive plan's mean penalty is on junction lanes, and the cautious plan crosses the same junctions.
- **Rubric:** Results (correctness of the analysis). Technical rigor (correctness).

### A4. References to the Driver Remain Throughout the Draft

- **Stated:** The places listed in the table below.
- **Issue:** The draft promises a three-driver comparison, delivers two drivers, and says in the conclusion that three were tested. Each leftover either needs the one-sentence reason from A1 or should be removed.
- **Rubric:** Results (quality of the analysis). Writing (logical organization; consistency).

| Place | What it says | Problem |
|---|---|---|
| Section 1.2 | Asks "How close does it compare to the safety of an always-cautious driver?" | Round 1 cannot answer it |
| Section 4.2, Algorithm 1 | Defines the cautious mode | Fine if the report explains that the mode exists and was not driven |
| Table 1 | Cautious cap 20 km/h, "Default, not tuned" | No justification; the cap is 40% of the current limit and was two-thirds of the limit in the Mac comparison |
| Section 6.1, Table 2 | Lists always-cautious as "Offline planner only" | Gives compute budget as the only reason (A1) |
| Figure 2(a), Section 6.2 | Plots the cautious point and explains its penalty | Explanation is wrong (A3) |
| Table 4, Section 6.2 | Mac comparison row: 8.3 contacts, +43.6% time | The only driven evidence, under older code and a 30 km/h limit |
| Section 6.4 | The 8.2× claim | A2 and R1 |
| Section 6.4, limitation (ii) | "Round 1 did not run always-cautious" | Presents a design decision as a limitation |
| Section 7 | "tested ... against naive and always-cautious drivers" | False for Round 1 (R2) |

If the report wants a safe-end reference, the large-λ end of the offline sweep is the closer match to a maximally cautious plan: at λ = 16 the planner takes the low-exposure route at reduced speed (196.6 s, penalty 13.5 in Figure 2(a)). It is a predicted quantity and carries the limit in R1.

## Checked and Found Correct

- The offline always-cautious means (183.7 s planned time, penalty 161.5) reproduce from the stored forecasts.

- Table 3 totals, rates, and percentages agree with the per-scenario rows of Table 5.
- The means quoted in Sections 6.2 and 6.4 (planned and measured times, penalties, the +43.6 s planned difference, the 54 to 98 s Town10 gaps) follow from Table 5.
- Planned time and penalty in Table 5 match the 26 stored routes.
- Eq. (6), the 0.396 and 1.33 thresholds, the 15 km/h floor, and the 45% bound follow from Eq. (4) and (5).
- The monotonicity argument for λ and the proof of Proposition 1 are sound for the search objective.
- Graph sizes (124, 417, 486, 168 segments; 160, 502, 604, 200 links) match the stored graphs.
- Planner line counts (674 source, 370 test) and test counts (30 planner tests, 337 in total) match the repository. The suite ran with no skipped tests here, against "2 are skipped" in Section 5.1.2.
- Controller and world constants quoted in Sections 3.1 and 6.1 match `config.yaml` and `study.yaml`.
