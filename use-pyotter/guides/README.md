# Guides

These guides show how to make, look at, share and download each file the project uses. Each file type has a short page and a notebook.

## The Five File Types

The forecast contains the road graph. Rolling hazards and planning a route are independent steps. The scenario manifest brings all three files together for a drive.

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

## One Command for Everything

Run these commands from `use-pyotter/`.

```bash
uv run otter forecast make heavy-rain     # make a file
uv run otter forecast list                # see every file, here and in the library
uv run otter forecast show heavy-rain     # see what one file holds
uv run otter forecast card                # draw the cards that files here lack
uv run otter forecast push                # upload new files to the library
uv run otter forecast pull heavy-rain     # download a file from the library
```

Use the same six verbs for spawns, routes and scenarios. Driving a scenario creates a run. Use `list`, `show`, `card`, `push` and `pull` to work with runs. Run `uv run otter` alone for a summary, and add `--help` to any command for its options.

For forecasts, spawns, routes and scenarios, give a name, a name with its short fingerprint, or at least four characters from the start of its SHA-256 fingerprint. A unique part of a name also works. If several files match, use the fingerprint from the listing. Add `--here` to list local files offline.

For runs, filter the listing by scenario. Use the run ID, or `SCENARIO/RUN`, to show one local run.

## Where Files Live

Files you make or download go in `use-pyotter/runs/`, which git ignores. The library is one Hugging Face dataset, set by `repo` in `otter.yaml`, and it has the same folders:

```
runs/v1/forecasts/   runs/v1/spawns/   runs/v1/routes/   runs/v1/scenarios/   runs/v1/telemetry/
```

Forecast, spawns, route and scenario filenames include the first 12 characters of the SHA-256 of their stored bytes. A manifest records the full fingerprints of its three inputs. Runs use a scenario folder and a run ID. Each evaluation sits beside its telemetry.

## Cards

Every file has a card beside it: a PNG that shows what the file holds. The card of `town10-heavy-rain.SHORT.json.gz` is `town10-heavy-rain.SHORT.png`. A run has two: `RUN-telemetry.png` for its signals and `RUN-evaluation.png` for its safety requirements. Open the PNG while you look through the files; each guide says what its card shows.

`make` draws the card of each file it writes, and a drive on CARC draws the cards of its run. `push` uploads each file's card with it, and `pull` downloads it. When the library has no card for a file, `pull` draws one, and `push` draws and uploads one. `otter TYPE card NAME` draws a card again, for example after changing the figures.

The caption along the bottom of a card names its file and the pyotter version and git commit that drew it. "With local changes" after the commit means the working tree had uncommitted edits at the time.

## Checks

When sharing inputs, the lab checks the file type, schema version and filename fingerprint. For a scenario it also checks the full fingerprint of each input and verifies that the route and spawns belong to its forecast. Run transfers check the telemetry signals, the scenario and input fingerprints, and the verdicts in any accompanying evaluation. A rejected download leaves the previous local copy in place.

## Setup

```bash
cd use-pyotter
uv sync --extra notebook          # the notebooks need Jupyter, and Rerun for replays
uv run hf auth login              # use a token with write access to share files
uv run otter-check                # says what is set up and what is missing
```

Open a notebook in `guides/` and pick `use-pyotter/.venv` as the kernel. The notebooks run without a Hugging Face login. They push and pull only if you set `SHARE = True` at the top.
