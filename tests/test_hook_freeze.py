"""Focused offline regression for short Hook freezing (no paid services)."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from pipeline.rendering import _extend_hook_last_frame


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),
                     'Requires FFmpeg and FFprobe')
class HookFreezeTests(unittest.TestCase):
    def test_short_hook_freezes_last_frame_and_keeps_original(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / 'hook.mp4'
            extended = folder / 'hook-extended.mp4'
            subprocess.run(
                ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                 '-f', 'lavfi', '-i',
                 'testsrc2=size=1920x1080:rate=24:duration=0.75',
                 '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
                 str(original)],
                check=True, capture_output=True, timeout=120,
            )
            original_digest = hashlib.sha256(original.read_bytes()).hexdigest()
            self.assertEqual(_extend_hook_last_frame(original, extended, 90), extended)
            self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(),
                             original_digest)
            info = json.loads(subprocess.run(
                ['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                 '-of', 'json', str(extended)],
                check=True, capture_output=True, text=True, timeout=120,
            ).stdout)
            video = [stream for stream in info['streams']
                     if stream['codec_type'] == 'video']
            self.assertEqual(len(video), 1)
            self.assertEqual(int(video[0]['nb_frames']), 92)
            self.assertGreaterEqual(float(info['format']['duration']), 3)
            self.assertFalse(any(stream['codec_type'] == 'audio'
                                 for stream in info['streams']))

            # Compare two well-after-end decoded frames, not just metadata.
            pixels = subprocess.run(
                ['ffmpeg', '-v', 'error', '-i', str(extended), '-vf',
                 "select='eq(n,70)+eq(n,85)',scale=64:36,format=rgb24",
                 '-fps_mode', 'vfr', '-f', 'rawvideo', '-'],
                check=True, capture_output=True, timeout=120,
            ).stdout
            frame_bytes = 64 * 36 * 3
            self.assertEqual(len(pixels), frame_bytes * 2)
            diffs = [abs(a - b) for a, b in zip(pixels[:frame_bytes], pixels[frame_bytes:])]
            self.assertLessEqual(max(diffs), 3)
            self.assertLess(sum(diffs) / len(diffs), 0.5)


if __name__ == '__main__':
    unittest.main()
