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

import copy
import logging
import time
import tkinter as tk
from pathlib import Path

from src.profile_storage import CURSOR, KEYBOARD_BINDINGS, MOUSE_BINDINGS, ProfileStorage
from src.singleton_meta import Singleton
from src.utils.paths import resource_path


VERSION = "0.6.1"

logger = logging.getLogger("ConfigManager")


class ConfigManager(metaclass=Singleton):

    def __init__(self):
        logger.info("Intialize ConfigManager singleton")
        self.version = VERSION
        self.unsave_configs = False
        self.unsave_mouse_bindings = False
        self.unsave_keyboard_bindings = False
        self.config = None
        self.before_profile_change = None
        self.after_profile_change = None

        # Load config
        self.curr_profile_name = tk.StringVar()
        self.is_started = False

        self.storage = ProfileStorage(Path(resource_path("configs/default")))
        self.settings = self.storage.open_settings()
        self.profile_ids = self.storage.list_profiles()
        self.active_profile_id = None

    def update_settings(self, **changes):
        settings = {**self.settings, **changes}
        self.storage.write_settings(settings)
        self.settings = settings

    def start(self):
        if not self.is_started:
            logger.info("Start ConfigManager singleton")
            active = self.settings["active_profile_id"]
            self.load_profile(next(name for name, uid in self.profile_ids.items() if uid == active))
            self.is_started = True

    def list_profile(self) -> list:
        return sorted(self.profile_ids)

    def remove_profile(self, profile_name):
        logger.info(f"Remove profile {profile_name}")
        profile_id = self.profile_ids[profile_name]
        if profile_id == self.active_profile_id:
            raise OSError("Switch profiles before removing the active profile")
        self.storage.remove_profile(profile_id)
        del self.profile_ids[profile_name]

    def add_profile(self):
        # Random name base on local timestamp
        new_profile_name = "profile_z" + str(hex(int(time.time() * 1000)))[2:]
        logger.info(f"Add profile {new_profile_name}")
        self.profile_ids[new_profile_name] = self.storage.create_profile(new_profile_name)

    def rename_profile(self, old_profile_name: str, new_profile_name: str):
        profile_id = self.profile_ids[old_profile_name]
        self.storage.rename_profile(profile_id, new_profile_name)
        del self.profile_ids[old_profile_name]
        self.profile_ids[new_profile_name] = profile_id
        if self.active_profile_id == profile_id:
            self.curr_profile_name.set(new_profile_name)

    def load_profile(self, profile_name: str):
        logger.info("Loading profile: %s", profile_name)
        profile_id = self.profile_ids[profile_name]
        config, mouse_bindings, keyboard_bindings = self.storage.read_profile(profile_id)

        previous_config = self.config
        if self.before_profile_change:
            self.before_profile_change()
        self.active_profile_id = profile_id
        self.config = config
        self.mouse_bindings = mouse_bindings
        self.keyboard_bindings = keyboard_bindings
        self.temp_config = copy.deepcopy(self.config)
        self.temp_mouse_bindings = copy.deepcopy(self.mouse_bindings)
        self.temp_keyboard_bindings = copy.deepcopy(self.keyboard_bindings)

        if self.after_profile_change:
            self.after_profile_change(previous_config)
        self.curr_profile_name.set(profile_name)

    def switch_profile(self, profile_name: str) -> bool:
        logger.info(f"Switching to profile: {profile_name}")
        self.load_profile(profile_name)
        # The profile is already active even if saving the preference fails.
        try:
            self.update_settings(active_profile_id=self.active_profile_id)
        except OSError:
            logger.exception("Could not save the selected profile")
            return False
        return True

    # ------------------------------- BASIC CONFIG ------------------------------- #

    def set_temp_config(self, field: str, value):
        logger.info(f"Setting {field} to {value}")
        self.temp_config[field] = value
        self.unsave_configs = True

    def write_config_file(self):
        self.storage.write_profile_file(
            self.active_profile_id, CURSOR, self.config)

    def apply_config(self):
        logger.info("Applying config")
        self.config = copy.deepcopy(self.temp_config)
        self.write_config_file()
        self.unsave_configs = False

    # ------------------------------ MOUSE BINDINGS CONFIG ----------------------------- #

    def set_temp_mouse_binding(self, gesture, device: str, action: str,
                               threshold: float, trigger_type: str):

        logger.info(
            "setting keybind for gesture: %s, device: %s, key: %s, threshold: %s, trigger_type: %s",
            gesture, device, action, threshold, trigger_type)

        # Remove duplicate keybinds
        self.remove_temp_mouse_binding(device, action)

        # Assign
        self.temp_mouse_bindings[gesture] = [
            device, action, float(threshold), trigger_type
        ]
        self.unsave_mouse_bindings = True

    def remove_temp_mouse_binding(self, device: str, action: str):
        logger.info(
            f"remove_temp_mouse_binding for device: {device}, key: {action}")
        out_keybinds = {}
        for key, vals in self.temp_mouse_bindings.items():
            if (device == vals[0]) and (action == vals[1]):
                continue
            out_keybinds[key] = vals
        self.temp_mouse_bindings = out_keybinds
        self.unsave_mouse_bindings = True

    def apply_mouse_bindings(self):
        logger.info("Applying keybinds")
        self.mouse_bindings = copy.deepcopy(self.temp_mouse_bindings)
        self.write_mouse_bindings_file()
        self.unsave_mouse_bindings = False

    def write_mouse_bindings_file(self):
        self.storage.write_profile_file(
            self.active_profile_id, MOUSE_BINDINGS, self.mouse_bindings)

    # ------------------------------ KEYBOARD BINDINGS CONFIG ----------------------------- #

    def set_temp_keyboard_binding(self, device: str, key_action: str,
                                  gesture: str, threshold: float,
                                  trigger_type: str, hold_mode: bool = True,
                                  throttle_time_ms: float = 200.0):
        logger.info(
            "setting keybind for gesture: %s, device: %s, key: %s, threshold: %s, trigger_type: %s, hold_mode: %s, throttle_time_ms: %s",
            gesture, device, key_action, threshold, trigger_type, hold_mode, throttle_time_ms)

        # Remove duplicate keybinds
        self.remove_temp_keyboard_binding(device, key_action, gesture)

        # Assign - extended structure with hold_mode and throttle_time_ms
        self.temp_keyboard_bindings[gesture] = [
            device, key_action,
            float(threshold), trigger_type,
            bool(hold_mode), float(throttle_time_ms)
        ]
        self.unsave_keyboard_bindings = True

    def remove_temp_keyboard_binding(self,
                                     device: str,
                                     key_action: str = "None",
                                     gesture: str = "None"):
        """Remove binding from config by providing either key_action or gesture.
        """

        logger.info(
            f"remove_temp_keyboard_binding for device: {device}, key: {key_action} or gesture {gesture}"
        )

        out_keybinds = {}
        for ges, vals in self.temp_keyboard_bindings.items():
            if (gesture == ges):
                continue
            if (key_action == vals[1]):
                continue

            out_keybinds[ges] = vals

        self.temp_keyboard_bindings = out_keybinds

        self.unsave_keyboard_bindings = True
        return

    def apply_keyboard_bindings(self):
        logger.info("Applying keyboard bindings")

        self.keyboard_bindings = copy.deepcopy(self.temp_keyboard_bindings)
        self.write_keyboard_bindings_file()
        self.unsave_keyboard_bindings = False

    def write_keyboard_bindings_file(self):
        self.storage.write_profile_file(
            self.active_profile_id, KEYBOARD_BINDINGS, self.keyboard_bindings)

    # ---------------------------------------------------------------------------- #
    def apply_all(self):
        self.apply_config()
        self.apply_mouse_bindings()
        self.apply_keyboard_bindings()

    def destroy(self):
        logger.info("Destory")
