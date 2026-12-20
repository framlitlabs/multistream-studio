import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from multistream import utils


class ConfigTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        data = patch.object(utils, "get_app_data_dir", return_value=directory.name)
        data.start()
        self.addCleanup(data.stop)

    def test_first_run_and_invalid_json(self):
        self.assertEqual(utils.load_streams_config(), {})
        (self.root / utils.CONFIG_FILENAME).write_text("{", encoding="utf-8")
        with self.assertLogs(utils.logger, level="WARNING"):
            self.assertEqual(utils.load_streams_config(), {})

    def test_legacy_profile_round_trip(self):
        self.assertTrue(utils.save_streams_config([
            {"title": "Café", "output_fps": "30", "output_resolution": "720p"}, None,
        ]))
        self.assertEqual(utils.load_streams_config(), {"streams": [
            {"title": "Café", "output_fps": "30 fps", "output_resolution": "720p (1280x720)"}
        ]})

    def test_failed_write_keeps_last_good_settings(self):
        self.assertTrue(utils.save_app_settings({"theme_mode": "Light"}))
        with self.assertLogs(utils.logger, level="ERROR"):
            self.assertFalse(utils.save_app_settings({"bad": object()}))
        settings = utils.load_app_settings()
        self.assertEqual(settings["theme_mode"], "Light")
        self.assertIn("default_loop", settings)
        self.assertEqual(list(self.root.glob(".tmp_*")), [])

    def test_resource_path_is_independent_of_working_directory(self):
        icon = Path(__file__).resolve().parents[1] / "assets" / "app.ico"
        with patch.object(os, "getcwd", return_value=str(self.root)):
            self.assertEqual(Path(utils.get_resource_path("assets/app.ico")), icon)
        self.assertTrue(icon.is_file())

    def test_packaged_ffmpeg_is_required_even_if_on_path(self):
        with patch.object(sys, "_MEIPASS", str(self.root), create=True):
            with self.assertRaises(FileNotFoundError):
                utils.get_ffmpeg_path()
            binary = self.root / "bin" / "ffmpeg.exe"
            binary.parent.mkdir()
            binary.touch()
            self.assertEqual(Path(utils.get_ffmpeg_path()), binary)
