import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.performance import Performance, load_performance


class PerformanceTest(unittest.TestCase):
    def test_indicator_settings_are_independent(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "performance.json"
            path.write_text('{"indicator_fps":24,"indicator_smoothing_ms":false}')
            self.assertEqual(load_performance(path), Performance(30, 10, 15, 24, 40))
            path.write_text('{"indicator_fps":0,"indicator_smoothing_ms":60}')
            self.assertEqual(load_performance(path), Performance(30, 10, 15, 30, 60))

    def test_partial_config_and_restart(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "performance.json"
            self.assertEqual(load_performance(path), Performance(30, 10, 15))
            path.write_text('{"active_fps": 20, "preview_fps": 12}')
            session = load_performance(path)
            path.write_text('{"paused_fps": 5, "active_fps": 0}')
            self.assertEqual(session, Performance(20, 10, 12))
            self.assertEqual(load_performance(path), Performance(30, 5, 15))
