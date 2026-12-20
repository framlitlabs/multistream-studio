import io
from types import SimpleNamespace
import unittest

from multistream.stream_engine import StreamWorker, format_uptime, sanitize_video_bitrate


def worker(**settings):
    return StreamWorker(
        stream_id="test",
        video_path="test video.mp4",
        rtmp_url="rtmp://example.invalid/live/",
        stream_key="/sample-key",
        **settings,
    )


class CommandTests(unittest.TestCase):
    def test_loop_and_direct_copy(self):
        self.assertEqual(
            worker().build_command("ffmpeg"),
            [
                "ffmpeg", "-re", "-stream_loop", "-1", "-i", "test video.mp4",
                "-c", "copy", "-f", "flv", "rtmp://example.invalid/live/sample-key",
            ],
        )

    def test_single_play_with_gain_preserves_video(self):
        args = worker(loop=False, audio_gain_db=-3).build_command("ffmpeg")
        self.assertNotIn("-stream_loop", args)
        self.assertEqual(args[args.index("-c:v") + 1], "copy")
        self.assertEqual(args[args.index("-c:a") + 1], "aac")
        self.assertIn("volume=-3dB", args)

    def test_custom_output_triggers_transcoding(self):
        args = worker(
            stream_output_fps="30 fps",
            stream_output_resolution="720p (1280x720)",
            video_bitrate="3500k",
        ).build_command("ffmpeg")
        self.assertIn("fps=30,scale=1280:720,setsar=1", args)
        self.assertIn("libx264", args)
        self.assertEqual(args[args.index("-bufsize") + 1], "7000k")

    def test_bitrate_limits_and_fallback(self):
        self.assertEqual(sanitize_video_bitrate("1200"), "2500k")
        self.assertEqual(sanitize_video_bitrate(" 5000K "), "5000k")
        self.assertEqual(sanitize_video_bitrate("invalid"), "6000k")

    def test_uptime_handles_long_broadcasts(self):
        self.assertEqual(format_uptime(90061.9), "25:01:01")
        self.assertEqual(format_uptime(-1), "00:00:00")

    def test_ffmpeg_errors_do_not_retain_keys_or_destinations(self):
        stream = worker()
        errors = io.StringIO(
            "Failed rtmps://example.invalid/live/sample-key?token=private\n"
            "Rejected sample-key on rtmp://example.invalid/live\n"
        )
        stream._drain_stderr(SimpleNamespace(stderr=errors))
        self.assertEqual(list(stream._stderr_tail), [
            "Failed [redacted destination]",
            "Rejected [redacted key] on [redacted destination]",
        ])
