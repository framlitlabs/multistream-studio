"""Exercise a fresh desktop profile without opening media or connecting to RTMP."""

import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from multistream import utils


@unittest.skipUnless(sys.platform == "win32", "Windows desktop required")
class DesktopTests(unittest.TestCase):
    def test_first_run_and_navigation(self):
        from multistream.app import MultiStreamApp

        with TemporaryDirectory() as root, patch.object(utils, "get_app_data_dir", return_value=root):
            app = MultiStreamApp()
            errors = []
            app.report_callback_exception = lambda kind, exc, tb: errors.append(str(exc))
            try:
                app.withdraw()
                self.assertEqual(len(app.cards), 2)
                for view in ("multiview", "audio_mixer", "profiles", "settings", "dashboard"):
                    app._switch_main_view(view)
                    app.update()
                    self.assertEqual(app._active_nav, view)
                self.assertFalse(errors)
                self.assertEqual(app.stream_manager.active_count(), 0)
            finally:
                app.on_close()
            streams = utils.load_streams_config()["streams"]
            self.assertEqual([item["stream_key"] for item in streams], ["", ""])
