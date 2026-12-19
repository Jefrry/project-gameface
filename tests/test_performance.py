import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.performance import Performance, load_performance


class PerformanceTest(unittest.TestCase):
    def test_partial_config_and_restart(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "performance.json"
            self.assertEqual(load_performance(path), Performance(30, 10, 15))
            path.write_text('{"active_fps": 20, "preview_fps": 12}')
            session = load_performance(path)
            path.write_text('{"paused_fps": 5, "active_fps": 0}')
            self.assertEqual(session, Performance(20, 10, 12))
            self.assertEqual(load_performance(path), Performance(30, 5, 15))
