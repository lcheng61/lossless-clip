import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction

import clip


def fixture(path, rate=30, pattern="testsrc", gop=30):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"{pattern}=size=320x180:rate={rate}:duration=4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", str(gop),
                    "-sc_threshold", "0", str(path)], check=True)


class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "test file.mp4"
        self.cuts = self.root / "cuts.json"
        self.out = self.root / "out.mp4"
        self.cuts.write_text(json.dumps({"keep": [
            {"start": 0, "end": 1.5}, {"start": 1.9, "end": 2},
            {"start": 3.2, "end": 4}]}))

    def export(self, out, *args):
        return subprocess.run([sys.executable, clip.__file__, self.source,
                               self.cuts, "--out", out, *args],
                              env=dict(os.environ, TMPDIR=str(self.root)),
                              capture_output=True, text=True)

    def test_export(self):
        fixture(self.source)
        self.assertEqual(clip.probe_video(self.source), ([0, 1, 2, 3], 30))
        result = self.export(self.out, "--keep-segments")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(list(self.root.glob("lossless_clip_*")))
        self.assertEqual(len(list((self.root / "out_segments").glob("*.mp4"))), 2)
        events = self.out.with_suffix(".edl").read_text().splitlines()[3:]
        self.assertEqual(len(events), 2)
        self.assertEqual(events[-1].split()[-4:], [
            "00:00:03:00", "00:00:04:00", "00:00:02:00", "00:00:03:00"])
        def frames(path):
            result = subprocess.run([
                "ffmpeg", "-v", "error", "-xerror", "-i", path,
                "-an", "-f", "framemd5", "-"], check=True, capture_output=True)
            self.assertFalse(result.stderr, result.stderr)
            return [line.split(b",")[-1] for line in result.stdout.splitlines()
                    if not line.startswith(b"#")]

        original = frames(self.source)
        self.assertEqual(frames(self.out), original[:60] + original[90:])

    def test_audio_and_cleanup(self):
        video = self.root / "silent.mp4"
        fixture(video)
        subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-f", "lavfi",
                        "-i", "sine=frequency=440:duration=4", "-c:v", "copy",
                        "-c:a", "aac", self.source], check=True)
        result = self.export(self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        streams = subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_name",
            "-of", "csv=p=0", self.out]).decode().splitlines()
        self.assertEqual(streams, ["h264", "aac"])
        self.assertNotEqual(self.export(self.root / "out.invalid", "--keep-segments").returncode, 0)
        self.assertFalse(list(self.root.glob("lossless_clip_*")))

    def test_smart(self):
        for codec, rate in [('libx264', '30'), ('libx265', '30000/1001')]:
            with self.subTest(codec=codec):
                subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i',
                                f'testsrc2=size=160x90:duration=4:rate={rate}',
                                '-f', 'lavfi', '-i', 'sine=frequency=880:duration=4',
                                '-c:a', 'aac', '-c:v', codec, '-g', '30',
                                *(['-x265-params', 'open-gop=0:log-level=error']
                                  if codec == 'libx265' else []), self.source], check=True)
                self.cuts.write_text(json.dumps({'export_mode': 'smart', 'keep': [
                    {'start': .2, 'end': 2.6}, {'start': 3.1, 'end': 3.7}]}))
                result = self.export(self.out)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('90 frames, 30 copied', result.stdout)

                def pixels(path):
                    raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-xerror',
                        '-i', path, '-map', '0:v', '-fps_mode', 'passthrough',
                        '-pix_fmt', 'yuv420p', '-f', 'rawvideo', '-'])
                    size = 160*90*3//2
                    return [raw[i:i+size] for i in range(0, len(raw), size)]

                original, output = pixels(self.source), pixels(self.out)
                self.assertEqual(len(output), 90)
                self.assertTrue(output[24:54] == original[30:60])
                for i, source_index in enumerate([*range(6, 78), *range(93, 111)]):
                    error = sum(abs(a-b) for a, b in zip(output[i], original[source_index]))
                    self.assertLess(error/len(output[i]), 5, (i, source_index))
                streams = json.loads(subprocess.check_output(['ffprobe', '-v', 'error',
                    '-show_streams', '-of', 'json', self.out]))['streams']
                self.assertEqual(streams[1]['codec_name'], 'aac')
                self.assertLess(abs(float(streams[0]['duration']) - float(streams[1]['duration'])), .01)
                self.assertAlmostEqual(float(streams[1]['start_time']), 0, places=3)

    def test_smart_single_frame_and_failure(self):
        fixture(self.source)
        self.cuts.write_text('{"keep":[{"start":0.2,"end":0.23333333}]}')
        result = self.export(self.out, '--smart-cut')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('1 frames, 0 copied', result.stdout)
        previous = self.out.read_bytes()
        self.cuts.write_text('{"keep":[{"start":0.2,"end":20}]}')
        self.assertNotEqual(self.export(self.out, '--smart-cut').returncode, 0)
        self.assertEqual(previous, self.out.read_bytes())

    def test_bad_ranges(self):
        self.source.touch()
        for ranges in ([], [{"start": 2, "end": 1}], [{"start": -1, "end": 2}]):
            self.cuts.write_text(json.dumps({"keep": ranges}))
            result = self.export(self.out)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ERROR:", result.stderr)
            self.assertFalse(self.out.exists())

    def test_protection(self):
        self.source.write_bytes(b"original")
        alias = self.root / "alias.mp4"
        alias.symlink_to(self.source)
        hard = self.root / "hard.mp4"
        os.link(self.source, hard)
        for target in (self.source, alias, hard, self.cuts):
            self.assertIn("Refusing to overwrite", self.export(target).stderr)
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_rates(self):
        for rate in (24, 25, 30, 60, Fraction(30000, 1001), Fraction(24000, 1001)):
            source = self.root / f"{float(rate)}.mp4"
            fixture(source, rate)
            _, fps = clip.probe_video(source)
            self.assertEqual(fps, rate)
            path = clip.write_edl(self.out, [(0.5, 1)], fps)
            self.assertEqual(path.read_text().splitlines()[3].split()[4],
                             f"00:00:00:{round(rate / 2):02d}")
