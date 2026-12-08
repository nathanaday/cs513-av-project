# Final presentation video

The 10-minute presentation video, built by script: real CARLA hood-camera footage, slides,
manim animations, a recorded voiceover, and burned-in subtitles. The structure follows the
presentation rubric: motivation, problem definition, approach, results, challenges and conclusion.

Preview renders are attached to the GitHub release `video-preview-2026-12-08`. The preview with
a synthesized voice is only for checking timing: the rubric does not allow AI voices, and the
submitted video uses Tomo's recorded narration.

## Files

| File | What it does |
|---|---|
| `narration.md` | The script. Eight parts, one line per subtitle. |
| `build_slides.py` | Renders the still slides (HTML to 1920×1080 PNG with headless Chromium). |
| `scenes.py` | The manim animations (STL robustness, forecast and seed, cost, routes, all 312 runs, results). |
| `export_anim_data.py` | Exports the study data the animations draw to `data.json`. |
| `align.py` | Times each narration line in a recording: local Whisper word times matched to the script. |
| `assemble.py` | Cuts slides, clips and animations to the narration and burns in the subtitles. |
| `RECORDING.md` | Recording guide for the narrator (Japanese). |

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
