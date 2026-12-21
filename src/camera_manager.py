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
import threading
import time
from threading import Thread
from typing import NamedTuple, Optional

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


def banner_background(name, icon_x):
    # Keep only the original icon and tint. The canvas supplies the caption.
    image = cv2.imread(resource_path(f"assets/images/overlays/{name}.png"))
    banner = np.empty((108, 640, 3), dtype=np.uint8)
    banner[:] = image[0, 0, ::-1]
    banner[:, 32:80] = image[:108, icon_x:icon_x + 48, ::-1]
    return banner


class Frame(NamedTuple):
    number: int
    generation: int
    image: np.ndarray
    captured_at: Optional[float] = None
    offline: bool = False
    retry_at: Optional[float] = None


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

        self.preview_status = None
        self.banner_size = (640, 480)
        self.banners = {
            "active": banner_background("active", 112),
            "paused": banner_background("disabled", 106),
            "missing": banner_background("face_not_detected", 142),
        }

        self.preview_banners = self.banners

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

    def recover(self, frame: Frame) -> Frame:
        return self.thread_cameras.recover(frame)

    def get_raw_frame(self):
        return self.latest_frame().image

    def set_preview_target(self, generation, track_loc):
        self.preview_target = generation, track_loc

    def get_debug_frame(self):
        frame = self.latest_frame()
        if not self.is_active:
            self.preview_status = None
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

        if frame.offline:
            status = "offline"
        elif not active:
            status = "paused"
        elif point is None:
            status = "missing"
        else:
            status = "active"

        key = (frame.generation, frame.number, status, point, center)
        self.preview_status = status
        if key != self.preview_key:
            preview = frame.image.copy()
            height, width = preview.shape[:2]
            if self.banner_size != (width, height):
                # Match the proportion of the 108 px strip on the 480 px preview.
                size = (width, max(1, round(height * 108 / 480)))
                self.preview_banners = {
                    name: cv2.resize(image, size) for name, image in self.banners.items()
                }
                self.banner_size = (width, height)
            banner = self.preview_banners["missing" if status == "offline" else status]
            strip = preview[:banner.shape[0]]
            cv2.addWeighted(strip, 0.3, banner, 0.7, 0, dst=strip)
            if center:
                cv2.line(preview, center, point, (0, 255, 0), 3)
                cv2.circle(preview, point, 6, (255, 0, 0), -1)
            elif point:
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
        self.retired = None
        self.stop_flag = threading.Event()
        self.assign_done_flag = threading.Event()
        self.frame_buffers = frame_buffers

        # Open all cameras
        self.caps = {}

        self.assign_exe = Thread(target=utils.assign_caps_queue,
                                 args=(self.caps, self.assign_done,
                                       MAX_SEARCH_CAMS),
                                 daemon=True)
        # Decide what camera to use
        self.curr_id = None  #ConfigManager().config["camera_id"]
        logger.info(f"Found default camera_id {self.curr_id}")

        self.assign_exe.start()
        self._start_worker()

    def _start_worker(self):
        self.loop_exe = Thread(target=self._run,
                               args=(self.stop_flag, self.caps),
                               daemon=True)
        self.loop_exe.start()

    def assign_done(self):
        """Set default camera after assign_caps is done
        """
        logger.info(f"Assign cameras completed. Found {self.caps}")

        init_id = ConfigManager().config["camera_id"]

        # pick first camera available if camera in config not found
        if not self.caps:
            self.caps[init_id] = None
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
            self.frame_buffers["raw"] = Frame(
                -1, self.generation, self.placeholder, retry_at=time.perf_counter() + 2)
            self.curr_id = self.pending_camera = new_id

    def _invalidate(self):
        if not self.frame_buffers["raw"].offline:
            self.generation += 1
        self.frame_buffers["raw"] = Frame(
            -1, self.generation, self.placeholder, offline=True,
            retry_at=time.perf_counter() + 2)

    def recover(self, frame):
        with self.lock:
            if self.frame_buffers["raw"] is not frame:
                return self.frame_buffers["raw"]
            self._invalidate()
            # A native read may never return. Never release its handle from
            # another thread, and allow at most one stranded reader.
            if self.retired is None or not self.retired.is_alive():
                self.stop_flag.set()
                self.retired = self.loop_exe
                self.caps = dict.fromkeys(self.caps)
                self.stop_flag = threading.Event()
                self._start_worker()
            elif not frame.offline:
                self.pending_camera = self.curr_id
            return self.frame_buffers["raw"]

    def _run(self, stop_flag, caps):
        try:
            self.read_camera_loop(stop_flag, caps)
        finally:
            for camera in caps.values():
                if camera is not None:
                    camera.release()

    def read_camera_loop(self, stop_flag, caps=None) -> None:
        caps = self.caps if caps is None else caps
        while not stop_flag.is_set():
            if not self.assign_done_flag.wait(.1):
                continue
            with self.lock:
                if stop_flag.is_set():
                    break
                generation = self.generation
                camera_id = self.curr_id
                requested = self.pending_camera
                self.pending_camera = None
                reopen = self.frame_buffers["raw"].offline
            if requested is not None:
                for other, device in caps.items():
                    if device is not None and (other != requested or reopen):
                        device.release()
                        caps[other] = None

            camera = caps.get(camera_id)
            if camera is None:
                camera = caps[camera_id] = utils.open_camera(camera_id)
                if camera is None:
                    with self.lock:
                        if generation == self.generation and caps is self.caps:
                            self._invalidate()
                    stop_flag.wait(.5)
                    continue
            if stop_flag.is_set():
                break
            try:
                ret, frame = camera.read()
            except cv2.error:
                ret = False
            captured_at = time.perf_counter()
            if not ret or frame is None:
                with self.lock:
                    if generation == self.generation and caps is self.caps:
                        self._invalidate()
                camera.release()
                caps[camera_id] = None
                if reopen:
                    stop_flag.wait(.5)
                continue
            with self.lock:
                if caps is not self.caps:
                    break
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
                if self.generation == generation and caps is self.caps:
                    self.frame_buffers["raw"] = Frame(self.sequence, generation, rgb, captured_at)

        return

    def leave(self):
        pass

    def destroy(self):
        logger.info("Destroying Threadcamera")
        self.stop_flag.set()
        self.assign_exe.join()
        self.loop_exe.join(timeout=1)
        logger.info("Threadcamera destroyed")
