# Guides

These guides show how to make, look at, share and download each file the project uses. Each file type has a short page and a notebook.

## The Five File Types

A drive starts from a forecast and ends with a run. Each step writes one file.

```
forecast ──┬──> spawns ──┐
           │             ├──> scenario ──> run
           └──> route ───┘
```

| Type | What it holds | Guide |
|---|---|---|
| forecast | What could happen: the map, the chance of each hazard, and the time of day | [forecast.md](forecast.md) |
| spawns | What does happen in one run: the forecast rolled with a seed | [spawns.md](spawns.md) |
| route | Where to drive and how fast, planned from the forecast alone | [route.md](route.md) |
| scenario | One drive: a forecast, spawns and route, and the driver | [scenario.md](scenario.md) |
| run | What happened when a scenario was driven, and whether it was safe | [run.md](run.md) |

The planner sees only the forecast. It never sees the spawns, so it plans against the odds and not against what will actually happen.

## One Command for Everything

Every type uses the same five verbs. Run them from `use-pyotter/`.

```bash
uv run otter forecast make heavy-rain     # make a file
uv run otter forecast list                # see every file, here and in the library
uv run otter forecast show heavy-rain     # see what one file holds
uv run otter forecast push                # upload new files to the library
uv run otter forecast pull heavy-rain     # download a file from the library
```

Swap `forecast` for `spawns`, `route`, `scenario` or `run`. Runs come from driving, so `run` has no `make`. Run `uv run otter` alone for a summary, and add `--help` to any command for its options.

A file can be named by its full name, by part of its name, or by the first few characters of its fingerprint. `heavy-rain-seed1`, `town10-heavy-rain-seed1` and `ea00` can all mean the same file.

## Where Files Live

Files you make or download go in `use-pyotter/runs/`, which git ignores. The library is one Hugging Face dataset, set by `repo` in `otter.yaml`, and it has the same folders:

```
runs/v1/forecasts/   runs/v1/spawns/   runs/v1/routes/   runs/v1/scenarios/   runs/v1/telemetry/
```

Every file name ends in the first 12 characters of its fingerprint, a hash of its contents. The same inputs always give the same file, so making a file twice changes nothing, and a file is stored only once even when many scenarios use it.

## Checks

Every file is opened and checked with pyotter before it is uploaded and after it is downloaded. A file is refused if it is damaged, if its contents do not match its fingerprint, or if it was written by a different schema version. A scenario is also refused if any file it names is missing.

## Setup

```bash
cd use-pyotter
uv sync --extra notebook          # the notebooks need matplotlib
uv run hf auth login              # only to push or pull; needs write access to otter-usc
uv run otter-check                # says what is set up and what is missing
```

Open a notebook in `guides/` and pick `use-pyotter/.venv` as the kernel. The notebooks run without a Hugging Face login. They push and pull only if you set `SHARE = True` at the top.
