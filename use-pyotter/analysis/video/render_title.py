"""The title slide: project name, team and roles, and the code and data links with QR codes.

    uv run --no-project --python 3.12 --with skia-python --with segno python render_title.py

Reads `title-content/` (members, links, mascot, logos) and the team line of the root README for full
names. Writes `feedback/title.png` at 3840x2160 and a 5 s `feedback/title.mp4`. The QR codes are drawn
here at error-correction level H, so the logo on top still leaves them readable.
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

import segno
import skia

from intro import gfx
from intro.gfx import BG, FG, GRID, MUTED, ORANGE

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "title-content"
README = ROOT.parents[2] / "README.md"
SCALE = 2
WIDTH, HEIGHT = 1920, 1080
QR_SIZE = 214.0
LOGO_SHARE = 0.24


def team(members):
    """Pair each member's role with the full name the README's team line gives."""
    line = next(row for row in README.read_text().splitlines() if row.startswith("Team:"))
    names = [name.strip() for name in line.removeprefix("Team:").split(",")]
    roles = {}
    for member in members:
        first = member["name"].split()[0]
        full = next(name for name in names if name.split()[0].startswith(first))
        roles.setdefault(member["role"], []).append(full)
    return roles


def image(path):
    return skia.Image.MakeFromEncoded(skia.Data.MakeFromFileName(str(path)))


def svg(path):
    return skia.SVGDOM.MakeFromStream(skia.Stream.MakeFromFile(str(path)))


def draw_logo(canvas, logo, x, y, size):
    if isinstance(logo, skia.Image):
        rect = skia.Rect.MakeXYWH(x, y, size, size)
        canvas.drawImageRect(logo, rect, skia.SamplingOptions(skia.CubicResampler.Mitchell()))
        return
    logo.setContainerSize(skia.Size(size, size))
    canvas.save()
    canvas.translate(x, y)
    logo.render(canvas)
    canvas.restore()


def draw_qr(canvas, url, logo, x, y, size):
    """A white card holding the QR code, with the logo on a white disc in the middle."""
    code = segno.make_qr(url, error="h")
    matrix = list(code.matrix)
    modules = len(matrix)
    border = 3
    step = size / (modules + 2 * border)
    gfx.rounded_rect(canvas, x, y, size, size, 14, gfx.fill((255, 255, 255)))
    ink = gfx.fill(BG)
    for row, cells in enumerate(matrix):
        for column, dark in enumerate(cells):
            if dark:
                canvas.drawRect(skia.Rect.MakeXYWH(x + (border + column) * step, y + (border + row) * step,
                                                   step + 0.02, step + 0.02), ink)
    disc = size * LOGO_SHARE
    canvas.drawCircle(x + size / 2, y + size / 2, disc * 0.62, gfx.fill((255, 255, 255)))
    draw_logo(canvas, logo, x + size / 2 - disc / 2, y + size / 2 - disc / 2, disc)


def draw_link(canvas, heading, url, logo, x, y):
    draw_qr(canvas, url, logo, x, y, QR_SIZE)
    left = x + QR_SIZE + 36
    gfx.label(canvas, heading, left, y + 70, 17)
    shown = re.sub(r"^https?://", "", url)
    host, _, path = shown.partition("/")
    gfx.text(canvas, host + "/", left, y + 118, 30, MUTED, "medium")
    gfx.text(canvas, path, left, y + 158, 30, FG, "demi")


def draw(canvas, project, roles, mascot, github, hugging_face):
    canvas.clear(gfx.color(BG))
    canvas.drawCircle(1500, 140, 900, gfx.radial((1500, 140), 900, [((44, 60, 92), 0.55), (BG, 0.0)]))

    gfx.label(canvas, "CSCI 513 · University of Southern California", 96, 132, 18)
    name = project["name"].split(" (")[0]
    lines = ["Optimizing Travel Through", "Environmental Risk"]
    assert " ".join(lines) == name
    for row, line in enumerate(lines):
        gfx.text(canvas, line, 96, 238 + row * 98, 86, FG, "bold")
    gfx.chip(canvas, "OTTER", 96, 400, 30, ORANGE, (52, 38, 32), weight="bold", edge=ORANGE)
    gfx.text(canvas, "Risk-budgeted route planning and adaptive behavior", 254, 412, 28, MUTED)
    gfx.text(canvas, "for autonomous driving", 254, 448, 28, MUTED)

    card = skia.Rect.MakeXYWH(1352, 96, 472, 382)
    crop = skia.Rect.MakeXYWH(425, 400, 1640, 1327)
    canvas.save()
    canvas.clipRRect(skia.RRect.MakeRectXY(card, 28, 28), True)
    canvas.drawImageRect(mascot, crop, card, skia.SamplingOptions(skia.CubicResampler.Mitchell()))
    canvas.restore()

    canvas.drawLine(96, 518, 1824, 518, gfx.stroke(GRID, 2))
    gfx.label(canvas, "Team", 96, 570, 17)
    column = (1824 - 96) / len(roles)
    for index, (role, names) in enumerate(roles.items()):
        x = 96 + index * column
        gfx.text(canvas, role, x, 626, 26, ORANGE, "demi")
        for row, member in enumerate(names):
            gfx.text(canvas, member, x, 678 + row * 48, 36, FG, "medium")

    canvas.drawLine(96, 784, 1824, 784, gfx.stroke(GRID, 2))
    draw_link(canvas, "Code", project["github"], github, 96, 810)
    draw_link(canvas, "All 312 runs", project["huggingface"], hugging_face, 1010, 810)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seconds", type=float, default=5.0)
    parser.add_argument("--folder", type=Path, default=ROOT / "feedback")
    arguments = parser.parse_args()

    project = json.loads((CONTENT / "project.json").read_text())["project"]
    roles = team(json.loads((CONTENT / "members.json").read_text())["members"])
    surface = skia.Surface(WIDTH * SCALE, HEIGHT * SCALE)
    with surface as canvas:
        canvas.scale(SCALE, SCALE)
        draw(canvas, project, roles, image(CONTENT / project["logo"]),
             image(CONTENT / "1280px-Octicons-mark-github.svg.png"), svg(CONTENT / "hugging-face.svg"))
    arguments.folder.mkdir(parents=True, exist_ok=True)
    still = arguments.folder / "title.png"
    surface.makeImageSnapshot().save(str(still), skia.kPNG)
    video = arguments.folder / "title.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(still), "-t", str(arguments.seconds),
                    "-r", "30", "-vf", "scale=1920:1080:flags=lanczos,format=yuv420p", "-c:v", "libx264",
                    "-crf", "16", "-tune", "stillimage", str(video)], check=True)
    print(f"wrote {still}\nwrote {video}")


if __name__ == "__main__":
    main()
