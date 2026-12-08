# Recording guide

`assemble.py` builds the video from the narrator's voiceover, the slides, the animations, the CARLA
footage and the subtitles. The narrator only records **eight audio files**. Subtitle timing and slide
changes follow the recording automatically.

## 1. What to read

- The script is [narration.md](narration.md). Under `## part1` to `## part8`, **one line = one subtitle**.
- Do not read the headings (`## part…`) or the text in `[ ]`.
- One part = one file, named `part1` to `part8` (any extension: `.m4a`, `.wav`, `.mp3`, …).
- Put the files in `use-pyotter/analysis/video/recordings/` (not tracked by git).

| File | Content | Lines | About |
|---|---|---|---|
| part1 | Motivation (the two cars side by side) | 9 | 0:55 |
| part2 | Problem definition (problem, STL, why STL) | 13 | 2:10 |
| part3 | What is new, the pipeline, forecast and seed | 7 | 0:50 |
| part4 | Planner (two drivers, cost, Dijkstra) | 10 | 1:25 |
| part5 | Evaluation | 4 | 0:40 |
| part6 | Results (all 312 runs fast-forwarded, close calls, robustness, time) | 9 | 1:45 |
| part7 | Did the planner predict the risk? | 5 | 0:45 |
| part8 | Challenges, limitations, conclusion | 7 | 1:10 |

About 1,400 words, about 10 minutes in total (the rubric asks for a 10-minute talk).

## 2. How to read

1. Read the script as written, at a normal pace. Leave a short pause (0.5 to 1 s) between lines.
2. Speech recognition (Whisper) matches the recording to the script to find where each line starts,
   so taking a breath in the middle of a line is fine.
3. If you misread, re-record the whole part. That is the easiest fix; the longest part is just over two minutes.
4. Aim for about 140 words a minute. Running a little over 10 minutes in total is fine; if it goes well
   past 10:30, read slightly faster.

## 3. Recording setup

- A phone voice memo is enough. Use a quiet room, with the phone 20 to 30 cm from your mouth.
- Turn off air conditioning and fans: the pauses between lines are used to place the subtitle breaks.
- Record all eight files in the same place at the same distance, so the levels match.

## 4. Building the video (after recording)

```bash
cd use-pyotter/analysis/video   # from the repo root
# 1) Time each line by speech recognition (runs locally, about 15 s per part)
uv run --with faster-whisper python align.py recordings
# 2) Assemble (a few minutes)
python3 assemble.py out assets/slides assets/clips assets/anim recordings
```

- Step 1 prints each line's start and end and saves them to `recordings/partN.times.json`; step 2 uses them.
- A line reported as "no words recognized for lines …" is timed from its length. Play it back to check.
- Output: `out/cs513-final-video.mp4` (subtitles burned in, levels matched across parts) and `out/subtitles.srt`.
- To check one part only: `PARTS=part1 python3 assemble.py out-part1 assets/slides assets/clips assets/anim recordings`
- After re-recording one part, re-run step 1 for that part (`... align.py recordings part3`), then step 2.
- Without `recordings`, step 2 makes a silent preview with timings estimated from word counts.

## 5. Changing slides or animations

| To change | Edit | Then |
|---|---|---|
| Script or subtitles | narration.md | Re-run assemble.py. If you add or remove lines, check the line numbers in `visuals()` in assemble.py. |
| Still slides | build_slides.py | `python3 build_slides.py assets/slides assets/inputs/issue29 assets/inputs/route-cards` |
| Animations (manim) | scenes.py | Re-render with Docker manim, copy to `assets/anim/` |
| What shows on which line | `visuals()` in assemble.py | Re-run assemble.py |

In `visuals()`, `at(i)` switches just before line `i` of that part (counted from 0) starts.
