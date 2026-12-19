import threading
import unittest
from unittest.mock import patch, Mock

import numpy as np

from src.camera_manager import Frame, ThreadCameras
from src.pipeline import Pipeline
from src.detectors import FaceMesh
from src.controllers import Keybinder


class PipelineTest(unittest.TestCase):
    def setUp(self):
        for name in ("CameraManager", "MouseController", "FaceMesh", "Keybinder"):
            patcher = patch("src.pipeline." + name)
            mock = patcher.start()
            self.addCleanup(patcher.stop)
            setattr(self, name, mock.return_value)
        self.FaceMesh.consume_result.return_value = False
        self.image = np.zeros((2, 2, 3), np.uint8)

    def test_rates_and_stalled_camera(self):
        for fps in (15, 30, 60):
            for active, limit in ((True, 30), (False, 10)):
                with self.subTest(fps=fps, active=active):
                    pipeline = Pipeline()
                    self.MouseController.is_active.get.return_value = active
                    detect = self.FaceMesh.detect_frame
                    detect.reset_mock()
                    for tick in range(600):
                        if tick % (600 // fps) == 0:
                            self.CameraManager.latest_frame.return_value = Frame(tick, 1, self.image)
                        pipeline.pipeline_tick(tick / 600)
                    self.assertEqual(detect.call_count, min(fps, limit))
                    pipeline.pipeline_tick(2)
                    count = detect.call_count
                    pipeline.pipeline_tick(3)
                    self.assertEqual(detect.call_count, count)

    def test_latest_frame_and_result_without_next_capture(self):
        pipeline = Pipeline()
        for i in range(5):
            self.CameraManager.latest_frame.return_value = Frame(i, 1, self.image + i)
            pipeline.pipeline_tick(i / 100)
        self.assertEqual(self.FaceMesh.detect_frame.call_count, 2)
        np.testing.assert_equal(self.FaceMesh.detect_frame.call_args.args[0], self.image + 4)
        self.FaceMesh.consume_result.side_effect = [True, False]
        pipeline.pipeline_tick(.041)
        pipeline.pipeline_tick(.042)
        self.Keybinder.act.assert_called_once()
        self.MouseController.act.assert_called_once()

    def test_limit_changes_without_resending_last_frame(self):
        pipeline = Pipeline()
        for i, (at, active, expected) in enumerate([
                (0, False, 1), (.05, False, 1), (.06, True, 2),
                (.094, True, 3), (.14, False, 3), (.194, False, 4)]):
            self.MouseController.is_active.get.return_value = active
            self.CameraManager.latest_frame.return_value = Frame(i, 1, self.image)
            pipeline.pipeline_tick(at)
            self.assertEqual(self.FaceMesh.detect_frame.call_count, expected)
        pipeline.pipeline_tick(5)
        self.assertEqual(self.FaceMesh.detect_frame.call_count, 4)


class ResultTest(unittest.TestCase):
    def setUp(self):
        self.mesh = object.__new__(FaceMesh)
        self.mesh.__init__()
        self.mesh.calc_track_loc = Mock(return_value=(10, 10))
        config = patch("src.detectors.facemesh.ConfigManager")
        config.start().return_value.config = {"shape_smooth": 10, "use_transformation_matrix": False}
        self.addCleanup(config.stop)
        self.mesh.calc_smooth_kernel()

    def publish(self, timestamp, score):
        result = Mock(face_landmarks=[[1]], face_blendshapes=[[Mock(score=score)]])
        self.mesh.mp_callback(result, None, timestamp)

    def test_camera_switch_discards_queued_and_late_results(self):
        self.mesh.latest_time_ms = 25
        self.publish(20, .9)
        self.mesh.reset_stream()
        self.publish(25, .8)
        self.assertFalse(self.mesh.consume_result())
        self.publish(50, .1)
        self.assertTrue(self.mesh.consume_result())
        self.assertEqual(self.mesh.get_blendshapes()[0], .1)
        self.publish(50, .2)
        self.assertFalse(self.mesh.consume_result())

    def test_same_smoothing_over_same_elapsed_time(self):
        def step(times):
            self.mesh.reset_stream()
            self.publish(1, 0.)
            self.mesh.consume_result()
            for timestamp in times:
                self.publish(timestamp, 1.)
                self.mesh.consume_result()
            return self.mesh.get_blendshapes()[0]

        self.assertAlmostEqual(step([34, 68, 101]), step([101]))
        self.assertLess(step([34]), step([101]))


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.keys = object.__new__(Keybinder)
        self.keys.__init__()
        for name in ("MouseController", "ConfigManager", "pydirectinput", "time"):
            patcher = patch("src.controllers.keybinder." + name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.config = self.ConfigManager.return_value
        self.config.keyboard_bindings = {}
        self.config.mouse_bindings = {}
        self.config.config = {"hold_trigger_ms": 500}
        self.mouse = self.MouseController.return_value
        self.mouse.is_active.get.return_value = True
        self.keys.get_curr_monitor = Mock(return_value=0)
        self.keys.init_states()

    def test_held_pause_gesture_only_toggles_on_new_edge(self):
        from src.shape_list import blendshape_indices
        self.config.mouse_bindings = {"browInnerUp": ["mouse", "pause", .5, "single"]}
        for active in (False, True):
            self.mouse.is_active.get.return_value = active
            self.mouse.toggle_active.reset_mock()
            for score in (0., .9, .9, .9):
                self.keys.act({blendshape_indices["browInnerUp"]: score})
                if score:
                    self.mouse.is_active.get.return_value = not active
            self.mouse.toggle_active.assert_called_once()

    def test_timers_run_between_results_and_stop_on_release(self):
        self.config.keyboard_bindings = {"browInnerUp": ["keyboard", "e", .5, "single", False, 100]}
        self.config.mouse_bindings = {"Mouth left": ["mouse", "left", .5, "single"]}
        self.time.perf_counter.return_value = 1.
        self.keys.act(np.ones(52))
        for now in (1., 1.05, 1.101, 1.51):
            self.time.perf_counter.return_value = now
            self.keys.tick_timers()
        self.keys.act(np.zeros(52))
        self.time.perf_counter.return_value = 2.
        self.keys.tick_timers()
        self.assertEqual(self.pydirectinput.press.call_count, 3)
        self.pydirectinput.mouseDown.assert_called_once_with(button="left")
        self.pydirectinput.mouseUp.assert_called_once_with(button="left")


class CaptureTest(unittest.TestCase):
    @patch("src.camera_manager.cv2.waitKey")
    @patch("src.camera_manager.ConfigManager")
    def test_equal_frames_are_distinct_and_inflight_switch_is_discarded(self, config, wait):
        config.return_value.config = {"fix_width": 2, "fix_height": 2}
        stream = object.__new__(ThreadCameras)
        stream.lock = threading.Lock()
        stream.assign_done_flag = threading.Event()
        stream.assign_done_flag.set()
        stream.sequence = stream.generation = stream.curr_id = 0
        stream.pending_camera = None
        stream.placeholder = np.zeros((2, 2, 3), np.uint8)
        stream.frame_buffers = {}
        first, second = Mock(), Mock()
        stream.caps = {0: first, 1: second}
        stop = threading.Event()
        observed = []

        def capture():
            if stream.sequence:
                observed.append(stream.frame_buffers["raw"].number)
            if stream.sequence == 2:
                stream.pick_camera(1)
            return True, stream.placeholder.copy()

        def last():
            observed.append(stream.frame_buffers["raw"].number)
            stop.set()
            return True, stream.placeholder.copy()

        first.read.side_effect = capture
        second.read.side_effect = last
        stream.read_camera_loop(stop)
        self.assertEqual(observed, [1, 2, -1])
        self.assertEqual(stream.frame_buffers["raw"][:2], (4, 1))
        first.release.assert_called_once()
