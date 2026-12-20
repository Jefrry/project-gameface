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
import logging
import time

from src.camera_manager import CameraManager
from src.config_manager import ConfigManager
from src.controllers import Keybinder, MouseController
from src.detectors import FaceMesh
from src.performance import limits


class Pipeline:

    def __init__(self):
        logging.info("Init Pipeline")

        self.loss_deadline = None
        self.generation = None
        self.detector_deadline = None
        self.retry_detector_at = None
        self.last_number = -1
        self.last_sent = float("-inf")
        self.last_face = float("-inf")

        active = MouseController().is_active
        self.control_active = active.get()
        active.trace_add("write", self._control_changed)

        profiles = ConfigManager()
        profiles.before_profile_change = self._before_profile_change
        profiles.after_profile_change = self._after_profile_change

    def _before_profile_change(self):
        MouseController().stop_motion()
        Keybinder().release_all()
        FaceMesh().reset_stream()
        self.loss_deadline = self.detector_deadline = None
        self.last_face = float("-inf")

    def _after_profile_change(self, previous_config):
        mesh = FaceMesh()
        if previous_config["use_transformation_matrix"] != ConfigManager().config["use_transformation_matrix"]:
            self._restart_detector(mesh, time.perf_counter(), self.last_number)
        else:
            mesh.calc_smooth_kernel()

    def _control_changed(self, *_):
        mouse = MouseController()
        active = mouse.is_active.get()
        if active == self.control_active:
            return
        self.control_active = active
        self.detector_deadline = None
        mouse.sync_movement(reset=True)
        self.loss_deadline = None
        self.last_face = float("-inf")
        Keybinder().release_all(check_initial=active)
        FaceMesh().reset_stream()

    def pipeline_tick(self, now=None) -> None:
        now = time.perf_counter() if now is None else now
        camera, mesh = CameraManager(), FaceMesh()
        mouse, keys = MouseController(), Keybinder()
        frame = camera.latest_frame()
        if ((frame.captured_at is not None and now - frame.captured_at >= .3 - 1e-9)
                or (frame.retry_at is not None and now >= frame.retry_at)):
            frame = camera.recover(frame)
        if frame.generation != self.generation:
            if self.generation is not None:
                mouse.stop_motion()
                keys.release_all()
                self.loss_deadline = None
            self.generation = frame.generation
            self.detector_deadline = None
            self.last_number = -1
            mesh.reset_stream()
            keys.cancel_timers()
            self.last_face = float("-inf")

        if frame.offline:
            return

        fresh = frame.number > self.last_number
        if self.retry_detector_at is not None:
            if not fresh or now < self.retry_detector_at:
                return
            if not self._restart_detector(mesh, now, frame.number):
                return

        # Expire before processing a return, even if no tick ran at the deadline.
        if self.loss_deadline is not None and now >= self.loss_deadline - 1e-9:
            keys.release_all()
            self.loss_deadline = None

        # Drain the detector independently of capture and the submission limit.
        if mesh.consume_result():
            self.detector_deadline = now + .3
            if mesh.get_landmarks() is None:
                if self.last_face != float("-inf"):
                    mouse.stop_motion()
                    keys.cancel_timers()
                    self.loss_deadline = now + .3
                    self.last_face = float("-inf")
            else:
                self.loss_deadline = None
                self.last_face = now
                was_active = self.control_active
                keys.act(mesh.get_blendshapes())
                if was_active and self.control_active:
                    mouse.act(mesh.get_track_loc(), mesh.processed_ms)
        elif self._detector_stalled(now, fresh):
            mouse.stop_motion()
            keys.release_all()
            self.loss_deadline = None
            self.last_face = float("-inf")
            camera.set_preview_target(frame.generation, None)
            if not self._restart_detector(mesh, now, frame.number):
                return

        if now - self.last_face < .3:
            keys.tick_timers()
        else:
            keys.cancel_timers()

        if fresh and now - self.last_sent >= self._interval() - 1e-9:
            mesh.detect_frame(frame.image)
            if self.detector_deadline is None:
                self.detector_deadline = now + .3
            self.last_number = frame.number
            self.last_sent = now

        camera.set_preview_target(frame.generation, mesh.get_track_loc())

    @staticmethod
    def _interval():
        return 1 / (limits.active_fps if MouseController().is_active.get() else limits.paused_fps)

    def _detector_stalled(self, now, fresh):
        if self.detector_deadline is None or now < self.detector_deadline - 1e-9:
            return False
        # The deadline can fall between two successive submissions.
        return fresh or now - self.last_sent < self._interval()

    def _restart_detector(self, mesh, now, number):
        self.detector_deadline = None
        if mesh.restart():
            self.retry_detector_at = None
            return True
        self.last_number = number
        self.retry_detector_at = now + 1
        return False
