# 録音ガイド（Tomo用）

ビデオは「Tomoのボイスオーバー＋スライド/アニメ/CARLA実走行映像＋字幕」を `assemble.py` が自動で組み立てる。
Tomoがやることは **8個の音声ファイルを録るだけ**。字幕のタイミングもスライドの切り替えも、録音の「間」から自動で合わせる。

## 1. 何を読むか

- 原稿は [narration.md](narration.md)。`## part1` 〜 `## part8` の下の **1行 = 字幕1枚**。
- 見出し行（`## part…`）や `[ ]` の中は読まない。
- 1パート = 1ファイル。ファイル名は `part1` 〜 `part8`（拡張子は何でもOK: `.m4a` `.wav` `.mp3` …）。
- 置き場所: `use-pyotter/analysis/video/recordings/`（gitには入らない）。

| ファイル | 内容 | 行数 | 目安 |
|---|---|---|---|
| part1 | Motivation（冒頭の2台比較映像） | 9 | 0:55 |
| part2 | Problem definition（問題設定・STL・なぜSTLか） | 13 | 2:10 |
| part3 | 新規性・Pipeline・予報とシード | 7 | 0:50 |
| part4 | Planner（2つのドライバー・コスト式・Dijkstra） | 10 | 1:25 |
| part5 | Evaluation | 4 | 0:40 |
| part6 | Results（全312走行の早送り・ニアミス・ロバストネス・時間） | 9 | 1:45 |
| part7 | Did the planner predict the risk? | 5 | 0:45 |
| part8 | Challenges, limitations, conclusion | 7 | 1:10 |

合計 約1400語。目安合計は約10分（ルーブリックは10分のトーク）。

## 2. 読み方のルール

1. 原稿どおりに、普通の速さで読む。行と行の間は少し（0.5〜1秒）あける。
2. 字幕の区切りは音声認識（Whisper）が原稿と照合して決めるので、行の途中で息つぎしても大丈夫。
3. 読み間違えたら、そのパートを最初から録り直すのが一番楽（パートは最長でも2分強）。
4. 1分間に約140語が目安。全部で10分を少し超えるくらいなら問題ない。10:30を大きく超えたら、少しだけ速く読む。

## 3. 録音環境

- スマホのボイスメモで十分。静かな部屋で、口から20〜30cm。
- エアコン・換気扇は止める（行間の無音が区切りの補正に使われる）。
- 8ファイルとも同じ場所・同じ距離で録ると音量がそろう。

## 4. 組み立て（録音後）

```bash
cd use-pyotter/analysis/video   # from the repo root
# 1) 各行の時刻を音声認識で測る（このマシン上で動く。1パート十数秒）
uv run --with faster-whisper python align.py recordings
# 2) 組み立て（数分）
python3 assemble.py out assets/slides assets/clips assets/anim recordings
```

- 1) で各行の開始・終了時刻が表示される。`recordings/partN.times.json` に保存され、2) がそれを使う。
- 「no words recognized for lines …」と出た行は、文字数から推定した時刻になる。再生して確認する。
- 出力: `out/cs513-final-video.mp4`（字幕焼き込み済み、音量はパート間でそろえる）、`out/subtitles.srt`
- 1パートだけ確認したいとき: `PARTS=part1 python3 assemble.py out-part1 assets/slides assets/clips assets/anim recordings`
- 1パートだけ録り直したら、そのパートで 1) を再実行（`... align.py recordings part3`）してから 2)。
- 音声なし（`recordings` を省略）だと、語数から推定したタイミングの無音プレビューができる。

## 5. スライドやアニメを直したいとき

| 直したいもの | 編集するファイル | 再生成 |
|---|---|---|
| 原稿・字幕 | narration.md | assemble.py を再実行するだけ（行数を変えたら assemble.py の `visuals()` の行番号も確認） |
| 静止スライド | build_slides.py | `python3 build_slides.py assets/slides assets/inputs/issue29 assets/inputs/route-cards` |
| アニメ（manim） | scenes.py | Docker manim で再レンダー → `assets/anim/` にコピー |
| どの行で何を映すか | assemble.py の `visuals()` | assemble.py を再実行 |

`visuals()` の `at(i)` = 「そのパートの i 行目（0始まり）を読み始める少し前」に切り替え。
