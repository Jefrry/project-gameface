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
import tkinter
from functools import partial

import customtkinter
import numpy as np
from PIL import Image
from src.utils.paths import resource_path

from src.config_manager import ConfigManager
from src.controllers import MouseController
from src.gui.balloon import Balloon
from src.localization import Localization
from src.gui.frames.safe_disposable_frame import SafeDisposableFrame, SafeDisposableScrollableFrame

logger = logging.getLogger("PageCursor")
HELP_ICON_SIZE = (18, 18)
MAX_HOLD_TRIG = 5000


class FrameSelectGesture(SafeDisposableFrame):

    def __init__(
        self,
        master,
        localization: Localization,
        **kwargs,
    ):
        super().__init__(master, **kwargs)

        self.grid_columnconfigure(1, weight=1)
        self.slider_dragging = False
        self.help_icon = customtkinter.CTkImage(
            Image.open(resource_path("assets/images/help.png")).resize(HELP_ICON_SIZE),
            size=HELP_ICON_SIZE)

        self.shared_info_balloon = Balloon(
            self, image_path=resource_path("assets/images/balloon.png"))

        self.divs = self.create_divs(localization)

        self.load_initial_config()

    def load_initial_config(self):
        """Load default from config and set the UI
        """

        for cfg_name, div in self.divs.items():

            cfg_value = int(
                np.clip(ConfigManager().config[cfg_name],
                        a_min=0,
                        a_max=MAX_HOLD_TRIG))
            div["slider"].set(cfg_value)
            # Temporary remove trace, adjust the value and put it back
            div["entry_var"].trace_vdelete("w", div["entry_trace_id"])
            div["entry_var"].set(cfg_value)
            div["entry_trace_id"] = div["entry_var"].trace(
                "w", div["entry_trace_fn"])

    def create_divs(self, localization: Localization):
        out_dict = {}
        controls = [
            ("spd_up", 100, None),
            ("spd_down", 100, None),
            ("spd_right", 100, None),
            ("spd_left", 100, None),
            ("pointer_smooth", 100, "cursor.hints.pointer_smooth"),
            ("shape_smooth", 100, "cursor.hints.shape_smooth"),
            ("hold_trigger_ms", MAX_HOLD_TRIG, "cursor.hints.hold_trigger_ms"),
        ]
        for idx, (cfg_name, slider_max, hint_key) in enumerate(controls):
            slider_min = 1
            help_image = self.help_icon if hint_key else None
            # Label
            label = customtkinter.CTkLabel(master=self,
                                           image=help_image,
                                           compound='right',
                                           text="",
                                           justify=tkinter.LEFT)
            label.cget("font").configure(weight='bold')
            label.grid(row=2 * idx, column=0, padx=20, pady=(4, 2), sticky="w")
            if hint_key:
                self.shared_info_balloon.register_widget(
                    label, partial(localization.text, hint_key))

            # Slider
            slider = customtkinter.CTkSlider(master=self,
                                             from_=slider_min,
                                             to=slider_max,
                                             width=250,
                                             number_of_steps=99,
                                             command=partial(
                                                 self.slider_drag_callback,
                                                 cfg_name))
            slider.bind("<Button-1>",
                        partial(self.slider_mouse_down_callback, cfg_name))
            slider.bind("<ButtonRelease-1>",
                        partial(self.slider_mouse_up_callback, cfg_name))
            slider.grid(row=2 * idx + 1, column=0, padx=30, pady=(0, 4), sticky="w")

            # Number entry
            entry_var = tkinter.StringVar()
            entry_trace_fn = partial(self.entry_changed_callback, cfg_name,
                                     slider_min, slider_max)
            entry_var_trace_id = entry_var.trace("w", entry_trace_fn)
            entry = customtkinter.CTkEntry(
                master=self,
                validate='all',
                textvariable=entry_var,
                #validatecommand=vcmd,
                width=62)
            entry.grid(row=2 * idx + 1,
                       column=0,
                       padx=(300, 5),
                       pady=(0, 4),
                       sticky="w")

            out_dict[cfg_name] = {
                "label": label,
                "slider": slider,
                "entry": entry,
                "entry_var": entry_var,
                "entry_trace_id": entry_var_trace_id,
                "entry_trace_fn": entry_trace_fn
            }
        return out_dict

    def validate_entry_input(self, P, slider_min, slider_max):
        slider_min = int(slider_min)
        slider_max = int(slider_max)

        if str.isdigit(P):
            P = int(P)

            if P < slider_min:
                return False
            elif P > slider_max:
                return False

            return True
        else:
            return False

    def entry_changed_callback(self, div_name, slider_min, slider_max, var,
                               index, mode):
        """Update value with entery text 
        """
        is_valid_input = True
        div = self.divs[div_name]

        entry_value = div["entry_var"].get()

        # Check if valid input
        if not str.isdigit(entry_value):
            is_valid_input = False
        else:
            new_value = int(entry_value)
            if not new_value in range(slider_min, slider_max):
                is_valid_input = False

        # Update slider and config
        if is_valid_input:
            div["entry"].configure(fg_color="white")
            div["slider"].set(new_value)

            # Don't update config when dragging
            if not self.slider_dragging:
                ConfigManager().set_temp_config(field=div_name, value=new_value)
                ConfigManager().apply_config()
                MouseController().calc_smooth_kernel()
        else:
            div["entry"].configure(fg_color="#ee9e9d")

    def slider_drag_callback(self, div_name: str, new_value: str):
        """Update value when slider being drag
        """
        self.slider_dragging = True
        new_value = int(new_value)
        div = self.divs[div_name]
        div["entry_var"].set(new_value)

    def slider_mouse_down_callback(self, div_name: str, event):
        self.slider_dragging = True

    def slider_mouse_up_callback(self, div_name: str, event):
        self.slider_dragging = False
        div = self.divs[div_name]
        new_value = int(div["entry_var"].get())
        ConfigManager().set_temp_config(field=div_name, value=new_value)
        ConfigManager().apply_config()
        MouseController().calc_smooth_kernel()

    def set_sliders_enabled(self, enabled: bool):
        if enabled:
            state = "normal"
            fg_color = ("white", "#343638")
        else:
            state = "disabled"
            fg_color = ("#F0F0F0", "#3A3A3A")
            
        for div in self.divs.values():
            div["slider"].configure(state=state)
            div["entry"].configure(state=state, fg_color=fg_color)


    def inner_refresh_profile(self):
        self.load_initial_config()


class PageCursor(SafeDisposableScrollableFrame):

    def __init__(self, master, localization: Localization, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_rowconfigure(3, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.is_active = False
        self.task = {}

        # Top label.
        self.top_label = customtkinter.CTkLabel(master=self,
                                                text="")
        self.top_label.cget("font").configure(size=24)
        self.top_label.grid(row=0,
                            column=0,
                            padx=20,
                            pady=10,
                            sticky="nw",
                            columnspan=1)

        # Description.
        des_label = customtkinter.CTkLabel(master=self,
                                           text="",
                                           wraplength=460,
                                           justify=tkinter.LEFT)
        des_label.cget("font").configure(size=14)
        des_label.grid(row=1, column=0, padx=20, pady=5, sticky="nw")

        # Enable mouse movement checkbox
        self.enable_mouse_var = tkinter.BooleanVar()
        enable_mouse_default = ConfigManager().config.get("enable_mouse_movement", True)
        self.enable_mouse_var.set(enable_mouse_default)
        
        self.enable_mouse_checkbox = customtkinter.CTkCheckBox(
            master=self,
            text="",
            variable=self.enable_mouse_var,
            command=self.on_enable_mouse_changed
        )
        self.enable_mouse_checkbox.cget("font").configure(size=14)
        self.enable_mouse_checkbox.grid(row=2, column=0, padx=20, pady=10, sticky="nw")

        # Inner frame
        self.inner_frame = FrameSelectGesture(self, localization)
        self.inner_frame.grid(row=3, column=0, padx=5, pady=5, sticky="nw")

        # Set initial slider state based on checkbox
        # Sliders are disabled when enable_mouse_var is True
        self.inner_frame.set_sliders_enabled(self.enable_mouse_var.get())

        def refresh():
            self.top_label.configure(text=localization.text("menu.cursor"))
            des_label.configure(text=localization.text("cursor.description"))
            self.enable_mouse_checkbox.configure(text=localization.text("cursor.enable"))
            for name, div in self.inner_frame.divs.items():
                div["label"].configure(text=localization.text(f"cursor.labels.{name}"))

        localization.subscribe(refresh)
        refresh()
        self.refresh_scrollbar()

    def on_enable_mouse_changed(self):
        """Callback when the enable mouse movement checkbox is toggled"""
        new_value = self.enable_mouse_var.get()
        ConfigManager().set_temp_config(field="enable_mouse_movement", value=new_value)
        ConfigManager().apply_config()
        MouseController().sync_movement()
        # Sliders are disabled when enable_mouse_var is True
        self.inner_frame.set_sliders_enabled(new_value)

    def refresh_profile(self):
        """Refresh the profile settings"""
        # Reload checkbox state from config
        enable_mouse_default = ConfigManager().config.get("enable_mouse_movement", True)
        self.enable_mouse_var.set(enable_mouse_default)
        self.inner_frame.set_sliders_enabled(enable_mouse_default)
        self.inner_frame.inner_refresh_profile()
