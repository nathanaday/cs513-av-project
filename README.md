<p align="center">
  <img src="assets/otter_static.jpg" alt="The OTTER mascot: an otter in driving goggles at the wheel of a small blue car" width="420">
</p>

# Optimizing Travel Through Environmental Risk (OTTER)

**Risk-Budgeted Route Planning and Adaptive Behavior for Autonomous Driving**

A group project for CSCI 513 (USC), cluster C4 Autonomous Driving. Its library is [pyotter](pyotter/README.md).

Team: Nathan Aday, Illy Hoang, Yonsoo Kim, Rachel Lin, Tomohiko Uemura, Jeslyn Yang

## About

A careful human driver does not drive the same way everywhere. They slow down in fog, avoid a hard left turn when the sun is in their eyes, and pick an easier route when the weather is bad. Most simulated driving agents do none of this: they take the quickest route and drive it the same way in all conditions.

This project builds a risk-aware route planner that sets its caution from the difficulty of the road and the vehicle's current capability. The planner predicts the risk of each road segment from known hazards such as pedestrians, wet roads, rain, fog, and low sun. It then picks the route and a speed for each segment that minimize travel time plus weighted risk.

We compare two drivers in the CARLA simulator on the same scenarios: a naive driver that takes the quickest route at the speed limit, and the risk-aware driver. Both meet the same hazards in each run. We score each drive on travel time and on outcomes measured from the simulator, such as collisions, close calls, and hard braking. The goal is to find out whether the risk-aware planner makes a drive safer, and what that safety costs in time.

## Directory

| Path | Role |
|---|---|
| [`pyotter/`](pyotter/README.md) | The deliverable: the library's modules (world, planner, driver, visualize) and the runner that drives a scenario in CARLA and evaluates its telemetry |
| [`use-pyotter/`](use-pyotter/README.md) | The lab that runs pyotter on real CARLA servers: the commands that make scenarios, the library of scenarios and runs on Hugging Face, guides with notebooks, and the launchers for CARC, macOS, and Docker |
| [`typings/`](typings/) | Type stubs for the CARLA Python client, read by Pyright and Pylance |

## Status

On December 7, 2026:

- pyotter has its world, planner, driver, and visualize modules, with an offline test suite that needs no simulator.
- The study is 13 scenarios on four CARLA towns, each rolled with 12 seeds and driven by both drivers. All 312 runs were driven on CARC Discovery, and every run reached its destination.
- The planner chose a different road for the two drivers in 11 of the 13 scenarios. On those 132 pairs of runs, the risk-aware driver had 0.51 close calls per run and the naive driver had 1.47. The risk-aware trips were 8 s longer on average, and the 95% interval of that difference (-2 to +20 s) includes zero.
- The scenarios and runs are in the library [otter-usc/otter-library](https://huggingface.co/datasets/otter-usc/otter-library) on Hugging Face.
- The planner's weights are placeholders, and its open items are listed in [use-pyotter](use-pyotter/README.md#open-items-for-the-planner-team).

## Getting Started

Install the library and run its tests from the repository root:

```bash
python -m venv .venv
.venv/bin/pip install -e '.[view]'
.venv/bin/python -m unittest discover -s pyotter -t .
```

The `otter` command in [use-pyotter](use-pyotter/README.md#quick-start) then makes forecasts, routes, and scenarios, and the notebooks in [use-pyotter/guides](use-pyotter/guides/README.md) show each file type. To drive a scenario, follow [use-pyotter](use-pyotter/README.md#run-on-carc) for CARC or [use-pyotter/carla](use-pyotter/carla/README.md) for macOS and Docker.

## Documentation

- [pyotter](pyotter/README.md): the library's architecture, concepts, and guidelines.
- [use-pyotter](use-pyotter/README.md): the data flow between the modules, the library, the cards, and the commands to make scenarios and drive them on CARC.
- [Guides](use-pyotter/guides/README.md): a page and a notebook for each file type.
- [Driving scenarios in CARLA](use-pyotter/carla/README.md): the toolchain image, macOS, Docker, and what each hazard does in the simulator.

External:

- [CARLA](https://github.com/carla-simulator/carla), the driving simulator
- [CARLA on Apple Silicon](https://github.com/nathanaday/carla-mac-os), how the team runs CARLA on M-series Macs
