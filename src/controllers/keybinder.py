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
import math
import time

import pydirectinput
import win32api

import src.shape_list as shape_list
from src.config_manager import ConfigManager
from src.controllers.mouse_controller import MouseController
from src.singleton_meta import Singleton

logger = logging.getLogger("Keybinder")

# disable lag
pydirectinput.PAUSE = 0
pydirectinput.FAILSAFE = False


class Keybinder(metaclass=Singleton):

    def __init__(self) -> None:
        logger.info("Intialize Keybinder singleton")
        self.repeats = {}
        self.pending_hold = None
        self.top_count = 0
        self.triggered = False
        self.start_hold_ts = math.inf
        self.held_keys = set()
        self.held_buttons = set()
        self.blocked = set()
        self.check_initial = False
        self.is_started = False
        self.last_know_keybinds = {}
        self.last_key_press_time = {}  # Track last key press time for throttling

    def start(self):
        if not self.is_started:
            logger.info("Start Keybinder singleton")
            self.init_states()
            self.screen_w, self.screen_h = pydirectinput.size()
            self.monitors = self.get_monitors()
            self.is_started = True

    def init_states(self) -> None:
        """Re initializes the state of the keybinder.
           If new keybinds are added.
        """
        self.cancel_timers()
        # Preserve existing key states to avoid releasing held keys
        old_key_states = getattr(self, 'key_states', {})
        
        # keep states for all registered keys.
        self.key_states = {}
        for _, v in (ConfigManager().mouse_bindings |
                     ConfigManager().keyboard_bindings).items():
            state_name = v[0] + "_" + v[1]
            # Preserve existing state if it exists, otherwise default to False
            self.key_states[state_name] = old_key_states.get(state_name, False)
        
        # Only reset throttle timing if not already initialized
        if not hasattr(self, 'last_key_press_time'):
            self.last_key_press_time = {}
            
        self.last_know_keybinds = copy.deepcopy(
            (ConfigManager().mouse_bindings |
             ConfigManager().keyboard_bindings))

    def get_monitors(self) -> list[dict]:
        out_list = []
        monitors = win32api.EnumDisplayMonitors()
        for i, (_, _, loc) in enumerate(monitors):
            mon_info = {}
            mon_info["id"] = i
            mon_info["x1"] = loc[0]
            mon_info["y1"] = loc[1]
            mon_info["x2"] = loc[2]
            mon_info["y2"] = loc[3]
            mon_info["center_x"] = (loc[0] + loc[2]) // 2
            mon_info["center_y"] = (loc[1] + loc[3]) // 2
            out_list.append(mon_info)

        return out_list

    def get_curr_monitor(self):

        x, y = pydirectinput.position()
        for mon_id, mon in enumerate(self.monitors):
            if x >= mon["x1"] and x <= mon["x2"] and y >= mon[
                    "y1"] and y <= mon["y2"]:
                return mon_id
        #raise Exception("Monitor not found")
        return 0

    def mouse_action(self, val, action, thres, mode) -> None:
        state_name = "mouse_" + action

        if val > thres and not self.key_states[state_name]:
            pydirectinput.click(button=action)
            self.key_states[state_name] = True
            if not self.held_buttons:
                self.start_hold_ts = time.perf_counter()
                self.pending_hold = action
        elif val < thres and self.key_states[state_name]:
            self.key_states[state_name] = False
            if self.pending_hold == action:
                self.pending_hold = None
            if action in self.held_buttons:
                pydirectinput.mouseUp(button=action)
                self.held_buttons.remove(action)

    def release_all(self, check_initial=True):
        self.cancel_timers()
        for key in self.held_keys:
            pydirectinput.keyUp(key)
        for button in self.held_buttons:
            pydirectinput.mouseUp(button=button)
        self.held_keys.clear()
        self.held_buttons.clear()
        self.last_key_press_time.clear()
        self.key_states = dict.fromkeys(self.key_states, False)
        self.blocked.clear()
        self.check_initial = check_initial

    def keyboard_action(self, val, keysym, thres, mode, hold_mode=True, throttle_time_ms=200.0):

        state_name = "keyboard_" + keysym
        current_state = self.key_states.get(state_name, False)
        
        # Ensure hold_mode is a boolean (handle string "True"/"False" from JSON)
        if isinstance(hold_mode, str):
            hold_mode = hold_mode.lower() == "true"
        hold_mode = bool(hold_mode)

        if hold_mode:
            # Hold mode: keep key pressed while gesture is above threshold
            if not current_state and val > thres:
                logger.info(f"HOLD keyDown: {keysym}, val={val:.3f}, thres={thres:.3f}")
                pydirectinput.keyDown(keysym)
                self.held_keys.add(keysym)
                self.key_states[state_name] = True

            elif current_state and val < thres:
                logger.info(f"HOLD keyUp: {keysym}, val={val:.3f}, thres={thres:.3f}")
                pydirectinput.keyUp(keysym)
                self.held_keys.discard(keysym)
                self.key_states[state_name] = False
        else:
            if val > thres:
                self.repeats[keysym] = throttle_time_ms
            else:
                self.repeats.pop(keysym, None)
                self.key_states[state_name] = False

    def cancel_timers(self):
        self.repeats.clear()
        self.pending_hold = None

    def tick_timers(self):
        if not self.repeats and self.pending_hold is None:
            return
        if not MouseController().is_active.get():
            self.cancel_timers()
            return
        now = time.perf_counter()
        if self.pending_hold is not None and (
                (now - self.start_hold_ts) * 1000 >= ConfigManager().config["hold_trigger_ms"]):
            pydirectinput.mouseDown(button=self.pending_hold)
            self.held_buttons.add(self.pending_hold)
            self.pending_hold = None
        for key, interval in self.repeats.items():
            previous = self.last_key_press_time.get(key, -math.inf)
            if (now - previous) * 1000 >= interval:
                pydirectinput.press(key)
                self.last_key_press_time[key] = now
                self.key_states["keyboard_" + key] = True

    def act(self, blendshape_values) -> dict:
        """Trigger devices action base on blendshape values

        Args:
            blendshape_values (npt.ArrayLike): blendshape values from tflite model

        Returns:
            dict: debug states
        """

        if blendshape_values is None:
            return

        if (ConfigManager().mouse_bindings |
                ConfigManager().keyboard_bindings) != self.last_know_keybinds:
            self.init_states()

        if self.check_initial:
            self.blocked = {name for name, binding in self.last_know_keybinds.items()
                            if name in shape_list.blendshape_indices and
                            blendshape_values[shape_list.blendshape_indices[name]] > binding[2]}
            self.check_initial = False

        # Pause takes precedence over every other command on this result.
        for name, binding in ConfigManager().mouse_bindings.items():
            if binding[1] != "pause" or name not in shape_list.blendshape_indices:
                continue
            value = blendshape_values[shape_list.blendshape_indices[name]]
            if value < binding[2]:
                self.blocked.discard(name)
            elif value > binding[2] and name not in self.blocked:
                MouseController().toggle_active()
                self.blocked.add(name)
                return

        if not MouseController().is_active.get():
            return

        for shape_name, v in self.last_know_keybinds.items():
            if shape_name not in shape_list.blendshape_names:
                continue
            # Handle backward compatibility: old bindings have 4 elements, new ones have 6
            if len(v) >= 6:
                device, action, thres, mode, hold_mode, throttle_time_ms = v[:6]
            else:
                device, action, thres, mode = v
                hold_mode = True  # Default to hold mode for backward compatibility
                throttle_time_ms = 200.0  # Default throttle time

            # Get blendshape value
            idx = shape_list.blendshape_indices[shape_name]
            val = blendshape_values[idx]

            if shape_name in self.blocked:
                if val < thres:
                    self.blocked.remove(shape_name)
                continue

            if device == "mouse" and action == "pause":
                continue

            if device == "mouse":

                if action == "reset":
                    state_name = "mouse_" + action
                    if (val > thres) and (self.key_states[state_name] is
                                          False):
                        mon_id = self.get_curr_monitor()
                        if mon_id is None:
                            return

                        pydirectinput.moveTo(
                            self.monitors[mon_id]["center_x"],
                            self.monitors[mon_id]["center_y"])
                        self.key_states[state_name] = True
                    elif (val < thres) and (self.key_states[state_name] is
                                            True):
                        self.key_states[state_name] = False

                elif action == "cycle":
                    state_name = "mouse_" + action
                    if (val > thres) and (self.key_states[state_name] is
                                          False):
                        mon_id = self.get_curr_monitor()
                        next_mon_id = (mon_id + 1) % len(self.monitors)
                        pydirectinput.moveTo(
                            self.monitors[next_mon_id]["center_x"],
                            self.monitors[next_mon_id]["center_y"])
                        self.key_states[state_name] = True
                    elif (val < thres) and (self.key_states[state_name] is
                                            True):
                        self.key_states[state_name] = False

                else:
                    self.mouse_action(val, action, thres, mode)

            elif device == "keyboard":
                self.keyboard_action(val, action, thres, mode, hold_mode, throttle_time_ms)

    def destroy(self):
        """Destroy the keybinder"""
        return
