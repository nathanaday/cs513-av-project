# Route

A route says where to drive and how fast. The planner reads only the forecast and picks a path and a target speed for each lane. It has three modes:

| Mode | Plans for |
|---|---|
| `naive` | The quickest trip at the speed limits, ignoring hazards |
| `cautious` | The naive trip with a lower speed cap |
| `risk-aware` | The best trade between travel time and risk |

The trip, the risk scale and the hazard weights are under `build` in `otter.yaml`. A hazard's weight is used only on a forecast that has the hazard.

On a forecast with traffic, all three modes plan with the same traffic-aware times: a road takes longer where the car is likely to be held behind traffic, and a junction with traffic lights adds a wait. A quicker route around a busy junction is therefore open to every mode, and the risk-aware route differs from the naive one only for reasons of risk.

Notebook: [route.ipynb](route.ipynb)

## Make One

```bash
uv run otter route make heavy-rain --mode risk-aware     # one route
uv run otter route make heavy-rain                       # all three modes
```

A route depends only on the forecast and the planner settings. Every seed of a forecast shares the same three routes.

## Look at It

```bash
uv run otter route list
uv run otter route show heavy-rain-risk-aware
```

`show` prints the trip, the length, the planned time, the speeds and the risk the planner expects, and gives the path of the card. The card draws the route on the map from A to B, shaded by target speed, with a pale band on each lane where pedestrians may start, and the target speed along the route below it. The card leaves out the spawns, as the planner does. The notebook draws the three routes of a forecast side by side.

## Share It

```bash
uv run otter route push
uv run otter route pull heavy-rain-risk-aware
```

## Use It in Python

```python
from otterlab import build
from otterlab.library import Library, read

path = build.make_route("heavy-rain", "risk-aware")
route = read(path)                        # a pyotter PlannerComputedWaypoints

Library().push(path)
```

## The File

`runs/v1/routes/town10-FORECAST-MODE.SHORT.json.gz` holds each lane of the route with its target speed and expected time, plus the planner settings used. Its card is `town10-FORECAST-MODE.SHORT.png`. When you change the planner, make new routes; the forecasts and spawns stay as they are.
