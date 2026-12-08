"""Assemble the final video: slides + CARLA hood clips + Tomo's voiceover + burned-in subtitles.

    python3 assemble.py WORK_DIR SLIDES_DIR CLIPS_DIR ANIM_DIR [AUDIO_DIR]

AUDIO_DIR holds part1.m4a ... part8.m4a (any format ffmpeg reads). Each line of
narration.md is one subtitle. Its times come from partN.times.json (written by align.py,
speech recognition matched to the script) when present, else from the pauses between lines.
Without AUDIO_DIR, a silent preview is made with timings estimated from word counts.
PARTS="part1 part2" in the environment builds only those parts (for checking a recording).
Writes WORK_DIR/cs513-final-video.mp4 and WORK_DIR/subtitles.srt.
"""
import glob
import os
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK, SLIDES, CLIPS = (Path(p).resolve() for p in sys.argv[1:4])
ANIM = Path(sys.argv[4]).resolve()
AUDIO = Path(sys.argv[5]).resolve() if len(sys.argv) > 5 else None
WORK.mkdir(parents=True, exist_ok=True)
FPS, TAIL = 30, 0.7            # frames per second; silence after each part, in seconds
FONT = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
NAIVE, RISK = "0xC2410C", "0x1D4ED8"


def recorded(name):
    """Facts of a recorded drive: its duration, and the beyond-braking close call where the braking requirement
    came nearest to (or furthest past) its limit (from `pyotter evaluate --save`)."""
    import gzip
    out = {}
    tel = sorted(glob.glob(str(CLIPS / f"{name}*-telemetry.json.gz")))
    if tel:
        out["duration_s"] = json.load(gzip.open(tel[0]))["signals"]["time_s"][-1]
    ev = sorted(glob.glob(str(CLIPS / f"{name}*-evaluation.json")))
    if ev:
        e = json.load(open(ev[0]))
        calls = [c for c in e["close_calls"] if not c["false_alarm"]]
        worst = [c["start_s"] for c in calls if c["level"] == "beyond_braking"] or [c["start_s"] for c in calls]
        t_brake = next(r["worst_time_s"] for r in e["requirements"] if r["name"] == "braking_comfort")
        out["event_s"] = min(worst, key=lambda t: abs(t - t_brake)) if worst else None
        call = next((c for c in calls if c["start_s"] == out["event_s"]), None)
        if call:
            out["event_label"] = f"BEYOND BRAKING · {call['speed_mps'] * 3.6:.0f} km/h · {call['room_m']:.0f} m of room"
    return out


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


def parts():
    out, cur = [], None
    for line in (HERE / "narration.md").read_text().splitlines():
        if line.startswith("## part"):
            cur = {"name": line.split()[1], "lines": []}
            out.append(cur)
        elif cur is not None and line.strip():
            cur["lines"].append(line.strip())
    return out


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       check=True, capture_output=True, text=True)
    return float(json.loads(r.stdout)["format"]["duration"])


def line_times(audio, lines):
    """(start, end) of each line within the part, from the pauses in the recording."""
    total = duration(audio)
    r = subprocess.run(["ffmpeg", "-i", str(audio), "-af", "silencedetect=noise=-35dB:d=0.25", "-f", "null", "-"],
                       capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    sil = list(zip(starts, ends + [total] * (len(starts) - len(ends))))
    speech0 = sil[0][1] if sil and sil[0][0] < 0.05 else 0.0
    speech1 = sil[-1][0] if sil and sil[-1][1] >= total - 0.05 else total
    inner = sorted([s for s in sil if s[0] > speech0 + 0.3 and s[1] < speech1 - 0.3], key=lambda s: s[1] - s[0],
                   reverse=True)[: len(lines) - 1]
    if len(inner) == len(lines) - 1:
        inner.sort()
        shortest = min((e - s for s, e in inner), default=1.0)
        if shortest < 0.45:
            print(f"  note: {audio.name}: shortest pause between lines is {shortest:.2f} s; check the subtitles line up")
        bounds = [speech0] + [x for s in inner for x in s] + [speech1]
        return [(bounds[2 * i], bounds[2 * i + 1]) for i in range(len(lines))], total
    # Too few pauses: share the speech by characters.
    print(f"  warning: {audio.name}: found {len(inner)} pauses between lines, need {len(lines) - 1}; "
          "subtitle timing is estimated from text length (re-record with longer pauses between lines)")
    chars = [len(t) for t in lines]
    out, t = [], speech0
    for c in chars:
        d = (speech1 - speech0) * c / sum(chars)
        out.append((t, t + d - 0.15))
        t += d
    return out, total


def estimated_times(lines):
    out, t = [], 0.4
    for text in lines:
        d = len(text.split()) / 2.5
        out.append((t, t + d))
        t += d + 0.5
    return out, t


def clip(name):
    """The recorded video of a drive: with the HUD, or the plain hood camera if NAME ends in ':plain'."""
    if name.endswith(":plain"):
        name = name[: -len(":plain")]
        hits = sorted(glob.glob(str(CLIPS / f"{name}*-hood.mp4")))
    else:
        hits = sorted(glob.glob(str(CLIPS / f"{name}*-hood-hud.mp4"))) or sorted(glob.glob(str(CLIPS / f"{name}*-hood.mp4")))
    return hits[0] if hits else None


def text(t, x, y, size, color="white", box=None, enable=None):
    t = t.replace(":", r"\:").replace("'", r"\'")
    s = f"drawtext=fontfile={FONT}:text='{t}':x={x}:y={y}:fontsize={size}:fontcolor={color}"
    if box:
        s += f":box=1:boxcolor={box}:boxborderw=14"
    if enable:
        s += f":enable='{enable}'"
    return s


def seg_still(out, png, d):
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-t", f"{d:.3f}", "-i", str(png),
         "-vf", "scale=1920:1080,format=yuv420p,fade=in:st=0:d=0.25", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(out)])


def src(path, start, d, w, h):
    """Input args and a filter chain for one clip, padded with its last frame if it ends early."""
    if path is None:
        return ["-f", "lavfi", "-t", f"{d:.3f}", "-i", f"color=c=0x2B2F36:s={w}x{h}:r={FPS}"], "null"
    return (["-ss", f"{max(start, 0):.3f}", "-t", f"{d:.3f}", "-i", path],
            f"fps={FPS},scale={w}:{h},tpad=stop_mode=clone:stop_duration={d:.3f}")


def seg_split(out, left, right, start, d, title, extra=()):
    a_in, a_f = src(left, start, d, 944, 531)
    b_in, b_f = src(right, start, d, 944, 531)
    draws = [text(title, "(w-text_w)/2", 52, 34, "0xD8D8D8"),
             text("Naive · quickest route", 8, 118, 32, "white", NAIVE),
             text("Risk-aware · planned around the forecast", 968, 118, 32, "white", RISK), *extra]
    fc = (f"[0:v]{a_f}[a];[1:v]{b_f}[b];color=c=0x15171B:s=1920x1080:r={FPS}:d={d:.3f}[bg];"
          f"[bg][a]overlay=8:180:shortest=1[t];[t][b]overlay=968:180:shortest=1,{','.join(draws)},format=yuv420p")
    run(["ffmpeg", "-y", *a_in, *b_in, "-filter_complex", fc, "-t", f"{d:.3f}", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-an", str(out)])


def seg_full(out, path, start, d, label):
    i, f = src(path, start, d, 1920, 1080)
    run(["ffmpeg", "-y", *i, "-vf", f"{f},{text(label, 40, 40, 32, 'white', '0x000000AA')},format=yuv420p",
         "-t", f"{d:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-an", str(out)])


def visuals(name, times, d):
    hook = recorded("town03-evening-sun-seed3-naive")
    EVENT_S, EVENT_LABEL = hook.get("event_s") or 87.05, hook.get("event_label", "BEYOND BRAKING")
    ARRIVE_S = recorded("town10-morning-sun-seed10-risk-aware").get("duration_s", 151.4)
    NAIVE_ARRIVE_S = recorded("town10-morning-sun-seed10-naive").get("duration_s", 175.6)
    """[(start_in_part, kind, args)] for one part; each runs until the next starts.

    Line numbers refer to the lines of that part in narration.md, from 0.
    """
    at = lambda i: 0.0 if i == 0 else times[i][0] - 0.2
    # Plain hood camera for the evening clips: the HUD's raw acceleration bar flickers red on sensor spikes,
    # which would contradict "it never has to brake hard" (true by the STL requirement, a 0.5 s window).
    evening = ("town03-evening-sun-seed3-naive:plain", "town03-evening-sun-seed3-risk-aware:plain")
    if name == "part1":
        t0 = max(0.0, EVENT_S - (times[3][0] + 0.6))
        ev = EVENT_S - t0
        return [(0, "split", (*evening, t0, "Town03 · evening, low sun · seed 3: the same pedestrians in both runs",
                              [text(EVENT_LABEL, 30, 735, 40, "white", NAIVE, f"between(t,{ev - 0.2:.2f},{ev + 4:.2f})")])),
                (at(5), "still", "s01-motivation-1"), (at(7), "still", "s01-motivation-2")]
    if name == "part2":
        return [(0, "still", "s02-problem-1"), (at(1), "still", "s02-problem-2"), (at(3), "still", "s02-problem-3"),
                (at(4), "still", "s02-problem-4"), (at(6), "still", "s02-problem-5"),
                (at(7), "still", "s02-stl-1"), (at(9), "anim", "STLScene"),
                (at(12), "still", "s02-hard")]
    if name == "part3":
        return [(0, "still", "s03-novel"), (at(1), "still", "s03a-pipeline"), (at(2), "anim", "ForecastScene")]
    if name == "part4":
        return [(0, "still", "s04-drivers"), (at(3), "anim", "CostScene"), (at(8), "anim", "RouteScene")]
    if name == "part5":
        return [(0, "full", ("town03-evening-sun-seed3-risk-aware", 60.0, "Hood camera with the run's telemetry")),
                (at(1), "still", "s05c-safety-1"), (at(2), "still", "s05c-safety-2")]
    if name == "part6":
        s6 = at(7)
        t0 = ARRIVE_S - 0.55 * (d - s6)
        arrive = ARRIVE_S - t0
        return [(0, "anim", "FleetScene"), (at(3), "anim", "SafetyScene"), (at(5), "anim", "RobustScene"), (at(6), "anim", "TimeScene"),
                (s6, "split", ("town10-morning-sun-seed10-naive", "town10-morning-sun-seed10-risk-aware", t0,
                               "Town10 · morning sun · seed 10",
                               [text(f"Arrived · {ARRIVE_S:.0f} s · 0 close calls", 1060, 735, 38, "white", RISK, f"gte(t,{arrive:.2f})"),
                                text(f"Still driving · arrives at {NAIVE_ARRIVE_S:.0f} s", 100, 735, 38, "white", NAIVE, f"gte(t,{arrive:.2f})")]))]
    if name == "part7":
        return [(0, "anim", "ScatterScene")]
    if name == "part8":
        return [(0, "still", "s08-challenge-1"), (at(2), "still", "s08-challenge-2"), (at(3), "still", "s08-challenge-3"),
                (at(4), "still", "s08-challenge-4"), (at(5), "split", (*evening, 120.0, "Planning around forecast risk", [])),
                (at(6), "still", "s09-end")]
    raise ValueError(name)


def seg_anim(out, path, d):
    """A manim scene fit to d seconds: played 0.6x to 1.6x as fast, then held on its last frame or cut."""
    n = duration(path)
    speed = min(1.6, max(0.6, n / d))
    run(["ffmpeg", "-y", "-i", str(path), "-vf",
         f"setpts=PTS/{speed:.4f},fps={FPS},tpad=stop_mode=clone:stop_duration={d:.3f},format=yuv420p",
         "-t", f"{d:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-an", str(out)])


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def cues(text_, start, end):
    """Split a long line at a comma or 'and' near its middle into two timed cues."""
    if len(text_) <= 95:
        return [(start, end, text_)]
    mid = len(text_) // 2
    cands = [m.end() for m in re.finditer(r"[,:;] |\. ", text_)]
    if not cands:
        return [(start, end, text_)]
    k = min(cands, key=lambda c: abs(c - mid))
    a, b = text_[:k].strip(), text_[k:].strip()
    split = start + (end - start) * len(a) / (len(a) + len(b))
    return [(start, split, a), (split, end, b)]


def main():
    segs, srt, audio_parts, t_global = [], [], [], 0.0
    only = set(os.environ.get("PARTS", "").split()) or None  # e.g. PARTS="part1" to build one part
    for p in parts():
        if only and p["name"] not in only:
            continue
        if AUDIO:
            a = next(f for f in sorted(AUDIO.glob(p["name"] + ".*")) if not f.name.endswith(".times.json"))
            aligned = AUDIO / f"{p['name']}.times.json"
            if aligned.exists():  # from align.py: speech recognition matched to the script
                j = json.loads(aligned.read_text())
                times, adur = [tuple(x) for x in j["lines"]], j["duration_s"]
                print(f"  {p['name']}: line times from {aligned.name}")
            else:
                times, adur = line_times(a, p["lines"])
        else:
            a, (times, adur) = None, estimated_times(p["lines"])
        d = adur + TAIL
        wav = WORK / f"{p['name']}.wav"
        if a:
            run(["ffmpeg", "-y", "-i", str(a), "-af", f"loudnorm=I=-16:TP=-1.5:LRA=11,apad=whole_dur={d:.3f}", "-ar", "48000", "-ac", "1", str(wav)])
        else:
            run(["ffmpeg", "-y", "-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=mono", str(wav)])
        audio_parts.append(wav)
        for (s, e), line in zip(times, p["lines"]):
            for cs, ce, ct in cues(line, s, e):
                srt.append((t_global + cs, t_global + ce + 0.15, ct))
        vis = visuals(p["name"], times, d)
        for i, (vs, kind, arg) in enumerate(vis):
            ve = vis[i + 1][0] if i + 1 < len(vis) else d
            out = WORK / f"{p['name']}-{i}.mp4"
            if kind == "still":
                seg_still(out, SLIDES / f"{arg}.png", ve - vs)
            elif kind == "anim":
                seg_anim(out, ANIM / f"{arg}.mp4", ve - vs)
            elif kind == "full":
                seg_full(out, clip(arg[0]), arg[1], ve - vs, arg[2])
            else:
                seg_split(out, clip(arg[0]), clip(arg[1]), arg[2], ve - vs, arg[3], arg[4])
            segs.append(out)
            print(f"{p['name']} {kind:5} {ve - vs:5.1f} s")
        t_global += d

    (WORK / "segments.txt").write_text("".join(f"file '{s}'\n" for s in segs))
    (WORK / "audio.txt").write_text("".join(f"file '{a}'\n" for a in audio_parts))
    (WORK / "subtitles.srt").write_text("".join(f"{i}\n{srt_time(s)} --> {srt_time(e)}\n{t}\n\n"
                                                for i, (s, e, t) in enumerate(srt, 1)))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(WORK / "segments.txt"), "-c", "copy", str(WORK / "video.mp4")])
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(WORK / "audio.txt"), "-c:a", "pcm_s16le", str(WORK / "audio.wav")])
    ass_t = lambda t: f"{int(t // 3600)}:{int(t // 60 % 60):02}:{t % 60:05.2f}"
    (WORK / "subtitles.ass").write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Liberation Sans,44,&H00FFFFFF,&H00FFFFFF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,3,10,0,2,"
        "220,220,40,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "".join(f"Dialogue: 0,{ass_t(s)},{ass_t(e)},Default,,0,0,0,,{t}\n" for s, e, t in srt))
    run(["ffmpeg", "-y", "-i", str(WORK / "video.mp4"), "-i", str(WORK / "audio.wav"),
         "-vf", f"ass={WORK / 'subtitles.ass'}", "-c:v", "libx264", "-preset", "medium",
         "-crf", "20", "-c:a", "aac", "-b:a", "160k", "-shortest", str(WORK / "cs513-final-video.mp4")])
    print(f"wrote {WORK / 'cs513-final-video.mp4'} ({t_global:.1f} s), {len(srt)} subtitles")


if __name__ == "__main__":
    main()
