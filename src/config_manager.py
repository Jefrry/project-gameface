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


class DamagedProfile(ValueError):
    """Startup needs an explicit choice before input can be enabled."""


class SaveCancelled(OSError):
    """The interface already explained the error and the user declined retry."""


class ConfigManager(metaclass=Singleton):

    on_save_error = None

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
        with self.storage.write_operation():
            self.settings = self.storage.open_settings()
            self.profile_ids = self.storage.list_profiles()
        self.active_profile_id = None

    def _save(self, operation, *args):
        while True:
            try:
                return operation(*args)
            except FileExistsError:
                raise
            except OSError as error:
                if self.on_save_error is None:
                    raise
                logger.exception("Could not save profile data")
                if not self.on_save_error(error, self.storage.root):
                    raise SaveCancelled() from error

    def update_settings(self, **changes):
        settings = {**self.settings, **changes}
        self._save(self.storage.write_settings, settings)
        self.settings = settings

    def start(self, *, replacement=None):
        if not self.is_started:
            logger.info("Start ConfigManager singleton")
            if replacement is None:
                self._load_saved_profile()
            else:
                self.load_profile(replacement, remember=True)
            self.is_started = True

    def _load_saved_profile(self):
        active = self.settings.get("active_profile_id")
        name = next((name for name, uid in self.profile_ids.items() if uid == active), None)
        if name is None:
            raise DamagedProfile()
        try:
            self.load_profile(name)
        except ValueError as error:
            raise DamagedProfile(name) from error

    def recovery_profiles(self):
        for name in self.list_profile():
            uid = self.profile_ids[name]
            if uid == self.settings.get("active_profile_id"):
                continue
            try:
                self.storage.read_current_profile(uid)
            except ValueError:
                continue
            yield name

    def list_profile(self) -> list:
        return sorted(self.profile_ids, key=lambda name: (name != "default", name))

    def import_profiles(self, folder: Path):
        def import_and_refresh():
            with self.storage.write_operation():
                report = self.storage.import_profiles(folder)
                self.profile_ids = self.storage.list_profiles()
                self.settings = self.storage.open_settings()
                if self.settings["active_profile_id"] != self.active_profile_id:
                    self._load_saved_profile()
                return report

        return self._save(import_and_refresh)

    def remove_profile(self, profile_name):
        logger.info(f"Remove profile {profile_name}")
        profile_id = self.profile_ids[profile_name]
        if profile_id == self.active_profile_id:
            raise OSError("Switch profiles before removing the active profile")
        self._save(self.storage.remove_profile, profile_id)
        del self.profile_ids[profile_name]

    def add_profile(self):
        # Random name base on local timestamp
        new_profile_name = "profile_z" + str(hex(int(time.time() * 1000)))[2:]
        logger.info(f"Add profile {new_profile_name}")
        self.profile_ids[new_profile_name] = self._save(self.storage.create_profile, new_profile_name)
        return new_profile_name

    def rename_profile(self, old_profile_name: str, new_profile_name: str):
        profile_id = self.profile_ids[old_profile_name]
        self._save(self.storage.rename_profile, profile_id, new_profile_name)
        del self.profile_ids[old_profile_name]
        self.profile_ids[new_profile_name] = profile_id
        if self.active_profile_id == profile_id:
            self.curr_profile_name.set(new_profile_name)

    def load_profile(self, profile_name: str, *, remember=False):
        logger.info("Loading profile: %s", profile_name)
        profile_id = self.profile_ids[profile_name]
        config, mouse_bindings, keyboard_bindings = self.storage.read_current_profile(profile_id)

        if remember:
            self.update_settings(active_profile_id=profile_id)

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
        try:
            self.load_profile(profile_name, remember=True)
        except SaveCancelled:
            return False
        return True

    # ------------------------------- BASIC CONFIG ------------------------------- #

    def set_temp_config(self, field: str, value):
        logger.info(f"Setting {field} to {value}")
        self.temp_config[field] = value
        self.unsave_configs = True

    def _save_current(self, filename, data):
        try:
            self._save(self.storage.write_profile_file, self.active_profile_id, filename, data)
        except SaveCancelled:
            # The controls already reflect these live changes. Keep them marked unsaved.
            return False
        return True

    def apply_config(self):
        logger.info("Applying config")
        self.config = copy.deepcopy(self.temp_config)
        self.unsave_configs = not self._save_current(CURSOR, self.config)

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
        self.unsave_mouse_bindings = not self._save_current(
            MOUSE_BINDINGS, self.mouse_bindings)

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
        self.unsave_keyboard_bindings = not self._save_current(
            KEYBOARD_BINDINGS, self.keyboard_bindings)

    # ---------------------------------------------------------------------------- #
    def apply_all(self):
        self.apply_config()
        self.apply_mouse_bindings()
        self.apply_keyboard_bindings()

    def destroy(self):
        logger.info("Destory")
