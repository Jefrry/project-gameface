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

from queue import Empty, SimpleQueue
from threading import Thread
import logging
import time

import mediapipe as mp
import numpy as np
import numpy.typing as npt
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

import src.utils as utils
from src.config_manager import ConfigManager
from src.singleton_meta import Singleton
from src.utils.paths import resource_path

logger = logging.getLogger("FaceMesh")

MP_TASK_FILE = resource_path("assets/task/face_landmarker_with_blendshapes.task")

REFERENCE_RESULTS_HZ = 200
np.set_printoptions(precision=2, suppress=True)


class FaceMesh(metaclass=Singleton):

    def __init__(self):
        logger.info("Intialize FaceMesh singleton")
        self.mp_landmarks = None
        self.track_loc = None
        self.results = SimpleQueue()
        self.processed_ms = -1
        self.previous_ms = None
        self.smooth_blendshapes = None
        self.model = None
        self.latest_time_ms = 0
        self.closing = None

    def start(self):
        if self.model is None:
            logger.info("Start FaceMesh singleton")
            # In Windows, needs to open buffer directly
            with open(MP_TASK_FILE, mode="rb") as f:
                f_buffer = f.read()
            base_options = python.BaseOptions(model_asset_buffer=f_buffer)
            options = vision.FaceLandmarkerOptions(
                base_options=base_options,
                output_face_blendshapes=True,
                output_facial_transformation_matrixes=ConfigManager().config["use_transformation_matrix"],
                running_mode=mp.tasks.vision.RunningMode.LIVE_STREAM,
                num_faces=1,
                result_callback=self.mp_callback)
            self.calc_smooth_kernel()
            self.model = vision.FaceLandmarker.create_from_options(options)

    def restart(self) -> bool:
        self.reset_stream()
        if self.model is not None:
            # Native close may wait for a stalled graph. Keep Tk responsive
            # and allow at most one outstanding close.
            if self.closing is not None and self.closing.is_alive():
                return False
            self.closing = Thread(target=self._close_model, args=(self.model,), daemon=True)
            self.closing.start()
            self.model = None
        try:
            self.start()
        except Exception:
            logger.exception("Could not restart face detector")
            return False
        return True

    @staticmethod
    def _close_model(model):
        try:
            model.close()
        except Exception:
            logger.exception("Could not close stalled face detector")

    def calc_smooth_kernel(self):
        # Match the mean age of the original Hamming window at the measured
        # baseline (~200 callbacks/s), independent of the current detector FPS.
        kernel = utils.calc_smooth_kernel(ConfigManager().config["shape_smooth"])
        age = np.arange(len(kernel))[::-1] @ kernel.ravel()
        self.tau_ms = age * 1000 / REFERENCE_RESULTS_HZ

    def calc_track_loc(self, mp_result, use_transformation_matrix=False):
        screen_w = ConfigManager().config["fix_width"]
        screen_h = ConfigManager().config["fix_height"]
        landmarks = mp_result.face_landmarks[0]

        if use_transformation_matrix:
            M = mp_result.facial_transformation_matrixes[0]
            U, _, V = np.linalg.svd(M[:3, :3])
            R = U @ V

            res = R @ np.array([0, 0, 1])

            x_pixel = (res[0] / 1) * 0.3
            y_pixel = (res[1] / 1) * 0.3

            x_pixel = screen_w / 2 + (x_pixel * screen_w / 2)
            y_pixel = screen_h / 2 - (y_pixel * screen_h / 2)

        else:
            axs = []
            ays = []

            for p in ConfigManager().config["tracking_vert_idxs"]:
                px = landmarks[p].x * screen_w
                py = landmarks[p].y * screen_h
                axs.append(px)
                ays.append(py)

            x_pixel = np.mean(axs)
            y_pixel = np.mean(ays)

        return np.array([x_pixel, y_pixel], np.float32)

    def mp_callback(self, mp_result, output_image, timestamp_ms: int):
        # Only the Tk thread mutates the state shared by GUI and controllers.
        self.results.put((timestamp_ms, mp_result))

    def reset_stream(self):
        # A late callback from the previous camera cannot cross this watermark.
        self.processed_ms = self.latest_time_ms
        self._clear_face()

    def _clear_face(self):
        self.mp_landmarks = self.track_loc = self.smooth_blendshapes = None
        self.previous_ms = None

    def consume_result(self) -> bool:
        while True:
            try:
                timestamp, result = self.results.get_nowait()
            except Empty:
                return False
            if timestamp > self.processed_ms:
                break
        self.processed_ms = timestamp
        if not result.face_landmarks or not result.face_blendshapes:
            self._clear_face()
            return True

        self.mp_landmarks = result.face_landmarks[0]
        self.track_loc = self.calc_track_loc(
            result, ConfigManager().config["use_transformation_matrix"])
        scores = np.array([b.score for b in result.face_blendshapes[0]])
        if self.previous_ms is not None and self.tau_ms > 0:
            decay = np.exp(-(timestamp - self.previous_ms) / self.tau_ms)
            scores += decay * (self.smooth_blendshapes - scores)
        self.smooth_blendshapes = scores
        self.previous_ms = timestamp
        return True

    def detect_frame(self, frame_np: npt.ArrayLike):
        t_ms = max(self.latest_time_ms + 1, time.perf_counter_ns() // 1_000_000)
        frame_mp = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_np)
        self.model.detect_async(frame_mp, t_ms)
        self.latest_time_ms = t_ms

    def get_landmarks(self):
        return self.mp_landmarks

    def get_track_loc(self):
        return self.track_loc

    def get_blendshapes(self):
        return self.smooth_blendshapes

    def destroy(self):
        if self.model is not None:
            self.model.close()
        self.model = None
        self.reset_stream()
