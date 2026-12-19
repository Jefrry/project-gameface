# Copyright 2023 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
import concurrent.futures as futures
import logging
import threading
import time
import tkinter as tk

import numpy as np
import numpy.typing as npt
import pyautogui

import src.utils as utils
from src.accel_graph import SigmoidAccel
from src.config_manager import ConfigManager
from src.detectors import FaceMesh
from src.singleton_meta import Singleton

logger = logging.getLogger("MouseController")

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

# Max buffer number for apply smoothing.
N_BUFFER = 100


class MouseController(metaclass=Singleton):

    def __init__(self):
        logger.info("Intialize MouseController singleton")
        self.prev_x = 0
        self.prev_y = 0
        self.curr_track_loc = None
        self.smooth_kernel = None
        self.condition = threading.Condition()
        self.smoothing_ticks_left = 0
        self.next_tick = 0
        self.enabled = False
        self.is_started = False
        self.is_destroyed = False
        self.is_active = None

    def start(self):
        if not self.is_started:
            logger.info("Start MouseController singleton")
            self.is_destroyed = False
            # Trackpoint buffer x, y
            self.buffer = np.zeros([N_BUFFER, 2])
            self.accel = SigmoidAccel()
            self.pool = futures.ThreadPoolExecutor(max_workers=1)
            self.screen_w, self.screen_h = pyautogui.size()

            self.is_active = tk.BooleanVar()
            self.is_active.set(ConfigManager().config["auto_play"])

            self.profile = ConfigManager().curr_profile_name
            self.profile_trace = self.profile.trace_add("write", self._profile_changed)
            self.sync_movement(reset=True)
            self.pool.submit(self.main_loop)
            self.is_started = True

    def calc_smooth_kernel(self):
        with self.condition:
            self._update_kernel()

    def _update_kernel(self):
        new_pointer_smooth = ConfigManager().config["pointer_smooth"]
        self.smooth_kernel = utils.calc_smooth_kernel(new_pointer_smooth)

    def asymmetry_scale(self, vel_x, vel_y):
        if vel_x > 0:
            vel_x *= ConfigManager().config["spd_right"]
        else:
            vel_x *= ConfigManager().config["spd_left"]

        if vel_y > 0:
            vel_y *= ConfigManager().config["spd_down"]
        else:
            vel_y *= ConfigManager().config["spd_up"]

        return vel_x, vel_y

    def _profile_changed(self, *_):
        self.sync_movement(reset=True)

    def sync_movement(self, reset=False):
        # Read Tk state only on the GUI thread.
        enabled = self.is_active.get() and ConfigManager().config.get("enable_mouse_movement", True)
        with self.condition:
            if reset or enabled != self.enabled:
                self._update_kernel()
                self.discard_through_ms = FaceMesh().latest_time_ms
                self.enabled = enabled
                self.stop_motion()

    def stop_motion(self):
        with self.condition:
            self.curr_track_loc = None
            self.smoothing_ticks_left = 0
            self.next_tick = 0
            self.condition.notify()

    def act(self, track_loc: npt.ArrayLike, timestamp_ms=None):
        with self.condition:
            if self.is_destroyed or not self.enabled or track_loc is None:
                return
            if timestamp_ms is not None and timestamp_ms <= self.discard_through_ms:
                return
            if self.curr_track_loc is None:
                # Seed synchronously so even back-to-back samples keep the anchor.
                self.buffer[:] = track_loc
                self.prev_x, self.prev_y = track_loc
            else:
                # Finish the smoothing window, then sleep until the next sample.
                self.smoothing_ticks_left = len(self.smooth_kernel)
                self.condition.notify()
            self.curr_track_loc = track_loc

    def main_loop(self) -> None:
        with self.condition:
            while not self.is_destroyed:
                if not self.smoothing_ticks_left:
                    self.condition.wait()
                    continue
                delay = self.next_tick - time.perf_counter()
                if delay > 0:
                    self.condition.wait(delay)
                    continue
                self._move()
                self.smoothing_ticks_left -= 1
                self.next_tick = time.perf_counter() + ConfigManager().config["tick_interval_ms"] / 1000

    def _move(self):
        self.buffer = np.roll(self.buffer, shift=-1, axis=0)
        self.buffer[-1] = self.curr_track_loc

        # Get latest x, y and smooth.
        smooth_px, smooth_py = utils.apply_smoothing(
            self.buffer, self.smooth_kernel)

        vel_x = smooth_px - self.prev_x
        vel_y = smooth_py - self.prev_y

        self.prev_x = smooth_px
        self.prev_y = smooth_py

        vel_x, vel_y = self.asymmetry_scale(vel_x, vel_y)

        if ConfigManager().config["mouse_acceleration"]:
            vel_x *= self.accel(vel_x)
            vel_y *= self.accel(vel_y)

        # pydirectinput is not working here
        pyautogui.move(xOffset=vel_x, yOffset=vel_y)

    def set_active(self, flag: bool) -> None:
        self.is_active.set(flag)
        self.sync_movement()

    def toggle_active(self):
        logging.info("Toggle active")
        curr_state = self.is_active.get()
        self.set_active(not curr_state)

    def destroy(self):
        with self.condition:
            self.is_destroyed = True
            self.condition.notify()
        if self.is_started:
            self.profile.trace_remove("write", self.profile_trace)
            self.pool.shutdown(wait=True)
            self.is_active.set(False)
            self.is_started = False
