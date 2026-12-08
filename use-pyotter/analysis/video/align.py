"""Time each narration line in a recording, from speech recognition matched against the script.

    uv run --with faster-whisper python align.py RECORDINGS_DIR [PART ...]

For every partN.* in RECORDINGS_DIR (or only the parts named), writes partN.times.json beside it:
{"lines": [[start_s, end_s], ...], "duration_s": ...}. assemble.py uses these when present.

How: Whisper (run locally, small.en) gives each spoken word a time. The words are matched to the
script's words in order, which anchors each line by its first and last matched word. The boundary
between two lines is then put in the longest pause between those anchors, so a missed or misheard
word near a boundary does not move it.
"""
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

HERE = Path(__file__).resolve().parent
REC = Path(sys.argv[1])
ONLY = set(sys.argv[2:])
RATE = 16000


def script_parts():
    out, cur = {}, None
    for line in (HERE / "narration.md").read_text().splitlines():
        if line.startswith("## part"):
            cur = line.split()[1]
            out[cur] = []
        elif cur and line.strip():
            out[cur].append(line.strip())
    return out


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower().replace("’", "'").replace("'", ""))


def load(path):
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(RATE), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(pcm, np.int16).astype(np.float32) / 32768


def pauses(path, total):
    """Silent stretches (start, end), touching ones merged, speech bursts under 0.2 s (clicks) counted as silence."""
    r = subprocess.run(["ffmpeg", "-i", str(path), "-af", "silencedetect=noise=-35dB:d=0.2", "-f", "null", "-"],
                       capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    sil = sorted(zip(starts, ends + [total] * (len(starts) - len(ends))))
    merged = []
    for s, e in sil:
        if merged and s - merged[-1][1] < 0.2:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [tuple(x) for x in merged]


def align(lines, words, sil, total):
    script = [(t, i) for i, line in enumerate(lines) for t in tokens(line)]
    heard = [(t, w.start, w.end) for w in words for t in tokens(w.word)]
    sm = difflib.SequenceMatcher(a=[t for t, _ in script], b=[t for t, _, _ in heard], autojunk=False)
    first, last = [None] * len(lines), [None] * len(lines)
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            i = script[a + k][1]
            _, ws, we = heard[b + k]
            first[i] = ws if first[i] is None else min(first[i], ws)
            last[i] = we if last[i] is None else max(last[i], we)
    known = [i for i in range(len(lines)) if first[i] is not None]
    missing = [i for i in range(len(lines)) if first[i] is None]
    if missing:
        print(f"    no words recognized for lines {missing}; timing them by length")
    speech0 = next((e for s, e in sil if s < 0.05), 0.0)
    speech1 = next((s for s, e in sil if e > total - 0.05), total)
    # Lines with no recognized word: share the time between their neighbours by length.
    for i in missing:
        lo = last[i - 1] if i > 0 and last[i - 1] is not None else speech0
        j = next((k for k in range(i + 1, len(lines)) if first[k] is not None), None)
        hi = first[j] if j is not None else speech1
        run = list(range(i, j if j is not None else len(lines)))
        chars = [len(lines[k]) for k in run]
        t = lo
        for k, c in zip(run, chars):
            d = (hi - lo) * c / sum(chars)
            if first[k] is None:
                first[k], last[k] = t, t + d
            t += d
    bounds = []
    for i in range(len(lines) - 1):
        a, b = last[i], first[i + 1]
        lo, hi = min(a, b) - 0.3, max(a, b) + 0.3
        inside = [(min(e, hi) - max(s, lo), s, e) for s, e in sil if e > lo and s < hi]
        if inside:
            _, s, e = max(inside)
            bounds.append((s, e))
        else:
            mid = (a + b) / 2
            bounds.append((mid, mid))
    # The first line starts where speech starts near its first word; the last ends where speech stops.
    start = max([e for s, e in sil if e <= first[0] + 0.3] or [speech0])
    end = min([s for s, e in sil if s >= last[-1] - 0.3] or [speech1])
    edges = [start] + [x for b in bounds for x in b] + [end]
    return [(round(edges[2 * i], 3), round(edges[2 * i + 1], 3)) for i in range(len(lines))]


def main():
    model = WhisperModel("small.en", device="cpu", compute_type="int8")
    for name, lines in script_parts().items():
        if ONLY and name not in ONLY:
            continue
        audio = next((p for p in sorted(REC.glob(name + ".*")) if not p.name.endswith(".times.json")), None)
        if audio is None:
            continue
        samples = load(audio)
        total = len(samples) / RATE
        segs, _ = model.transcribe(samples, word_timestamps=True, initial_prompt=" ".join(lines))
        words = [w for s in segs for w in s.words]
        times = align(lines, words, pauses(audio, total), total)
        (REC / f"{name}.times.json").write_text(json.dumps({"lines": times, "duration_s": total}, indent=1))
        print(f"{name}: {len(words)} words heard, {len(lines)} lines timed")
        for (s, e), line in zip(times, lines):
            print(f"    {s:6.2f}–{e:6.2f}  {line[:70]}")


if __name__ == "__main__":
    main()
