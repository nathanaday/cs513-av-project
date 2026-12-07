# use-pyotter

This folder is the lab around pyotter: a library of scenarios and their runs on Hugging Face, the `otter` command to make and share them, guides with a notebook for each file type, and commands that drive scenarios on CARLA 0.9.16. It is written for a teammate who wants telemetry for a scenario and has a CARC Discovery account.

## Drive a Scenario on CARC

On a Discovery login node, from this folder:

```bash
uv sync
uv run carla-server                         # queues a GPU job, returns when CARLA answers
uv run otter scenario make heavy-rain --seed 1 --mode naive
uv run otter-drive heavy-rain-seed1-naive   # queues the drive and prints its job ID
tail -f logs/JOB.log
```

When the drive ends, its telemetry and evaluation are in `runs/v1/telemetry/` and in the library. Nothing else needs to be installed, copied, or downloaded by hand.

`SCENARIO` is a name from the library, the first characters of a fingerprint, or the manifest of a stored scenario. A manifest is added to the library, with the files it names, before it is driven.

### First Time on CARC

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh    # uv, once per account
git clone https://github.com/nathanaday/cs513-av-project.git && cd cs513-av-project/use-pyotter
uv sync
uv run hf auth login                               # a token with write access to otter-usc
uv run otter-check
```

The token must belong to a member of the `otter-usc` organization on Hugging Face, which owns the library. Ask a maintainer for an invitation. `otter-check` lists what is set up and what is missing, with the command that fixes each item. The first `carla-server` also fetches the toolchain image, so that one start takes longer.

### The Server

| Command | Effect |
|---|---|
| `uv run carla-server` | Queue a server and wait until it answers. With one already queued or running, wait for that one |
| `uv run carla-server --time 4:00:00` | The same, kept for four hours in place of the default two |
| `uv run carla-server --render` | The same, with CARLA's renderer on, so that drives can be recorded |
| `uv run carla-server status` | Say where the server stands |
| `uv run carla-server stop` | End it and free the GPU |

Ctrl-C during the wait stops the watching and leaves the job in the queue. One server drives one scenario at a time, so drives queued on it run in order. Stop the server when the queue is empty: it holds a GPU until its time runs out.

### Record a Drive

A drive can be recorded from a camera on the car's hood, to replay the scenario and check its conditions by eye. The camera needs a server that renders, so start the server with `--render` and add `--record` to the drive:

```bash
uv run carla-server --render
uv run otter-drive heavy-rain-seed1-naive --record          # writes RUN-hood.mp4
uv run otter-drive heavy-rain-seed1-naive --record --hud    # and RUN-hood-hud.mp4, with the telemetry drawn over it
```

The video plays in real time. It is written beside the run's telemetry in `runs/v1/telemetry/SCENARIO/` and uploaded to the library with it, so it plays in the browser from the dataset's page on Hugging Face. `uv run otter run show RUN` prints its path on the cluster. `otter run pull` leaves videos out. To get one on another machine, download it from the dataset's page, or copy it from Discovery:

```bash
scp NETID@discovery.usc.edu:cs513-av-project/use-pyotter/runs/v1/telemetry/SCENARIO/RUN-hood.mp4 .
```

Rendering is set when the server starts and holds for the life of its job. A server started without `--render` runs with `-nullrhi`, which computes the physics and draws nothing, and a camera would crash it. `otter-drive --record` therefore refuses to queue on such a server and says how to replace it. A server that renders also drives scenarios without `--record`. The camera only renders, so the telemetry is the same either way, and each drive takes longer.

A recorded drive is slower than a plain one. The server draws every tick, and the drive job writes each tick's image as a PNG and encodes them when the drive ends. It gets the `slurm.record` resources in `otter.yaml` in place of `slurm.drive`: one hour, four CPUs and 16 GB. Pass `--time` for a longer drive. Each frame takes on the order of a megabyte and a simulated second has 20 of them, so a 300 s drive holds about 6 GB in `RUN-hood/` until the video is written, after which the frames are deleted. Check `myquota` before recording many drives.

CARLA renders at its default quality. To change that, edit `carla.render_arguments` in `otter.yaml`: `-quality-level=Low` gives a plainer picture that renders faster. The camera's mount, image size and field of view are under `driver.runner.camera` in `pyotter/config.yaml`. [carla/README.md](carla/README.md#recording-a-hood-camera-video) says what the display of `--hud` shows.

### Drive Many Scenarios in Shards

One server drives one scenario at a time, which is slow for a few hundred scenarios. `--shards` splits the scenarios into shards and queues one job for each. A shard job starts a CARLA server of its own on its GPU node, drives its scenarios on it one after another, and uploads their runs. Several shards run at once, and none of them needs `carla-server`.

```bash
uv run otter-drive --study --shards --limit 3     # a trial: one shard with the first three scenarios
uv run otter-drive --study --new --shards         # the rest, 20 to a shard, 10 shards at a time
uv run otter-drive --study --new --shards --shard-size 32 --parallel 5 --time 3:00:00
```

Queue the trial first. It is one job that goes through every step a large batch does: it fetches the toolchain image if that is still missing, starts CARLA, drives, evaluates, and uploads. `otter-drive` refuses to queue several shards before the image is fetched, because each of them would fetch it. Once the trial's runs are in the library, `--new` leaves its scenarios out of the batch.

| Option | Effect |
|---|---|
| `--shards` | Drive in shards, each with a CARLA server of its own |
| `--shard-size N` | Put N scenarios in a shard. The default is 20 |
| `--parallel N` | Let N shards run at once. The default is 10 |
| `--limit N` | Queue only the first N scenarios, with or without `--shards` |
| `--time H:MM:SS` | Give each shard this long. The default is two hours |
| `--record`, `--hud` | Record every drive. Each shard's server then renders, and a shard needs more time |

The shards of one command are the tasks of one Slurm array, so one job ID covers them and the log of shard 3 is `logs/JOB_3.log`:

```bash
squeue --me                           # the shards that run and wait
tail -f logs/JOB_1.log                # one shard as it drives
grep -h "done:" logs/JOB_*.log        # one line for each shard that has ended
scancel JOB                           # cancel them all; `scancel JOB_3` cancels shard 3
```

A shard's last lines say what became of its scenarios, and name the ones that failed:

```
==> shard 3 done: 19 driven, 1 failed, 0 not tried, 0 runs not uploaded
    failed: town03-rain-tips-seed4-naive.0d1c6a2f9b3e
```

After a failed drive the shard starts CARLA again for its next scenario, at most twice (`shards.restarts` in `otter.yaml`). To drive what failed or was not tried, wait until the array has left the queue and run the same command with `--new` again. `--new` counts finished runs only, so queuing while shards still drive would repeat their scenarios. Runs that a shard could not upload stay under `runs/`, and `uv run otter run push` uploads them.

A shard adds four runs to the library in one commit (`shards.upload_every`). Hugging Face accepted 128 commits to the library in an hour on December 6, 2026 and then made the client wait, and ten shards with a commit for each run would pass that.

## Schema Versions

The library is partitioned by pyotter's schema version (`schema_version` in `pyotter/config.yaml`, 1 today). Every library data path starts with `vN/`, and the local `runs/` folder has the same layout. The commands read and write only the partition of the checkout they run from, and they refuse a file whose own `schema_version` differs. When the schema changes, version 2 files go to `v2/` and the `v1/` files stay as they are. The paths below show `v1`.

## The Library

The library is one Hugging Face dataset, named by `repo` in `otter.yaml`. It keeps five types of file, and `runs/` mirrors it. [guides/README.md](guides/README.md) explains each type, with a short page and a notebook for each.

| Type | What it holds | Path in the dataset |
|---|---|---|
| forecast | What could happen, and the time of day | `v1/forecasts/NAME.SHORT.json.gz` |
| spawns | What does happen in one run of a forecast | `v1/spawns/NAME.SHORT.json.gz` |
| route | Where to drive and how fast | `v1/routes/NAME.SHORT.json.gz` |
| scenario | One drive: forecast, spawns, route, driver | `v1/scenarios/NAME.SHORT.json` |
| run | What happened: telemetry and its evaluation | `v1/telemetry/SCENARIO/RUN-telemetry.json.gz` |

One command handles every type with the same verbs:

```bash
uv run otter                                       # what each type is
uv run otter scenario make heavy-rain --seed 1     # make files in runs/
uv run otter scenario list                         # every file, here and in the library
uv run otter scenario show heavy-rain-seed1-naive  # what one file holds
uv run otter scenario card                         # draw the cards that files here lack
uv run otter scenario push                         # upload the new ones
uv run otter scenario pull heavy-rain-seed1-naive  # download one, with its files
```

SHORT is the first 12 characters of the file's fingerprint, the SHA-256 of its bytes. The same inputs always give the same bytes, so a file is kept once however many scenarios use it. Every file is checked with pyotter before it is uploaded and after it is downloaded.

Every file also has a card beside it, a PNG of what it holds: `NAME.SHORT.png`, or `RUN-telemetry.png` and `RUN-evaluation.png` for a run. Cards are drawn when files are made or driven, and they are uploaded and downloaded with their files. [guides/README.md](guides/README.md#cards) says when each card is drawn and what its caption records.

`uv run otter scenario make` with no arguments makes the full scenario set: each named forecast in pyotter's `config.yaml`, rolled with each seed in `otter.yaml`, and planned three ways. That is 135 scenarios sharing 9 forecast files, 45 spawns files and 27 route files. Three of the nine forecasts have traffic: `morning-commute`, `rush-hour-traffic` and `wet-night-runners`.

A drive job uploads its own run. If that upload fails, the job ends with status 3, the files stay in `runs/v1/telemetry/`, and `uv run otter run push` uploads them later. The library commands need no cluster, so they also work on a laptop.

## The Study

`study.yaml` holds the study: 13 scenarios, each a forecast on one of four maps, driven by two drivers (naive and risk-aware) on 12 seeds, which is 312 runs. Each map has one trip with two roads, a quick road and a detour. Each scenario declares a story, which says where its hazard sits relative to those roads and what the two drivers should do about it.

```bash
uv run otter study check                # plan every scenario; say whether its routes show its story
uv run otter scenario make --study      # the 312 scenarios, in runs/
uv run otter scenario make event-crowd --seed 1
uv run otter study lock                 # make the 312 scenarios and pin the study to them, in study.lock
```

### Driving the Study

`study.lock` lists the 312 scenario files the study is pinned to, one `NAME.SHORT` per line. It exists because the same study gives files with other fingerprints on another kind of machine. On December 6, 2026 two scenarios made in a Linux x86-64 container differed from the ones made on an Apple Silicon Mac in every file: a forecast probability differed in its thirteenth digit, and every fingerprint after it followed. Make the study's scenarios on one machine, pin them, and drive them everywhere from the library:

```bash
uv run otter study lock                 # on the machine that makes the scenarios
uv run otter scenario push              # their files, to the library
git add study.lock && git commit        # the list, to the checkout on CARC

uv run otter-drive --study              # on CARC: queue every file the lock names
uv run otter-drive --study night-runners event-crowd    # only those of two scenarios
uv run otter-drive --study --new        # only those that have no run yet, here or in the library
uv run otter-drive --study --new --shards               # the same, in parallel shards
```

On one server the 312 runs go one at a time. [Drive Many Scenarios in Shards](#drive-many-scenarios-in-shards) says how `--shards` drives them in parallel.

`otter-drive --study` takes the files from the library and refuses to start while the library lacks one. It never makes a scenario. After a change to `study.yaml` or to the planner, `otter study lock` says how many files are new, and `--new` then drives exactly those, because a changed scenario has a new fingerprint and its runs go to a folder of their own. A change to the driver's code alone leaves every fingerprint as it was. Drive the study again without `--new` then, and tell the batches apart by their run IDs, which start with the time of the drive.

A scenario is made only if its planned routes show its story (`otterlab/admission.py`). The check plans the trip for both drivers on the scenario's forecast.

| Story | The planned routes must show |
|---|---|
| `clear-run`, `decoy` | Both drivers on the quick road, at the same speeds |
| `worth-the-detour` | Naive on the quick road, risk-aware on the detour |
| `dangerous-junction` | The same, with no traffic in the forecast and every hotspot on a junction that only the quick road passes |
| `rain-tips-the-balance` | The same, and risk-aware on the quick road once the weather is removed |
| `sun-on-one-road` | The same, and risk-aware on the quick road at noon |
| `not-worth-it`, `no-escape` | Both on the quick road, risk-aware slower on some lane |
| `time-against-risk` | Naive on the detour, risk-aware on the quick road |
| `jam-check` | Both on the detour |

The study is built around the `dangerous-junction` story: a night with no traffic, where red-light runners or jaywalkers are far more likely at a few junctions of the quick road than anywhere else, and the detour is quiet and costs time. `night-runners` has the runners, `night-jaywalkers` has the jaywalkers, and `bad-junctions` has both. Half of the runners in those forecasts wait for the car (`runners_ahead: 0.5`): such a runner runs its light when the car is 2 to 4 s from the junction with a light that lets it in, as a waiting pedestrian steps out in front of the car. `night-runners-low-vis` and `night-jaywalkers-low-vis` are the first two again in rain and fog: the hazards of a seed are the same in both scenarios of a pair, and the driver sees about 10 m where a clear night gives 30 m.

Every study scenario has the signal lead of `study.yaml` (181.2 s), so in each roll every junction's traffic lights are in a phase of their own, and the mean over seeds is the mean over phases.

A scenario with `same_crowd_as` must also forecast the same pedestrians and red-light runners as the scenario it names, so that the pair differs only in the weather or the hour. The files of a study scenario are named after its map, such as `town03-rain-tips-seed1-naive`. The study has its own planner settings, `planner` in `study.yaml`: a pedestrian weight of 50, where `otter.yaml` has 20 for the other forecasts. The weight is higher so that a moderate crowd is worth a detour at the detour's true cost in lights: a crowd strong enough to move the risk-aware driver at a weight of 20 blocked its junction for minutes. The car yields to every walker, and traffic cars stand in such a crowd, so `morning-sun` and `event-crowd` have light traffic. A study scenario is rolled for the `duration_s` of `study.yaml`, 480 s, because a run ends when its roll does, and a trip planned at 215 s takes about 100 s more when it meets every light at red.

## Traffic

A forecast with `signals: true` puts CARLA's traffic lights in force and may add traffic cars and red-light runners. The car then follows the vehicle ahead and stops at red, and each run is checked against one more requirement: no entry into a junction on red. Such a forecast is rolled for `build.signals_duration_s` in `otter.yaml`, longer than the others, because the trip takes longer and a run ends when its roll does.

Two scripts support the traffic model. Both need a running CARLA server and a Python with the CARLA client.

```bash
python measure_traffic.py          # what Traffic Manager and the lights do: five questions, with numbers
python calibrate_traffic.py drive  # 22 drives of one route at six traffic densities
python calibrate_traffic.py fit    # the planner's three traffic constants, fit to those drives
python calibrate_lights.py drive   # 52 drives on the study's four maps, each junction's lights in a phase of its own
python calibrate_lights.py fit     # the planner's stop loss at a light, fit to those drives
python calibrate_lights.py drive --maps town01 town10 --seeds 1 2 3 4   # a short check: 10 drives
```

`measure_traffic.py` checks that a run with traffic repeats exactly, that traffic cars keep to their rolled paths, what the lights do, and how traffic cars and red-light runners treat the car. `calibrate_traffic.py fit` and `calibrate_lights.py fit` print the values for `planner.traffic` in pyotter's `config.yaml`. The first fits the wait at a light in the one fixed phase of a forecast without a signal lead, and the second the wait in an unknown phase, which the study's forecasts use. Run all three again after a change to CARLA's version, the map, or the tick. After the speed limit rose to 50 km/h, the stop loss was fit again from the short check alone (8 drives with lights on two maps), and the three traffic constants were not fit again.

## How It Works

`carla-server` submits a GPU job that runs CARLA from the toolchain image under Apptainer and writes its node and port to `.otter/`. With `--render` the job starts CARLA with its renderer in place of `-nullrhi`, and `.otter/server.json` records that, which is how `otter-drive --record` knows whether the server can carry a camera. `otter-drive` submits one small CPU job per scenario. Each waits for the server, runs `python -m pyotter drive` in the same image against the server's node, evaluates the telemetry, and uploads it. The drive jobs of one server share a job name and the `singleton` dependency, which is how Slurm is told to run them one at a time.

`otter-drive --shards` writes the scenarios of each shard to `.otter/batches/BATCH.json` and submits one Slurm array with a task for each shard, throttled to the shards that may run at once. A task starts CARLA in its own GPU job, as the server job does, and drives its scenarios against its own node. Two shards can land on one node, so each tries a different CARLA port first, and each passes its drives a Traffic Manager port of its own (`--traffic-manager-port` of `pyotter drive`), five above its CARLA port. A run's ID ends in its task's job ID, so the runs of two shards never share a name.

The toolchain image (`carla/image/`) holds the CARLA server, a Python 3.10 with the CARLA client, and ffmpeg, which encodes a recorded drive's frames. Its client runs there because the client's wheel needs glibc 2.31, which we expect Discovery's own system to lack (not yet checked on the cluster). Imports of pyotter come from this checkout, so a change to pyotter takes effect on the next drive without a new image.

| Path | Holds |
|---|---|
| `otter.yaml` | Every setting: the dataset, the image, the Slurm account and resources, the shard sizes, CARLA's arguments |
| `study.yaml` | The study: its drivers, seeds, trips and scenarios |
| `otterlab/` | The commands |
| `carla/` | The toolchain image, and the macOS and Docker launchers ([carla/README.md](carla/README.md)) |
| `runs/` | The local mirror of the library, not in git |
| `logs/` | One log per job, not in git |

The converted image is kept in `~/otter-toolchain`, the `storage` folder in `otter.yaml`; set `OTTER_HOME` to keep it elsewhere. The first pull needs about 40 GB free there. Apptainer unpacks the image in that folder, not in `/tmp`, because `/tmp` on CARC's compute nodes is held in memory and the unpacked image does not fit in the server job's memory. The unpacked copy is deleted once the image is converted.

## Status

On November 22, 2026 the commands ran from end to end against stand-ins for Slurm, Apptainer, and Hugging Face. The image's Python layer was built that day and ran pyotter with the CARLA client. On December 6, 2026 the rendering server and the recorded drive were tested the same way. The image's new layers were built on plain Ubuntu 20.04, where they encoded a video from frames and drew the display over it. The same day `otter-drive --shards` was tested against the stand-ins, and the shard job itself was rehearsed on a Mac with CARLA under the Wine wrapper in place of the image: two shards ran at once on one machine, each started a server on a port of its own, and each drove two traffic scenarios on it with its own Traffic Manager port. Uploads were off in that rehearsal. Nothing has run on Discovery yet. These points rest on assumptions and are the first to check there:

- A drive job on the `main` partition can reach CARLA's port on a `gpu` node. If it cannot, add `--nodelist` for the server's node to `slurm.drive.options`.
- Compute nodes can reach `ghcr.io` and `huggingface.co`.
- CARLA 0.9.16 starts under Apptainer with `--nv` on Discovery's GPUs.
- With `--render`, CARLA finds the GPU through Vulkan. The course's instructions render CARLA 0.9.15 on Discovery this way, with `--nv` and `-RenderOffScreen`, from an image that names the NVIDIA Vulkan driver in `/etc/vulkan/icd.d/nvidia_icd.json`. The 0.9.16 base image has no such file, and we expect Apptainer's `--nv` to add the driver's libraries without one, so the toolchain image carries its own copy. If a server started with `--render` exits before it answers, look for Vulkan's error in its log.
- A recorded drive of a study scenario (480 s of hazards) finishes within the hour that `slurm.record` gives it.
- The GitHub Actions runner has room to build the image.
- The account may hold ten GPU jobs at once. If its limit is lower, Slurm keeps the other shards waiting and the batch takes longer.
- Hugging Face accepts commits from several shards at the same moment. A shard whose upload is refused tries again with its next runs and three times at its end, and what is still left stays for `uv run otter run push`.
- A shard of 20 study scenarios finishes within the two hours that `slurm.shard` gives it.

## Maintainer Setup

Do these steps once for the team.

1. Keep `.github/workflows/toolchain-image.yml` on `main`. It builds the image and pushes it under the name in `otter.yaml`. To publish a changed image, raise the tag in `otter.yaml` in the same change.
2. Make the `carla-toolchain` package public in its settings on GitHub. A package starts private even though the repository is public. While it is private, each user exports `APPTAINER_DOCKER_USERNAME` and `APPTAINER_DOCKER_PASSWORD` (a token with `read:packages`) before the first `carla-server`.
3. Create the library and invite each teammate to the [otter-usc](https://huggingface.co/otter-usc) organization on Hugging Face with write access:

   ```bash
   uv run hf repos create otter-usc/otter-library --repo-type dataset
   ```

   To move the library, create a dataset elsewhere and set its name as `repo` in `otter.yaml`.

## Tests

```bash
uv run python -m unittest discover -s otterlab -t .
```
