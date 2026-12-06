# Forecast

A forecast says what could happen on the map. It gives each lane a chance per second that a pedestrian steps out, gives each weather condition a chance and a strength, and sets the time of day. It does not say what actually happens; [spawns](spawns.md) do.

A forecast can also carry traffic: a density of traffic cars on each lane, in cars per km, and a chance per second that a car runs a red light at each junction that has traffic lights. Both need `signals: true`, which puts the traffic lights in force. A forecast without it has no traffic and the car ignores the lights, as before.

Notebook: [forecast.ipynb](forecast.ipynb)

## Make One

The named forecasts live under `world.forecasts` in `pyotter/config.yaml`, from `clear-noon` to `storm-crowds`.

```bash
uv run otter forecast make heavy-rain     # one forecast
uv run otter forecast make                # every named forecast
```

To try a forecast of your own, add it to `world.forecasts` and make it by name. The notebook also shows how to build one by hand in Python.

## Look at It

```bash
uv run otter forecast list
uv run otter forecast show heavy-rain
```

`show` prints the time of day, each condition's chance and strength, how often pedestrians start, and the traffic, and gives the path of the card. The card draws one map per hazard: each lane shaded by the chance per second that a pedestrian starts there, and the whole map shaded by each condition's expected severity. The low-visibility map adds the sun's glare lane by lane. A forecast with traffic adds a map of the density on each lane and a map of the chance of a red-light runner on each light-controlled junction lane. The notebook draws the same figure.

## Share It

```bash
uv run otter forecast push                # upload every new forecast
uv run otter forecast pull heavy-rain     # download one
```

## Use It in Python

```python
from otterlab import build
from otterlab.library import Library, read

path = build.make_forecast("heavy-rain")
graph = read(path)                        # a pyotter WorldRoadGraph, with the forecast on it

library = Library()
library.push(path)
path = library.pull("forecast", "heavy-rain")
```

## The File

`runs/v1/forecasts/town10-FORECAST.SHORT.json.gz` holds the whole road graph with the chances stored on its lanes. The bundled Town10 forecast occupies about 100 KB compressed. Its card is `town10-FORECAST.SHORT.png`.
