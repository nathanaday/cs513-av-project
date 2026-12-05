import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pyotter import __main__ as cli
from pyotter.modules.driver import hood_video
from pyotter.modules.driver.hood_video import clear_frames, count_frames, ffmpeg_command, frame_path, video_path
from pyotter.modules.driver.tests.test_driver import telemetry

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def write_frames(folder: Path, count: int) -> None:
    """Numbered test-pattern PNGs, written by ffmpeg."""
    folder.mkdir(parents=True, exist_ok=True)
    pattern = folder / "%06d.png"
    subprocess.run([FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=20",
                    "-frames:v", str(count), "-start_number", "0", str(pattern)], check=True)


def probe(video: Path) -> dict:
    result = subprocess.run([FFPROBE, "-v", "error", "-count_frames", "-select_streams", "v:0",
                             "-show_entries", "stream=nb_read_frames,r_frame_rate", "-of", "json", str(video)],
                            check=True, capture_output=True, text=True)
    return json.loads(result.stdout)["streams"][0]


class Frames(unittest.TestCase):
    def test_frames_are_numbered_from_zero_and_the_video_sits_beside_their_folder(self):
        folder = Path("runs/town10-naive-hood")
        self.assertEqual(frame_path(folder, 0), folder / "000000.png")
        self.assertEqual(frame_path(folder, 1234), folder / "001234.png")
        self.assertEqual(video_path(folder), Path("runs/town10-naive-hood.mp4"))

    def test_clearing_removes_only_an_earlier_recordings_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run-hood"
            clear_frames(folder)
            self.assertTrue(folder.is_dir())
            for index in range(3):
                frame_path(folder, index).write_bytes(b"")
            (folder / "notes.png").write_bytes(b"")
            clear_frames(folder)
            self.assertEqual(count_frames(folder), 0)
            self.assertTrue((folder / "notes.png").exists())

    def test_frames_are_counted_up_to_the_first_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for index in (0, 1, 2, 4):
                frame_path(folder, index).write_bytes(b"")
            self.assertEqual(count_frames(folder), 3)


class Encoding(unittest.TestCase):
    def test_the_command_plays_one_frame_per_tick(self):
        command = ffmpeg_command(Path("f"), Path("f.mp4"), 1.0 / 0.05)
        self.assertEqual(command[command.index("-framerate") + 1], "20")
        self.assertEqual(command[command.index("-start_number") + 1], "0")
        self.assertEqual(command[command.index("-i") + 1], str(Path("f") / "%06d.png"))
        self.assertEqual(command[-1], "f.mp4")

    def test_without_ffmpeg_the_frames_are_kept_and_the_command_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run-hood"
            clear_frames(folder)
            frame_path(folder, 0).write_bytes(b"")
            lines = []
            with mock.patch.object(hood_video.shutil, "which", return_value=None):
                written = hood_video.encode(folder, video_path(folder), 20.0, lines.append)
            self.assertFalse(written)
            self.assertIn("ffmpeg -y", lines[0])
            self.assertIn("-framerate 20", lines[0])
            self.assertTrue(frame_path(folder, 0).exists())

    def test_an_empty_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                hood_video.encode(Path(tmp), Path(tmp) / "x.mp4", 20.0, print)

    @unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
    def test_ffmpeg_encodes_every_frame_in_real_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run-hood"
            write_frames(folder, 30)
            self.assertTrue(hood_video.encode(folder, video_path(folder), 20.0, lambda line: None))
            stream = probe(video_path(folder))
            self.assertEqual(stream["nb_read_frames"], "30")
            self.assertEqual(stream["r_frame_rate"], "20/1")
            self.assertFalse(folder.exists())

    @unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
    def test_frames_are_kept_when_asked_and_with_other_files_in_their_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run-hood"
            write_frames(folder, 5)
            self.assertTrue(hood_video.encode(folder, video_path(folder), 20.0, lambda line: None, keep_frames=True))
            self.assertEqual(count_frames(folder), 5)
            (folder / "notes.txt").write_text("mine")
            self.assertTrue(hood_video.encode(folder, video_path(folder), 20.0, lambda line: None))
            self.assertEqual([path.name for path in folder.iterdir()], ["notes.txt"])


class CommandLine(unittest.TestCase):
    def test_recording_is_off_unless_asked_for(self):
        parser = cli._parser()
        self.assertFalse(parser.parse_args(["drive", "a.json.gz"]).record)
        self.assertTrue(parser.parse_args(["drive", "a.json.gz", "--record"]).record)

    def test_the_recording_goes_beside_the_telemetry(self):
        default = cli._telemetry_path(Path("runs/town10.json.gz"), None)
        self.assertEqual(default, Path("runs/town10-telemetry.json.gz"))
        self.assertEqual(cli._recording_folder(default), Path("runs/town10-hood"))
        into_folder = cli._telemetry_path(Path("runs/town10.json.gz"), Path("out"))
        self.assertEqual(cli._recording_folder(into_folder), Path("out/town10-hood"))
        named = cli._telemetry_path(Path("runs/town10.json.gz"), Path("out/first.json.gz"))
        self.assertEqual(cli._recording_folder(named), Path("out/first-hood"))

    @unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
    def test_video_takes_the_drives_arguments_and_its_tick(self):
        with tempfile.TemporaryDirectory() as tmp:
            scenario = Path(tmp) / "town10.json.gz"
            telemetry(samples=12).save(Path(tmp) / "town10-telemetry.json.gz")
            write_frames(Path(tmp) / "town10-hood", 12)
            with contextlib.redirect_stdout(io.StringIO()):
                status = cli.main(["video", str(scenario)])
            self.assertEqual(status, 0)
            stream = probe(Path(tmp) / "town10-hood.mp4")
            self.assertEqual(stream["nb_read_frames"], "12")
            self.assertEqual(stream["r_frame_rate"], "20/1")


if __name__ == "__main__":
    unittest.main()
