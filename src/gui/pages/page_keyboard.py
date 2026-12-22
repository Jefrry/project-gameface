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
import math
import tkinter as tk
import uuid
from functools import partial

import customtkinter
from PIL import Image
from src.utils.paths import resource_path

import src.shape_list as shape_list
from src.config_manager import ConfigManager
from src.detectors import FaceMesh
from src.gesture_indicators import GestureIndicators
from src.localization import Localization
from src.gui.balloon import Balloon
from src.gui.dropdown import Dropdown
from src.gui.frames.safe_disposable_frame import SafeDisposableFrame, SafeDisposableScrollableFrame

logger = logging.getLogger("PageKeyboard")

DEFAULT_TRIGGER_TYPE = "hold"
LIGHT_RED = "#F95245"
RED = "#E94235"
LIGHT_BLUE = "#FBFBFF"
BLUE = "#1A73E8"
PAD_X = 40
DIV_WIDTH = 240
HELP_ICON_SIZE = (18, 18)
A_BUTTON_SIZE = (96, 48)
BIN_ICON_SIZE = (24, 24)


class FrameSelectKeyboard(SafeDisposableScrollableFrame):

    def __init__(
        self,
        master,
        localization: Localization,
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self.localization = localization
        self.indicators = GestureIndicators(
            self, lambda: FaceMesh().get_blendshapes(), shape_list.blendshape_indices)

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        # Float UIs
        self.shared_info_balloon = Balloon(
            self, image_path=resource_path("assets/images/balloon.png"))
        self.shared_dropdown = Dropdown(
            self,
            dropdown_items=shape_list.available_gestures,
            width=DIV_WIDTH,
            callback=self.dropdown_callback,
            localization=localization)

        self.help_icon = customtkinter.CTkImage(
            Image.open(resource_path("assets/images/help.png")).resize(HELP_ICON_SIZE),
            size=HELP_ICON_SIZE)

        self.a_button_image = customtkinter.CTkImage(
            Image.open(resource_path("assets/images/a_button.png")).resize(A_BUTTON_SIZE),
            size=A_BUTTON_SIZE)

        self.blank_a_button_image = customtkinter.CTkImage(Image.open(
            resource_path("assets/images/blank_a_button.png")).resize(A_BUTTON_SIZE),
                                                           size=A_BUTTON_SIZE)

        self.a_button_active_image = customtkinter.CTkImage(Image.open(
            resource_path("assets/images/a_button_active.png")).resize(A_BUTTON_SIZE),
                                                            size=A_BUTTON_SIZE)

        self.bin_image = customtkinter.CTkImage(
            Image.open(resource_path("assets/images/bin.png")).resize(BIN_ICON_SIZE),
            size=BIN_ICON_SIZE)

        self.next_empty_row = 0
        self.waiting_div = None
        self.slider_dragging = False

        # Divs
        self.divs = {}
        self.load_initial_keybinds()
        localization.subscribe(self.refresh_labels)

    def refresh_labels(self):
        self.shared_dropdown.refresh_labels(self.divs.values())
        for div in self.divs.values():
            self.refresh_row_labels(div)

    def refresh_row_labels(self, div):
        text = self.localization.text
        div["tips_label"].configure(text=text("gestures.threshold"))
        div["subtle_label"].configure(text=text("gestures.subtle"))
        div["exaggerated_label"].configure(text=text("gestures.exaggerated"))
        div["hold_mode_checkbox"].configure(text=text("keyboard.hold"))
        div["throttle_time_label"].configure(text=text("keyboard.interval"))
        div["interval_error"].configure(text=text("keyboard.invalid_interval"))
        self.show_key_status(div, div["key_status"])

    def show_key_status(self, div, status):
        div["key_status"] = status
        div["key_message"].configure(
            text=self.localization.text(f"keyboard.{status}") if status else "",
            text_color=BLUE if status == "waiting" else RED)

    def load_initial_keybinds(self):
        """Load default from config and set the UI
        """
        for gesture_name, bind_info in ConfigManager().keyboard_bindings.items(
        ):
            div_name = f"div_{self.next_empty_row}"

            div = self.create_div(self.next_empty_row, div_name, gesture_name,
                                  bind_info)

            div["entry_field"].configure(image=self.blank_a_button_image)
            self.shared_dropdown.disable_item(gesture_name)
            self.divs[div_name] = div
            self.next_empty_row += 1

        self.shared_dropdown.refresh_items()
        self.refresh_scrollbar()

    def add_blank_div(self):
        new_uuid = uuid.uuid1()
        div_name = f"div_{new_uuid}"
        logger.info(f"Add {div_name}")
        div = self.create_div(row=self.next_empty_row,
                              div_name=div_name,
                              gesture_name="None",
                              bind_info=["keyboard", "None", 0.5, "hold"])

        self.divs[div_name] = div
        self.next_empty_row += 1
        self.refresh_scrollbar()

    def remove_keybind(self, selected_key_action, selected_gesture):
        logger.info(f"Remove keyboard binding {selected_key_action}")
        ConfigManager().remove_temp_keyboard_binding(
            device="keyboard",
            key_action=selected_key_action,
            gesture=selected_gesture)
        ConfigManager().apply_keyboard_bindings()
        self.shared_dropdown.hide_dropdown()
        self.shared_dropdown.enable_item(selected_gesture)

    def bin_button_callback(self, div_name, event):
        div = self.divs[div_name]
        if self.waiting_div == div_name:
            self.cancel_key_capture()
        self.remove_div(div_name)
        self.remove_keybind(div["selected_key_action"], div["selected_gesture"])

        self.divs.pop(div_name)
        self.refresh_scrollbar()

    def remove_div(self, div_name):
        logger.info(f"Remove {div_name}")
        div = self.divs[div_name]

        for widget in div.values():
            if isinstance(widget, tk.Widget) and widget.master is self:
                widget.grid_forget()
                widget.destroy()

    def create_div(self, row: int, div_name: str, gesture_name: str,
                   bind_info: list):
        # Handle backward compatibility: old bindings have 4 elements, new ones have 6
        if len(bind_info) >= 6:
            _, key_action, thres, _, hold_mode, throttle_time_ms = bind_info[:6]
        else:
            _, key_action, thres, _ = bind_info
            hold_mode = True  # Default to hold mode for backward compatibility
            throttle_time_ms = 200.0  # Default throttle time in ms

        # Bin button
        remove_button = customtkinter.CTkButton(master=self,
                                                text="",
                                                hover=False,
                                                image=self.bin_image,
                                                fg_color="white",
                                                anchor="e",
                                                cursor="hand2",
                                                width=25)

        remove_button.cget("font").configure(size=18)
        remove_button.bind("<ButtonRelease-1>",
                           partial(self.bin_button_callback, div_name))

        remove_button.grid(row=row,
                           column=0,
                           padx=(142, 0),
                           pady=(18, 10),
                           sticky="nw")

        # Key entry
        field_txt = "" if key_action == "None" else key_action
        entry_field = customtkinter.CTkLabel(master=self,
                                             text=field_txt,
                                             image=self.a_button_image,
                                             width=A_BUTTON_SIZE[0],
                                             height=A_BUTTON_SIZE[1],
                                             cursor="hand2")
        entry_field.cget("font").configure(size=17)

        entry_field.bind(
            "<ButtonRelease-1>",
            partial(self.button_click_callback, div_name, entry_field))

        entry_field.bind("<KeyPress>", partial(self.wait_for_key, div_name, entry_field))
        entry_field.grid(row=row,
                         column=0,
                         padx=PAD_X,
                         pady=(10, 10),
                         sticky="nw")

        key_message = customtkinter.CTkLabel(self, text="")
        key_message.grid(row=row, column=0, padx=(184, 10), pady=(18, 10), sticky="nw")

        # Combobox
        drop = customtkinter.CTkOptionMenu(master=self,
                                           values=[self.shared_dropdown.gesture_label(gesture_name)],
                                           width=DIV_WIDTH,
                                           dynamic_resizing=False,
                                           state="disabled")
        drop.grid(row=row, column=0, padx=PAD_X, pady=(64, 10), sticky="nw")
        self.shared_dropdown.register_widget(drop, div_name)

        # Label ?
        tips_label = customtkinter.CTkLabel(master=self,
                                            image=self.help_icon,
                                            compound='right',
                                            text="",
                                            text_color="#5E5E5E",
                                            justify='left')
        tips_label.cget("font").configure(size=12)
        tips_label.grid(row=row,
                        column=0,
                        padx=PAD_X,
                        pady=(92, 10),
                        sticky="nw")
        self.shared_info_balloon.register_widget(
            tips_label, partial(self.localization.text, "gestures.hint"))

        # Volume bar
        volume_bar = customtkinter.CTkProgressBar(
            master=self,
            width=DIV_WIDTH,
        )

        self.indicators.watch(volume_bar)
        volume_bar.grid(row=row,
                        column=0,
                        padx=PAD_X,
                        pady=(122, 10),
                        sticky="nw")

        # Slider
        slider = customtkinter.CTkSlider(master=self,
                                         from_=1,
                                         to=100,
                                         width=DIV_WIDTH + 10,
                                         number_of_steps=100,
                                         command=partial(
                                             self.slider_drag_callback,
                                             div_name))
        slider.set(thres * 100)
        slider.bind("<Button-1>",
                    partial(self.slider_mouse_down_callback, div_name))
        slider.bind("<ButtonRelease-1>",
                    partial(self.slider_mouse_up_callback, div_name))

        slider.grid(row=row,
                    column=0,
                    padx=PAD_X - 5,
                    pady=(142, 10),
                    sticky="nw")

        scale = customtkinter.CTkFrame(self, width=DIV_WIDTH, height=28, fg_color="transparent")
        scale.grid(row=row, column=0, padx=PAD_X, pady=(158, 10), sticky="nw")
        scale.pack_propagate(False)
        scale_font = customtkinter.CTkFont(size=11)
        subtle_label = customtkinter.CTkLabel(scale, text="", text_color="#868686", font=scale_font)
        subtle_label.pack(side=tk.LEFT)
        exaggerated_label = customtkinter.CTkLabel(scale, text="", text_color="#868686", font=scale_font)
        exaggerated_label.pack(side=tk.RIGHT)

        # Hold mode checkbox
        hold_mode_var = tk.BooleanVar(value=hold_mode)
        hold_mode_checkbox = customtkinter.CTkCheckBox(
            master=self,
            text="",
            variable=hold_mode_var,
            command=partial(self.hold_mode_checkbox_callback, div_name))
        hold_mode_checkbox.cget("font").configure(size=12)
        hold_mode_checkbox.grid(row=row,
                                column=0,
                                padx=PAD_X,
                                pady=(182, 10),
                                sticky="nw")

        # Throttle time input (shown when hold mode is off)
        throttle_time_label = customtkinter.CTkLabel(
            master=self,
            text="", height=20,
            text_color="#5E5E5E",
            justify='left')
        throttle_time_label.cget("font").configure(size=12)
        throttle_time_label.grid(row=row,
                                 column=0,
                                 padx=PAD_X,
                                 pady=(208, 5),
                                 sticky="nw")

        throttle_time_entry = customtkinter.CTkEntry(
            master=self,
            width=100,
            placeholder_text="200")
        interval_text = str(throttle_time_ms)
        throttle_time_entry.insert(0, interval_text.removesuffix(".0"))
        throttle_time_entry.bind(
            "<KeyRelease>",
            partial(self.throttle_time_entry_callback, div_name))
        interval_error = customtkinter.CTkLabel(self, text="", text_color=RED)
        interval_error.grid(row=row, column=0, padx=(154, 10), pady=(228, 10), sticky="nw")
        interval_error.grid_remove()
        throttle_time_entry.grid(row=row,
                                 column=0,
                                 padx=PAD_X,
                                 pady=(228, 10),
                                 sticky="nw")

        div = {
            "scale": scale,
            "exaggerated_label": exaggerated_label,
            "key_message": key_message,
            "key_status": None,
            "interval_error": interval_error,
            "interval_ms": throttle_time_ms,
            "invalid_interval": False,
            "entry_field": entry_field,
            "combobox": drop,
            "tips_label": tips_label,
            "slider": slider,
            "threshold": thres,
            "volume_bar": volume_bar,
            "subtle_label": subtle_label,
            "hold_mode_checkbox": hold_mode_checkbox,
            "hold_mode_var": hold_mode_var,
            "throttle_time_label": throttle_time_label,
            "throttle_time_entry": throttle_time_entry,
            "selected_gesture": gesture_name,
            "selected_key_action": key_action,
            "remove_button": remove_button
        }

        self.refresh_row_labels(div)
        self.refresh_controls(div)
        return div

    @staticmethod
    def refresh_controls(div):
        has_key = div["selected_key_action"] != "None"
        bound = has_key and div["selected_gesture"] != "None"
        repeat = bound and not div["hold_mode_var"].get()

        def show(widget, visible):
            if visible:
                widget.grid()
            else:
                widget.grid_remove()

        show(div["combobox"], has_key)
        for name in ("slider", "volume_bar", "tips_label", "scale", "hold_mode_checkbox"):
            show(div[name], bound)
        show(div["throttle_time_label"], repeat)
        show(div["throttle_time_entry"], repeat)
        show(div["interval_error"], repeat and div["invalid_interval"])

    def set_new_keyboard_binding(self, div):

        # Remove keybind if set to invalid key
        if (div["selected_gesture"] == "None") or (div["selected_key_action"]
                                                   == "None"):
            logger.info(f"Remove keyboard binding {div['selected_key_action']}")
            ConfigManager().remove_temp_keyboard_binding(
                device="keyboard", key_action=div["selected_key_action"],
                gesture=div["selected_gesture"])

            ConfigManager().apply_keyboard_bindings()
            return

        # Set the keybinding
        ConfigManager().set_temp_keyboard_binding(
            device="keyboard",
            key_action=div["selected_key_action"],
            gesture=div["selected_gesture"],
            threshold=div["threshold"],
            trigger_type=DEFAULT_TRIGGER_TYPE,
            hold_mode=div["hold_mode_var"].get(),
            throttle_time_ms=div["interval_ms"])
        ConfigManager().apply_keyboard_bindings()

    def wait_for_key(self, div_name: str, entry_button, keydown: tk.Event):
        """Wait for user to press any key then set the config
        """
        if self.waiting_div != div_name:
            return

        div = self.divs[div_name]

        keydown_txt = keydown.keysym.lower() if isinstance(
            keydown, tk.Event) else keydown
        logger.info(f"Key press: <{div_name}> {keydown_txt}")

        pydirectinput_key = shape_list.keyboard_keys.get(keydown_txt)
        self.cancel_key_capture()
        if pydirectinput_key is None:
            self.show_key_status(div, "unsupported")
        elif any(other is not div and other["selected_key_action"] == pydirectinput_key
                 for other in self.divs.values()):
            self.show_key_status(div, "duplicate")
        else:
            entry_button.configure(text=pydirectinput_key)
            entry_button.configure(image=self.blank_a_button_image)

            div["selected_key_action"] = pydirectinput_key
            self.refresh_controls(div)
            if div["selected_gesture"] != "None":
                self.set_new_keyboard_binding(div)

        self.refresh_scrollbar()

    def cancel_key_capture(self):
        if self.waiting_div is None:
            return
        div = self.divs[self.waiting_div]
        key = div["selected_key_action"]
        div["entry_field"].configure(
            text="" if key == "None" else key,
            image=self.a_button_image if key == "None" else self.blank_a_button_image)
        self.show_key_status(div, None)
        self.waiting_div = None

    def button_click_callback(self, div_name, entry_button, event):
        self.cancel_key_capture()
        self.show_key_status(self.divs[div_name], "waiting")

        entry_button.focus_set()

        entry_button.configure(text="")
        entry_button.configure(image=self.a_button_active_image)
        self.waiting_div = div_name

    def dropdown_callback(self, div_name: str, target_gesture: str):

        div = self.divs[div_name]

        # Release old item
        if div["selected_gesture"] != target_gesture:
            self.shared_dropdown.enable_item(div["selected_gesture"])
        div["selected_gesture"] = target_gesture
        div["combobox"].set(self.shared_dropdown.gesture_label(target_gesture))

        self.refresh_controls(div)
        self.set_new_keyboard_binding(div)
        self.refresh_scrollbar()

    def slider_drag_callback(self, div_name: str, new_value: str):
        """Update value when slider being drag
        """
        self.slider_dragging = True
        new_value = int(new_value)
        if div_name in self.divs:
            div = self.divs[div_name]
            if "entry_var" in div:
                div["entry_var"].set(new_value)

    def slider_mouse_down_callback(self, div_name: str, event):
        self.slider_dragging = True

    def slider_mouse_up_callback(self, div_name: str, event):

        self.slider_dragging = False
        div = self.divs[div_name]
        # Only a slider edit should replace the exact threshold stored in the profile.
        div["threshold"] = div["slider"].get() / 100
        self.set_new_keyboard_binding(div)

    def hold_mode_checkbox_callback(self, div_name: str):
        """Toggle throttle time input visibility based on hold mode checkbox"""
        div = self.divs[div_name]
        self.refresh_controls(div)
        self.set_new_keyboard_binding(div)
        self.refresh_scrollbar()

    def throttle_time_entry_callback(self, div_name: str, event):
        div = self.divs[div_name]
        entry = div["throttle_time_entry"]
        try:
            value = float(entry.get())
        except ValueError:
            value = 0
        div["invalid_interval"] = not math.isfinite(value) or value < 1
        self.refresh_controls(div)
        if div["invalid_interval"]:
            entry.configure(fg_color="#ee9e9d")
            return

        entry.configure(fg_color="white")
        if value != div["interval_ms"]:
            div["interval_ms"] = value
            self.set_new_keyboard_binding(div)

    def inner_refresh_profile(self):
        """Refresh the page divs to match the new profile
        """
        self.cancel_key_capture()
        # Remove old divs
        self.next_empty_row = 0
        for div_name, div in self.divs.items():
            self.remove_div(div_name)
        self.divs = {}

        # Create new divs form the new profile
        self.load_initial_keybinds()

    def enter(self):
        super().enter()
        self.indicators.start()

    def leave(self):
        super().leave()
        self.indicators.stop()
        self.cancel_key_capture()

    def destroy(self):
        self.indicators.stop()
        super().destroy()


class PageKeyboard(SafeDisposableFrame):

    def __init__(self, master, localization: Localization, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_rowconfigure(3, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.is_active = False
        self.grid_propagate(False)
        self.bind_id_leave = None

        # Top label.
        self.top_label = customtkinter.CTkLabel(master=self,
                                                text="")
        self.top_label.cget("font").configure(size=24)
        self.top_label.grid(row=0,
                            column=0,
                            padx=20,
                            pady=5,
                            sticky="nw",
                            columnspan=1)

        # Description.
        des_label = customtkinter.CTkLabel(master=self,
                                           text="",
                                           wraplength=600,
                                           justify=tk.LEFT)  #
        des_label.cget("font").configure(size=14)
        des_label.grid(row=1, column=0, padx=20, pady=(10, 12), sticky="nw")

        # Inner frame
        self.inner_frame = FrameSelectKeyboard(
            self, localization, logger_name="FrameSelectKeyboard")
        self.inner_frame.grid(row=3, column=0, padx=5, pady=5, sticky="nswe")

        # Add binding
        self.add_binding_button = customtkinter.CTkButton(
            master=self,
            text="",
            fg_color="white",
            text_color=BLUE,
            command=self.inner_frame.add_blank_div)
        self.add_binding_button.grid(row=2,
                                     column=0,
                                     padx=5,
                                     pady=5,
                                     sticky="nw")

        def refresh():
            self.top_label.configure(text=localization.text("menu.keyboard"))
            des_label.configure(text=localization.text("keyboard.description"))
            self.add_binding_button.configure(text=localization.text("keyboard.add"))

        localization.subscribe(refresh)
        refresh()

    def enter(self):
        super().enter()
        self.inner_frame.enter()

        # Hide dropdown when mouse leave the frame
        self.bind_id_leave = self.bind(
            "<Leave>", self.inner_frame.shared_dropdown.hide_dropdown)

    def refresh_profile(self):
        self.inner_frame.inner_refresh_profile()

    def leave(self):
        super().leave()
        self.inner_frame.leave()
        self.unbind("<Leave>", self.bind_id_leave)

        self.inner_frame.shared_dropdown.hide_dropdown()

    def destroy(self):
        super().destroy()
        self.inner_frame.destroy()
