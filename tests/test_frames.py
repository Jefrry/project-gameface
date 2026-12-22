import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch, Mock

import numpy as np

from src.camera_manager import CameraManager, Frame, ThreadCameras
from src.config_manager import ConfigManager
from src.profile_storage import ProfileStorage
from src.pipeline import Pipeline
from src.gui.frames.frame_cam_preview import FrameCamPreview
from src.detectors import FaceMesh
from src.controllers import Keybinder


class PipelineTest(unittest.TestCase):
    def setUp(self):
        for name in ("ConfigManager", "CameraManager", "MouseController", "FaceMesh", "Keybinder"):
            patcher = patch("src.pipeline." + name)
            mock = patcher.start()
            self.addCleanup(patcher.stop)
            setattr(self, name, mock.return_value)
        self.FaceMesh.consume_result.return_value = False
        self.image = np.zeros((2, 2, 3), np.uint8)

    def test_offline_timeout_retries_without_processing_detector_results(self):
        pipeline = Pipeline()
        offline = Frame(-1, 2, None, offline=True, retry_at=3.)
        self.CameraManager.latest_frame.return_value = offline
        self.CameraManager.recover.return_value = offline
        pipeline.pipeline_tick(2.99)
        self.CameraManager.recover.assert_not_called()
        pipeline.pipeline_tick(3.)
        self.CameraManager.recover.assert_called_once_with(offline)
        self.FaceMesh.consume_result.assert_not_called()
        self.FaceMesh.reset_stream.assert_called_once()

    def test_detector_keeps_original_frame_after_switch(self):
        pipeline = Pipeline()
        self.image.setflags(write=False)
        self.CameraManager.latest_frame.side_effect = [
            Frame(1, 0, self.image), Frame(2, 0, self.image + 1),
            Frame(-1, 1, self.image + 2)]
        pipeline.pipeline_tick(0)
        pending = self.FaceMesh.detect_frame.call_args.args[0]
        pipeline.pipeline_tick(1)
        pipeline.pipeline_tick(2)
        self.assertIs(pending, self.image)
        np.testing.assert_equal(pending, 0)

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

    def test_detector_deadline_between_submissions(self):
        pipeline = Pipeline()
        for i, now in enumerate((0, .1, .2, .299)):
            self.CameraManager.latest_frame.return_value = Frame(i, 0, self.image)
            pipeline.pipeline_tick(now)
        self.FaceMesh.restart.assert_not_called()
        pipeline.pipeline_tick(.3)
        self.FaceMesh.restart.assert_called_once()
        self.assertEqual(self.FaceMesh.detect_frame.call_count, 4)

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

    @patch("src.detectors.facemesh.vision.FaceLandmarker.create_from_options")
    def test_matrix_only_for_head_direction(self, create):
        from src.detectors import facemesh
        self.mesh.start()
        self.assertFalse(create.call_args.args[0].output_facial_transformation_matrixes)
        for enabled in (True, False):
            facemesh.ConfigManager().config["use_transformation_matrix"] = enabled
            self.assertTrue(self.mesh.restart())
            self.mesh.closing.join()
            self.assertEqual(create.call_args.args[0].output_facial_transformation_matrixes, enabled)

    def test_pending_mediapipe_image_survives_next_frame_and_stop(self):
        self.mesh.model = Mock()
        image = np.full((8, 8, 3), 17, np.uint8)
        image.setflags(write=False)
        self.mesh.detect_frame(image)
        pending = self.mesh.model.detect_async.call_args.args[0]
        del image
        self.mesh.detect_frame(np.zeros((8, 8, 3), np.uint8))
        self.mesh.destroy()
        np.testing.assert_equal(pending.numpy_view(), 17)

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

    @patch("src.detectors.facemesh.vision.FaceLandmarker.create_from_options")
    def test_failed_restart_rejects_late_callbacks_until_fresh_result(self, create):
        create.side_effect = [RuntimeError("unavailable"), Mock()]
        self.mesh.model = Mock()
        self.mesh.latest_time_ms = 25
        self.publish(20, .9)
        with self.assertLogs("FaceMesh", level="ERROR"):
            self.assertFalse(self.mesh.restart())
        self.publish(25, .9)
        self.assertFalse(self.mesh.consume_result())
        self.assertTrue(self.mesh.restart())
        self.publish(25, .9)
        self.publish(50, .1)
        self.assertTrue(self.mesh.consume_result())
        self.assertEqual(self.mesh.get_blendshapes()[0], .1)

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

    def test_profile_switch_releases_identical_bindings_and_rearms(self):
        self.config.mouse_bindings = {"Mouth left": ["mouse", "left", .5, "single"]}
        self.config.keyboard_bindings = {"Open mouth": ["keyboard", "w", .5, "hold", True, 200]}
        profiles = object.__new__(ConfigManager)
        profiles.curr_profile_name = Mock()
        profiles.config = dict(self.config.config, use_transformation_matrix=False)
        profiles.keyboard_bindings = self.config.keyboard_bindings
        profiles.mouse_bindings = self.config.mouse_bindings
        self.ConfigManager.return_value = self.config = profiles
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        template = Path(__file__).resolve().parents[1] / "configs/default"
        profiles.storage = ProfileStorage(template, Path(directory.name))
        profile_id = profiles.storage.create_profile("new")
        profiles.profile_ids = profiles.storage.list_profiles()
        path = profiles.storage.profile_path(profile_id)
        (path / "keyboard_bindings.json").write_text(json.dumps(profiles.keyboard_bindings))
        (path / "mouse_bindings.json").write_text(json.dumps(profiles.mouse_bindings))

        def load(enabled):
            config = dict(json.loads((template / "cursor.json").read_text()),
                          use_transformation_matrix=enabled)
            (path / "cursor.json").write_text(json.dumps(config))
            profiles.load_profile("new")

        old = profiles.config
        step = self.make_step()
        step(0, True)
        step(.51, True)
        self.pydirectinput.keyUp.side_effect = lambda key: self.assertIs(profiles.config, old)
        load(False)
        self.pydirectinput.keyUp.side_effect = None
        self.pydirectinput.keyUp.assert_called_once_with("w")
        self.mesh.restart.assert_not_called()
        step(.6, True)
        self.pydirectinput.click.assert_called_once()
        self.pydirectinput.keyDown.assert_called_once()
        step(.7, True, np.zeros(52))
        step(.8, True)
        step(1.31, True)
        self.assertEqual(self.pydirectinput.keyDown.call_count, 2)
        self.assertEqual(self.pydirectinput.click.call_count, 2)
        for enabled in (True, False):
            load(enabled)
        self.assertEqual(self.mesh.restart.call_count, 2)

    def test_loss_releases_only_gameface_holds_at_first_deadline(self):
        self.config.keyboard_bindings = {
            "cheekPuff": ["keyboard", "w", .5, "single"],
            "eyeLookDownRight": ["keyboard", "a", .5, "single"],
            "eyeLookDownLeft": ["keyboard", "e", .5, "single", False, 100],
        }
        self.config.mouse_bindings = {"Mouth left": ["mouse", "left", .5, "single"]}
        step = self.make_step()
        step(0, True)
        step(.51, True)
        step(1, False)
        step(1.2, False)
        step(1.299, None)
        self.pydirectinput.keyUp.assert_not_called()
        self.pydirectinput.mouseUp.assert_not_called()
        self.assertEqual(self.pydirectinput.press.call_count, 2)
        step(1.3, None)
        step(1.5, True)
        self.assertCountEqual([c.args[0] for c in self.pydirectinput.keyUp.call_args_list],
                              ["w", "a"])
        self.pydirectinput.mouseUp.assert_called_once_with(button="left")
        self.pydirectinput.click.assert_called_once()

    def make_step(self):
        for name, instance in (("ConfigManager", self.config), ("CameraManager", Mock()), ("MouseController", self.mouse),
                               ("Keybinder", self.keys), ("FaceMesh", Mock())):
            stub = patch("src.pipeline." + name, return_value=instance)
            stub.start()
            self.addCleanup(stub.stop)
            if name == "CameraManager":
                self.camera = instance
                instance.latest_frame.return_value = Frame(-1, 0, None)
            if name == "FaceMesh":
                self.mesh = mesh = instance
        pipeline = Pipeline()

        def step(now, face, scores=None):
            self.time.perf_counter.return_value = now
            mesh.consume_result.return_value = face is not None
            mesh.get_landmarks.return_value = [1] if face else None
            mesh.get_blendshapes.return_value = np.ones(52) if scores is None else scores
            pipeline.pipeline_tick(now)
        return step

    def test_detector_timeout_releases_before_restart_and_rearms(self):
        self.config.keyboard_bindings = {"cheekPuff": ["keyboard", "w", .5, "single"]}
        self.config.mouse_bindings = {"Mouth left": ["mouse", "left", .5, "single"]}
        step = self.make_step()

        def restart():
            self.pydirectinput.keyUp.assert_called_once_with("w")
            self.pydirectinput.mouseUp.assert_called_once_with(button="left")
            self.mouse.stop_motion.assert_called_once()
            return True

        self.mesh.restart.side_effect = restart
        for i in range(9):
            self.camera.latest_frame.return_value = Frame(i, 0, None)
            step(i / 10, True if i <= 5 else None)
        self.mesh.restart.assert_called_once()
        step(.81, True)
        self.pydirectinput.keyDown.assert_called_once_with("w")
        step(.85, True, np.zeros(52))
        step(.9, True)
        self.assertEqual(self.pydirectinput.keyDown.call_count, 2)

    def test_no_face_results_and_stalled_capture_do_not_restart_detector(self):
        self.config.keyboard_bindings = {"cheekPuff": ["keyboard", "w", .5, "single"]}
        step = self.make_step()
        for i in range(6):
            self.camera.latest_frame.return_value = Frame(i, 0, None)
            step(i / 10, i == 0)
        self.pydirectinput.keyUp.assert_called_once_with("w")
        step(1., None)
        self.mesh.restart.assert_not_called()

    def test_failed_detector_restart_on_pause_waits_for_fresh_resume(self):
        self.mouse.is_active.get.return_value = False
        self.config.mouse_bindings = {"Mouth left": ["mouse", "pause", .5, "single"]}
        step = self.make_step()
        self.mesh.restart.side_effect = [False, True]
        for i in range(13):
            self.camera.latest_frame.return_value = Frame(i, 0, None)
            step(i / 10, True if i > 3 else None)
        self.mesh.restart.assert_called_once()
        self.assertEqual(self.mesh.detect_frame.call_count, 3)
        self.camera.latest_frame.return_value = Frame(13, 0, None)
        step(1.3, None)
        self.assertEqual(self.mesh.restart.call_count, 2)
        step(1.4, True)
        self.mouse.toggle_active.assert_not_called()
        step(1.5, True, np.zeros(52))
        step(1.6, True)
        self.mouse.toggle_active.assert_called_once()

    def test_stalled_capture_releases_at_deadline_and_requires_new_gesture(self):
        self.config.mouse_bindings = {"browInnerUp": ["mouse", "left", .5, "single"]}
        self.config.keyboard_bindings = {"cheekPuff": ["keyboard", "w", .5, "single"]}
        step = self.make_step()
        frame = Frame(1, 0, None, captured_at=1.)
        self.camera.latest_frame.return_value = frame
        self.camera.recover.return_value = Frame(-1, 1, None, offline=True)
        step(1.05, True)
        step(1.299, None)
        self.pydirectinput.keyUp.assert_not_called()
        step(1.3, True)
        self.camera.recover.assert_called_once_with(frame)
        self.pydirectinput.keyUp.assert_called_once_with("w")
        self.camera.latest_frame.return_value = Frame(2, 1, None, captured_at=1.4)
        step(1.4, True)
        self.pydirectinput.click.assert_called_once()
        self.pydirectinput.keyDown.assert_called_once_with("w")
        step(1.5, True, np.zeros(52))
        step(1.6, True)
        self.assertEqual(self.pydirectinput.keyDown.call_count, 2)
        self.assertEqual(self.pydirectinput.click.call_count, 2)

    def test_offline_during_pause_requires_fresh_resume_edge(self):
        self.config.mouse_bindings = {"Mouth left": ["mouse", "pause", .5, "single"]}
        self.mouse.is_active.get.return_value = False
        step = self.make_step()
        step(0, None)
        self.camera.latest_frame.return_value = Frame(-1, 1, None, offline=True)
        step(.1, True)
        self.camera.latest_frame.return_value = Frame(2, 1, None, captured_at=.2)
        step(.2, True)
        self.mouse.toggle_active.assert_not_called()
        step(.3, True, np.zeros(52))
        step(.4, True)
        self.mouse.toggle_active.assert_called_once()

    def test_switch_during_drag_cancels_loss_deadline(self):
        self.config.mouse_bindings = {"Mouth left": ["mouse", "left", .5, "single"]}
        step = self.make_step()
        step(0, True)
        step(.51, True)
        step(.6, False)
        self.camera.latest_frame.return_value = Frame(-1, 1, None)
        step(.7, False)
        self.pydirectinput.mouseUp.assert_called_once_with(button="left")
        step(1., None)
        self.pydirectinput.mouseUp.assert_called_once_with(button="left")

    def test_short_loss_suspends_repeat_without_releasing_w(self):
        self.config.keyboard_bindings = {
            "cheekPuff": ["keyboard", "w", .5, "single"],
            "eyeLookDownLeft": ["keyboard", "e", .5, "single", False, 100],
        }
        step = self.make_step()
        step(0, True)
        step(.05, False)
        step(.11, None)
        step(.21, False)
        self.pydirectinput.press.assert_called_once_with("e")
        step(.25, True)
        self.pydirectinput.keyDown.assert_called_once_with("w")
        self.pydirectinput.keyUp.assert_not_called()

    def test_raised_brow_after_long_loss_requires_a_new_edge(self):
        self.config.mouse_bindings = {"browInnerUp": ["mouse", "left", .5, "single"]}
        step = self.make_step()
        step(0, True, np.zeros(52))
        step(.1, False)
        step(.6, True)
        self.pydirectinput.click.assert_not_called()
        step(.7, True, np.zeros(52))
        step(.8, True)
        self.pydirectinput.click.assert_called_once()

    def test_short_loss_rechecks_hold_without_repressing(self):
        self.config.keyboard_bindings = {"cheekPuff": ["keyboard", "w", .5, "single"]}
        step = self.make_step()
        step(0, True)
        step(.1, False)
        step(.3, True)
        self.pydirectinput.keyUp.assert_not_called()
        step(.4, False)
        step(.6, True, np.zeros(52))
        self.pydirectinput.keyDown.assert_called_once_with("w")
        self.pydirectinput.keyUp.assert_called_once_with("w")
        self.assertEqual(self.mouse.stop_motion.call_count, 2)

    def test_pause_during_loss_and_independent_resume(self):
        from src.shape_list import blendshape_indices
        self.config.keyboard_bindings = {"cheekPuff": ["keyboard", "w", .5, "single"]}
        self.config.mouse_bindings = {"browInnerUp": ["mouse", "left", .5, "single"],
                                      "Mouth left": ["mouse", "pause", .5, "single"]}
        step = self.make_step()

        def change(active):
            self.mouse.is_active.get.return_value = active
            self.mouse.is_active.trace_add.call_args.args[1]()

        self.mouse.toggle_active.side_effect = lambda: change(not self.mouse.is_active.get())
        scores = np.zeros(52)
        scores[blendshape_indices["cheekPuff"]] = 1
        step(0, True, scores)
        step(.1, False)
        step(.2, None)
        change(False)
        self.pydirectinput.keyUp.assert_called_once_with("w")
        step(.41, None)
        step(.5, True)
        self.assertTrue(self.mouse.is_active.get())
        scores[:] = 0
        scores[blendshape_indices["browInnerUp"]] = 1
        step(.6, True, scores)
        scores[blendshape_indices["cheekPuff"]] = 1
        step(.7, True, scores)
        self.assertEqual(self.pydirectinput.keyDown.call_count, 2)
        self.pydirectinput.keyUp.assert_called_once_with("w")
        self.pydirectinput.click.assert_not_called()
        step(.8, True, np.zeros(52))
        step(.9, True, scores)
        self.pydirectinput.click.assert_called_once()
        step(.95, True, np.zeros(52))
        step(1, True)
        self.pydirectinput.click.assert_called_once()
        self.assertFalse(self.mouse.is_active.get())
        self.assertEqual(self.pydirectinput.keyUp.call_count, 3)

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
        self.config.config["enable_mouse_movement"] = False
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
    def make_stream(self, camera_id):
        stream = object.__new__(ThreadCameras)
        stream.lock = threading.Lock()
        stream.assign_done_flag = threading.Event()
        stream.assign_done_flag.set()
        stream.sequence = stream.generation = 0
        stream.curr_id = camera_id
        stream.pending_camera = None
        stream.placeholder = np.zeros((2, 2, 3), np.uint8)
        stream.frame_buffers = {"raw": Frame(-1, 0, stream.placeholder)}
        return stream

    @patch("src.camera_manager.utils.assign_caps_queue")
    @patch("src.camera_manager.utils.open_camera")
    @patch("src.camera_manager.ConfigManager")
    def test_blocked_read_cannot_replace_recovered_frame(self, config, reopen, assign):
        config.return_value.config = {"camera_id": 3, "fix_width": 2, "fix_height": 2}
        image = np.zeros((2, 2, 3), np.uint8)
        blocked, resumed = threading.Event(), threading.Event()
        unblock, finish = threading.Event(), threading.Event()
        old, fresh = Mock(), Mock()

        def read(device, entered, release):
            def capture():
                if device.read.call_count > 1:
                    entered.set()
                    release.wait(3)
                    if device is fresh:
                        return False, None
                return True, image.copy()
            device.read.side_effect = capture

        read(old, blocked, unblock)
        read(fresh, resumed, finish)

        def discover(caps, done, count):
            caps[3] = old
            done()

        assign.side_effect = discover
        reopen.return_value = fresh
        buffers = {"raw": Frame(-1, 0, image)}
        stream = ThreadCameras(buffers)
        self.addCleanup(stream.destroy)
        self.addCleanup(finish.set)
        self.addCleanup(lambda: stream.stop_flag.set())
        self.addCleanup(unblock.set)
        self.assertTrue(blocked.wait(1))
        previous = buffers["raw"]
        self.assertTrue(stream.recover(previous).offline)
        self.assertTrue(resumed.wait(1))
        recovered = buffers["raw"]
        unblock.set()
        stream.retired.join(1)
        old.release.assert_called_once()
        self.assertIs(stream.recover(previous), recovered)
        self.assertGreater(recovered.generation, previous.generation)
        reopen.assert_called_once_with(3)

    @patch("src.camera_manager.utils.open_camera")
    def test_disconnect_reopens_selected_device_after_failed_attempt(self, reopen):
        stream = self.make_stream(3)
        device = Mock()
        device.read.return_value = False, None
        stream.caps = {0: None, 3: device}
        stop = threading.Event()
        self.addCleanup(stop.set)
        attempts = []

        def retry(camera_id):
            attempts.append((camera_id, stream.frame_buffers["raw"].offline))
            if len(attempts) == 2:
                stop.set()

        reopen.side_effect = retry
        worker = threading.Thread(target=stream.read_camera_loop, args=(stop,), daemon=True)
        worker.start()
        worker.join(1.5)
        self.assertEqual(attempts, [(3, True), (3, True)])
        device.release.assert_called_once()
        self.assertEqual(stream.frame_buffers["raw"].generation, 1)

    @patch("src.camera_manager.cv2.waitKey")
    @patch("src.camera_manager.ConfigManager")
    def test_equal_frames_are_distinct_and_inflight_switch_is_discarded(self, config, wait):
        config.return_value.config = {"fix_width": 2, "fix_height": 2}
        stream = self.make_stream(0)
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
        self.assertFalse(stream.frame_buffers["raw"].image.flags.writeable)

    @patch("src.camera_manager.MouseController")
    @patch("src.camera_manager.ConfigManager")
    def test_preview_is_lazy_and_preserves_pixels(self, config, mouse):
        camera = object.__new__(CameraManager)
        CameraManager.__init__(camera)
        camera.is_active = True
        config.return_value.config = {"use_transformation_matrix": False}
        image = np.zeros((480, 640, 3), np.uint8)
        image.setflags(write=False)
        camera.frame_buffers["raw"] = Frame(1, 0, image)
        self.assertIs(camera.get_raw_frame(), image)
        camera.set_preview_target(0, (20, 20))
        marked = camera.get_debug_frame()
        self.assertTrue(marked[20, 20].any())
        self.assertIs(camera.get_debug_frame(), marked)
        mouse.return_value.is_active.get.return_value = False
        self.assertTrue(camera.get_debug_frame()[:108].any())
        np.testing.assert_equal(image, 0)
        self.assertTrue(marked[20, 20].any())

        mouse.return_value.is_active.get.return_value = True
        camera.frame_buffers["raw"] = Frame(1, 1, image)
        switched = camera.get_debug_frame()
        self.assertTrue(switched[:108].any())
        camera.set_preview_target(1, None)
        self.assertIs(camera.get_debug_frame(), switched)
        np.testing.assert_equal(image, 0)

    @patch("src.camera_manager.MouseController")
    @patch("src.camera_manager.ConfigManager")
    def test_pause_overlay_before_first_capture(self, config, mouse):
        camera = object.__new__(CameraManager)
        CameraManager.__init__(camera)
        camera.is_active = True
        mouse.return_value.is_active.get.return_value = False
        raw = camera.get_raw_frame()
        self.assertFalse(raw.flags.writeable)
        preview = camera.get_debug_frame()
        self.assertTrue(np.any(preview[:108] != raw[:108]))
        self.assertIs(camera.get_debug_frame(), preview)

    def test_preview_has_one_timer_and_skips_hidden_images(self):
        from src.gui.pages.page_select_camera import PageSelectCamera

        for widget in (FrameCamPreview, PageSelectCamera):
            preview = object.__new__(widget)
            preview.logger = Mock()
            preview.load_initial_config = Mock()
            preview.is_destroyed = False
            preview.canvas = Mock()
            preview.after = Mock(return_value="timer")
            preview.after_cancel = Mock()
            preview.render_preview = Mock()
            preview.enter()
            preview.enter()
            preview.after.assert_called_once()
            for visible in (True, False, True, False, True):
                preview.canvas.winfo_viewable.return_value = visible
                delay, callback = preview.after.call_args.args
                self.assertGreaterEqual(delay, 67)
                preview.after.reset_mock()
                preview.render_preview.reset_mock()
                callback()
                self.assertEqual(preview.render_preview.call_count, int(visible))
                preview.after.assert_called_once()
            preview.leave()
            preview.after_cancel.assert_called_once_with("timer")
            preview.enter()
            preview.destroy()
            self.assertEqual(preview.after_cancel.call_count, 2)
