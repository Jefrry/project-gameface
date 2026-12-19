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
from threading import Thread
from typing import NamedTuple

import cv2
import numpy as np
from PIL import Image

from src.utils.paths import resource_path
import src.utils as utils
from src.config_manager import ConfigManager
from src.controllers import MouseController
from src.singleton_meta import Singleton

MAX_SEARCH_CAMS = 5

logger = logging.getLogger("CameraManager")


def add_overlay(background, overlay, x, y, width, height):

    background_section = background[y:y + height, x:x + width]
    overlay_section = overlay[y:y + height, x:x + width]
    background[y:y + height,
               x:x + width] = cv2.addWeighted(background_section, 0.3,
                                              overlay_section, 0.7, 0)
    return background


class Frame(NamedTuple):
    number: int
    generation: int
    image: np.ndarray


class CameraManager(metaclass=Singleton):

    def __init__(self):
        logger.info("Intialize CameraManager singleton")
        self.thread_cameras = None

        # Load placeholder image
        self.placeholder_im = Image.open(resource_path("assets/images/placeholder.png"))
        self.placeholder_im = np.array(self.placeholder_im.convert('RGB'))

        self.placeholder_im.setflags(write=False)
        self.preview_key = None
        self.preview_target = (None, None)

        # Overlays
        self.overlay_active = cv2.cvtColor(
            cv2.imread(resource_path("assets/images/overlays/active.png"),
                       cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGB)
        self.overlay_disabled = cv2.cvtColor(
            cv2.imread(resource_path("assets/images/overlays/disabled.png"),
                       cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGB)
        self.overlay_face_not_detected = cv2.cvtColor(
            cv2.imread(resource_path("assets/images/overlays/face_not_detected.png"),
                       cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGB)

        # Use dict for pass as reference
        self.frame_buffers = {
            "raw": Frame(-1, 0, self.placeholder_im),
            "debug": self.placeholder_im
        }
        self.is_active = False
        self.is_destroyed = False

    def start(self):
        if not self.is_active:
            logger.info("Start CameraManager singleton")
            self.thread_cameras = ThreadCameras(self.frame_buffers)
            self.is_active = True

    def get_camera_list(self) -> list[int]:
        if not self.is_active:
            return []
        ret_caps = list(self.thread_cameras.caps.keys())

        return sorted(ret_caps)

    def get_current_camera_id(self) -> int:
        if not self.is_active:
            return None
        else:
            return self.thread_cameras.curr_id

    def pick_camera(self, camera_id: int) -> None:
        logger.info(f"Swapping to camera id: {camera_id}")
        self.thread_cameras.pick_camera(camera_id)

    def latest_frame(self) -> Frame:
        return self.frame_buffers["raw"]

    def get_raw_frame(self):
        return self.latest_frame().image

    def set_preview_target(self, generation, track_loc):
        self.preview_target = generation, track_loc

    def get_debug_frame(self):
        frame = self.latest_frame()
        if not self.is_active:
            return self.placeholder_im

        generation, location = self.preview_target
        active = MouseController().is_active.get()
        point = None
        if active and frame.number >= 0 and generation == frame.generation and location is not None:
            point = (int(location[0]), int(location[1]))
        config = ConfigManager().config
        center = None
        if point and config["use_transformation_matrix"]:
            center = (config["fix_width"] // 2, config["fix_height"] // 2)

        key = (frame.generation, frame.number, active, point, center)
        if key != self.preview_key:
            preview = frame.image.copy()
            if not active:
                add_overlay(preview, self.overlay_disabled, 0, 0, 640, 108)
            elif point is None:
                add_overlay(preview, self.overlay_face_not_detected, 0, 0, 640, 108)
            elif center:
                cv2.line(preview, center, point, (0, 255, 0), 3)
                cv2.circle(preview, point, 6, (255, 0, 0), -1)
            else:
                cv2.circle(preview, point, 4, (255, 255, 255), -1)
            self.frame_buffers["debug"] = preview
            self.preview_key = key
        return self.frame_buffers["debug"]

    def leave(self):
        if self.thread_cameras is not None:
            self.thread_cameras.leave()

    def destroy(self):
        self.is_destroyed = True
        if self.thread_cameras is not None:
            self.thread_cameras.destroy()

# ---------------------------------------------------------------------------- #
#                                 THREAD CAMERA                                #
# ---------------------------------------------------------------------------- #


class ThreadCameras():

    def __init__(self, frame_buffers: dict):
        logger.info("Intializing Threadcamera")
        self.lock = threading.Lock()
        self.generation = 0
        self.pending_camera = None
        self.sequence = 0
        self.placeholder = frame_buffers["raw"].image
        self.pool = futures.ThreadPoolExecutor(max_workers=8)
        self.stop_flag = threading.Event()
        self.assign_done_flag = threading.Event()
        self.frame_buffers = frame_buffers

        # Open all cameras
        self.caps = {}

        self.assign_exe = Thread(target=utils.assign_caps_queue,
                                 args=(self.caps, self.assign_done,
                                       MAX_SEARCH_CAMS),
                                 daemon=True)
        self.assign_exe.start()
        # Decide what camera to use
        self.curr_id = None  #ConfigManager().config["camera_id"]
        logger.info(f"Found default camera_id {self.curr_id}")

        self.loop_exe = Thread(target=self.read_camera_loop,
                               args=(self.stop_flag,),
                               daemon=True)
        self.loop_exe.start()

    def assign_done(self):
        """Set default camera after assign_caps is done
        """
        logger.info(f"Assign cameras completed. Found {self.caps}")

        init_id = ConfigManager().config["camera_id"]

        # pick first camera available if camera in config not found
        if init_id not in self.caps:
            self.curr_id = list(self.caps.keys())[0]
        else:
            self.curr_id = init_id

        logger.info(f"Try to use camera {self.curr_id}")
        self.pick_camera(self.curr_id)
        self.assign_done_flag.set()

    def pick_camera(self, new_id: int) -> None:
        """Open only one camera and release all others.

        Args:
            new_id (int): camera id to open
        """

        logger.info(f"Pick camera {new_id}, Releasing others...")

        if new_id not in self.caps:
            logger.error(f"Camera {new_id} not found")
            return

        with self.lock:
            self.generation += 1
            self.frame_buffers["raw"] = Frame(-1, self.generation, self.placeholder)
            self.curr_id = self.pending_camera = new_id

    def _select_camera(self, new_id):
        for cam_id, _ in self.caps.items():
            if cam_id == new_id:
                if self.caps[new_id] is not None:
                    continue
                utils.open_camera(self.caps, cam_id)
            else:
                if self.caps[cam_id] is not None:
                    self.caps[cam_id].release()
                self.caps[cam_id] = None

    def release_all_cameras(self):
        if self.caps is not None:
            for cam_id, _ in self.caps.items():
                if self.caps[cam_id] is not None:
                    self.caps[cam_id].release()
                self.caps[cam_id] = None

    def read_camera_loop(self, stop_flag) -> None:
        logger.info("Threadcamera main_loop started.")

        while not stop_flag.is_set():
            if self.curr_id is None:
                time.sleep(1)
                continue

            if not self.assign_done_flag.is_set():
                time.sleep(1)
                continue

            with self.lock:
                generation = self.generation
                camera_id = self.curr_id
                requested = self.pending_camera
                self.pending_camera = None
            # Only the capture thread opens, reads and releases devices.
            if requested is not None:
                self._select_camera(requested)
            camera = self.caps.get(camera_id)
            if camera is None:
                stop_flag.wait(1)
                continue
            ret, frame = camera.read()
            if not ret:
                logger.error("No frame returned")
                stop_flag.wait(1)
                continue
            self.sequence += 1
            cv2.waitKey(1)

            frame.flags.writeable = False
            h, w, _ = frame.shape

            # Trim image
            if h != ConfigManager().config["fix_height"] or w != ConfigManager(
            ).config["fix_width"]:
                target_width = int(h * 4 / 3)
                if w > target_width:
                    trim_width = w - target_width
                    trim_left = trim_width // 2
                    trim_right = trim_width - trim_left
                    frame = frame[:, trim_left:-trim_right, :]
                frame = cv2.resize(frame,
                                   (ConfigManager().config["fix_width"],
                                    ConfigManager().config["fix_height"]))
            frame = cv2.flip(frame, 1)
            # cvtColor owns a fresh buffer. Never recycle it while readers hold it.
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            rgb.setflags(write=False)
            with self.lock:
                if self.generation == generation:
                    self.frame_buffers["raw"] = Frame(self.sequence, generation, rgb)

        return

    def leave(self):
        pass

    def destroy(self):
        logger.info("Destroying Threadcamera")
        self.stop_flag.set()
        self.assign_exe.join()
        self.loop_exe.join()

        # Release all cameras
        self.release_all_cameras()
        self.frame_buffers = None
        self.caps = None

        logger.info("Threadcamera destroyed")
