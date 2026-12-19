import threading
import unittest
from unittest.mock import patch

from src.controllers import MouseController


class Variable:
    callback = None

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        if self.callback:
            self.callback()

    def trace_add(self, mode, callback):
        self.callback = callback
        return mode

    def trace_remove(self, mode, name):
        self.callback = None


class MouseTest(unittest.TestCase):
    def setUp(self):
        for name in ("ConfigManager", "pyautogui", "tk"):
            stub = patch("src.controllers.mouse_controller." + name)
            setattr(self, name, stub.start())
            self.addCleanup(stub.stop)
        self.tk.BooleanVar.side_effect = Variable
        self.cfg = self.ConfigManager.return_value
        self.cfg.curr_profile_name = Variable()
        self.cfg.config = dict(auto_play=True, pointer_smooth=1, tick_interval_ms=16,
                               mouse_acceleration=False, spd_left=1, spd_right=1,
                               spd_up=1, spd_down=1)
        self.pyautogui.size.return_value = (800, 600)
        self.moved = threading.Event()
        self.pyautogui.move.side_effect = lambda **kwargs: self.moved.set()
        self.mouse = object.__new__(MouseController)
        self.mouse.__init__()
        self.mouse.start()
        self.addCleanup(self.mouse.destroy)

    def test_resume_anchors_first_sample_even_when_samples_arrive_together(self):
        self.mouse.act((900, 600))
        self.mouse.set_active(False)
        self.mouse.act((300, 400))
        self.mouse.set_active(True)
        self.mouse.act((10, 20))
        self.mouse.act((13, 18))
        self.assertTrue(self.moved.wait(.5))
        self.pyautogui.move.assert_called_once_with(xOffset=3, yOffset=-2)

    def test_face_return_anchors_at_new_position(self):
        self.mouse.act((900, 600))
        self.mouse.stop_motion()
        self.mouse.act((10, 20))
        self.mouse.act((13, 18))
        self.assertTrue(self.moved.wait(.5))
        self.pyautogui.move.assert_called_once_with(xOffset=3, yOffset=-2)

    def test_profile_change_discards_old_position(self):
        self.mouse.act((900, 600))
        self.cfg.curr_profile_name.set("new")
        self.mouse.act((10, 20))
        self.mouse.act((13, 18))
        self.assertTrue(self.moved.wait(.5))
        self.pyautogui.move.assert_called_once_with(xOffset=3, yOffset=-2)

    def test_disabled_motion_keeps_control_active_and_rejects_late_result(self):
        from src.detectors import FaceMesh
        self.cfg.config["enable_mouse_movement"] = False
        self.mouse.sync_movement()
        self.assertTrue(self.mouse.is_active.get())
        self.mouse.act((900, 600))
        with patch.object(FaceMesh(), "latest_time_ms", 100):
            self.cfg.config["enable_mouse_movement"] = True
            self.mouse.sync_movement()
        self.mouse.act((400, 400), 100)
        self.mouse.act((10, 20), 101)
        self.mouse.act((13, 18), 102)
        self.assertTrue(self.moved.wait(.5))
        self.pyautogui.move.assert_called_once_with(xOffset=3, yOffset=-2)

    def test_shutdown_without_frames_and_restart(self):
        for active, movement in [(False, True), (True, False), (True, True)]:
            self.cfg.config["enable_mouse_movement"] = movement
            self.mouse.set_active(active)
            self.mouse.destroy()
            self.mouse.start()
        self.mouse.act((10, 20))
        self.mouse.act((13, 18))
        self.assertTrue(self.moved.wait(.5))
