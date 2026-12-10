# Final presentation video

The 10-minute presentation video, built by script: real CARLA hood-camera footage, slides,
manim animations, a recorded voiceover, and burned-in subtitles. The structure follows the
presentation rubric: motivation, problem definition, approach, results, challenges and conclusion.

Preview renders are attached to the GitHub release `video-preview-2026-12-08`. The preview with
a synthesized voice is only for checking timing: the rubric does not allow AI voices, and the
submitted video uses Tomo's recorded narration.

## Three-minute intro handoff

Open [intro-review.mp4](intro-review.mp4) to review the opening. It runs exactly 3:00 at 1920×1080 and 30 fps, with selectable English captions and room for the narrator to record. The first minute animates the quickest route across a city and three places where that route carries more risk: a road into a low sun, a junction where drivers run red lights, and a fast road beside a crowded event. The next two minutes show the Town10 forecast the planner reads, the route and target speeds it returns, and the seven STL safety requirements checked on one recorded drive. Part 3 of the team script picks up at 3:00.

| To change | Edit here |
|---|---|
| Spoken words and recording marks | [intro-narration.md](intro-narration.md). Record the lines under `## part1` and `## part2`. Each nonblank spoken line is one caption cue. Keep production notes above the two parts. |
| Timing | In [render_intro.py](render_intro.py), `START` gives the start time in seconds of each spoken line plus the final end time. Adding a spoken line requires one more timing entry. `SCENES` sets when each scene starts and `TITLES` sets the heading shown from each time. Each scene module names its own beats as constants at the top of the file. |
| Graphics | One module per scene in [intro/](intro/): `citymap.py` (the city map that opens and closes the first minute), `vignettes.py` (the four street scenes), `town.py` (the forecast and the plan), and `evaluation.py` (the requirements). `street.py`, `chart.py`, `replay.py`, and `gfx.py` hold the drawing they share. `frame()` in the renderer composes the picture at one time. |
| Citations and technical details | `SOURCES` in the renderer holds the on-screen credits. The narration file contains the full reference links. The formulas and limits are in `RULES` in `intro/evaluation.py`; check them against [Driver.requirements](../../../pyotter/modules/driver/driver.py) and the [project defaults](../../../pyotter/config.yaml). |
| Study data on screen | [export_intro_data.py](export_intro_data.py) writes [intro-data.json.gz](intro-data.json.gz), the one data file the renderer reads. |

**What is study data and what is illustration.** The first minute is illustration: the city map and the four street scenes are drawn by the script and carry an "Illustration" credit. Everything from 1:00 on is read from the study library.

| On screen | Source |
|---|---|
| Town10 lanes, pedestrian rates, expected loss of visibility to the low sun, weather, time of day | The `town10-morning-sun.e8899aa1141f` forecast. The visibility loss is computed from it by pyotter's sun model, as the planner does |
| Pedestrians on the three small maps | That forecast rolled with seeds 1 to 3: the first 60 s of each roll |
| Route, target speeds, and the dashed shortest path | The two stored routes of that forecast |
| Speed, gap, acceleration, and red-entry traces; the replay inset; every margin | The telemetry and evaluation of `town03-bad-junctions-seed4-naive`, a drive that satisfied all seven requirements |
| "Another drive" at contact (4.2 m/s) | `town03-evening-sun-seed9-naive`, which failed the contact requirement |
| "Another drive" under braking (0.7 s past the limit) | `town05-quiet-noon-seed9-naive`, which failed the braking requirement |

The exporter recomputes the seven robustness values with pyotter and stops if they differ from the stored evaluation.

**Rebuild the review cut.** The renderer draws with Skia, which `uv` installs for the run, and needs FFmpeg with libx264 on the path. On macOS the text is set in Avenir Next and the formulas in STIX Two; elsewhere it falls back to Inter or DejaVu Sans and to Latin Modern or DejaVu Serif.

```sh
cd use-pyotter/analysis/video
uv run --no-project --python 3.12 --with skia-python python render_intro.py
```

The renderer draws 5,400 frames across several worker processes. FFmpeg encodes the frames as H.264 and embeds the timed captions. Each run replaces [intro-review.mp4](intro-review.mp4) and [intro-review.srt](intro-review.srt). The MP4 is not in git, so a fresh checkout needs this command once. Two options shorten the loop while editing:

```sh
uv run --no-project --python 3.12 --with skia-python python render_intro.py --still 12 118.5        # PNG frames in stills/
uv run --no-project --python 3.12 --with skia-python python render_intro.py --range 98 130 --output intro-part.mp4
```

**Regenerate the data.** Run the exporter only when the example drive or the forecast changes. It needs the study library with its telemetry:

```sh
PYTHONPATH=<repo> uv run --project use-pyotter python export_intro_data.py LIBRARY_V1 [TELEMETRY_DIR]
```

**Record and assemble.** Use the SRT for exact cue times and record parts 1 and 2 separately, targeting 1:00 and 2:00. Place the intro picture at 0:00 in the final edit, align the recordings with their cues, and bring in the team’s part 3 at 3:00. If delivery changes the timing, update the cue times and affected scene beats together and regenerate the intro. Import the SRT if the editor does not retain MP4 captions. The team’s `align.py` and `assemble.py` read `narration.md`; this intro has its own renderer and recording copy.

## Clips for Parts 5, 6, and 8

These clips accompany [narration.md](narration.md), the script for parts 3 to 8. They are 1920×1080 at 30 fps with no audio, and every script writes to `feedback/`. The MP4 files are not in git.

| Clip | For | Made by |
|---|---|---|
| `part5-rerun-full.mp4`, `part5-rerun-close-calls.mp4` | Part 5: one drive, `town10-morning-sun-seed10-naive`, replayed in the Rerun viewer. The second clip is the last 40 s, with a hard stop and a beyond-braking close call. | `record_replay.py` |
| `part6-cards-forecasts.mp4`, `part6-cards-rolls.mp4`, `part6-cards-runs.mp4` | Part 6: one card of the library, then a pull back to all 13 forecasts, all 156 rolls, and all 312 runs. The runs clip ends by dimming the two scenarios where both drivers took the same road. | `render_cards.py` |
| `title.png` (3840×2160), `title.mp4` (5 s) | The title slide: project name, team and roles, and QR codes for the code and the runs. It reads `title-content/` and takes full names from the root README. | `render_title.py` |
| `part8-closing.mp4`, `part8-closing.srt`, `part8-lineNN-*.mp4` | Part 8, lines 4 to 12: the lines the edited script adds after the challenges slide. One scene per spoken line, as one video and as one clip per line. | `render_closing.py`, scenes in `closing/` |

**Rebuild.** The card walls read the card images: forecasts and rolls from `use-pyotter/runs/v1`, telemetry cards from `assets/library/v1`. The closing reads [closing-data.json.gz](closing-data.json.gz) and [intro-data.json.gz](intro-data.json.gz).

```sh
cd use-pyotter
hf download otter-usc/otter-library --repo-type dataset --local-dir analysis/video/assets/library \
    --include "v1/telemetry/*/*-telemetry.png" --include "v1/telemetry/*/*-evaluation.json"
cd analysis/video
uv run --no-project --python 3.12 --with skia-python --with pillow python render_cards.py
uv run --no-project --python 3.12 --with skia-python python render_closing.py --lines
```

**Retime the closing to a recording.** Each line is timed as `assemble.py` estimates it: 2.5 words per second and half a second between lines. After part 8 is recorded and aligned, pass its line times, and every scene stretches to its line:

```sh
uv run --no-project --python 3.12 --with skia-python python render_closing.py --lines --times recordings/part8.times.json
```

**Regenerate the closing data.** `export_closing_data.py` needs every evaluation and the telemetry of the eight drives it names at the top of the file. Its header gives the command.

**Where the closing's numbers come from.**

| On screen | Source |
|---|---|
| One scenario driven twice | The two stored runs of `town01-jaywalk-street-seed1-naive`. Four scenarios of the study have two runs each. |
| The sight zone and the four sight ranges | The sight range recorded in the telemetry of `town03-evening-sun-seed3-naive` and three other drives |
| Risk scale and hazard weights | The `planner` section of `use-pyotter/study.yaml` |
| Slowing down alone | `town03-market-crowd`, where both routes follow the same road: 12 seeds, both drivers |
| The dot grid, close calls, requirements held, trip time | The stored evaluations of all 312 runs; the paired figures use the 132 pairs with different roads |
| Events a fleet would log | The pedestrian events of three rolls of `town10-morning-sun`. The fleet is an illustration. |

## Files

| File | What it does |
|---|---|
| `narration.md` | The team script for parts 3–8, one line per subtitle. Parts 1–2 are in `intro-narration.md`. |
| `build_slides.py` | Renders the still slides (HTML to 1920×1080 PNG with headless Chromium). |
| `scenes.py` | The manim animations (STL robustness, forecast and seed, cost, routes, all 312 runs, results). |
| `export_anim_data.py` | Exports the study data the animations draw to `data.json`. |
| `align.py` | Times each narration line in a recording: local Whisper word times matched to the script. |
| `assemble.py` | Cuts slides, clips and animations to the narration and burns in the subtitles. |
| `RECORDING.md` | Recording guide for the narrator. |

Not in git (see `.gitignore`): `assets/` (rendered slides, animations, clips), `recordings/`, and outputs.

## Rebuild

From this folder, with `assets/` in place:

```bash
uv run --with faster-whisper python align.py recordings           # line times from the recordings
python3 assemble.py out assets/slides assets/clips assets/anim recordings
```

Without `recordings`, `assemble.py` makes a silent preview with timings estimated from word counts.
`PARTS="part1"` in the environment builds only the parts named.

To regenerate the assets:

- Slides: `python3 build_slides.py assets/slides assets/inputs/issue29 assets/inputs/route-cards`
  (inputs: `runs.csv` and `routes.csv` from `analysis/issue29`, and the town01-night-runners route figures).
- Animations: `PYTHONPATH=<repo> uv run --project use-pyotter python export_anim_data.py LIBRARY_V1 FORECAST_DIR ISSUE29_OUT data.json SPAWNS`,
  then render with Docker:
  `docker run --rm --user $(id -u):$(id -g) -v $PWD:/manim manimcommunity/manim:stable manim -r 1920,1080 --fps 30 --disable_caching -q h scenes.py <Scene ...>`
  with `scenes.py` and `data.json` in the mounted folder.
- Clips: town03-evening-sun seed 3 and town10-morning-sun seed 10, both drivers, recorded on CARC with
  `python -m pyotter drive ... --record --hud` on a rendering CARLA server, then `pyotter evaluate --save`
  on each telemetry file. On-screen facts (the hook's close call, arrival times) are read from those
  evaluations, because a recorded drive is a fresh run, not a replay of the study run.

## Numbers on screen

All study numbers come from the locked round-1 results (312 runs): close calls and STL satisfaction on
the 132 paired runs where the two drivers took different roads (11 of 13 scenarios), the trip-time
difference, and the issue #29 penalty-versus-close-calls analysis.
