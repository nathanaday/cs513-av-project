# Forecast

A forecast says what could happen on the map. It gives each lane a chance per second that a pedestrian steps out, gives each weather condition a chance and a strength, and sets the time of day. It does not say what actually happens; [spawns](spawns.md) do.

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

`show` prints the time of day, each condition's chance and strength, and how often pedestrians start. The notebook draws the forecast on the map.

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

`runs/v1/forecasts/town10-FORECAST.SHORT.json.gz` holds the whole road graph with the chances stored on its lanes. It is the largest file type, about 100 KB, and the one every other type is made from.
