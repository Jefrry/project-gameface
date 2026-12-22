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

import tkinter as tk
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
from src.gui.frames.safe_disposable_frame import SafeDisposableFrame

MAX_ROWS = 2
HELP_ICON_SIZE = (18, 18)
DIV_WIDTH = 240
DEFAULT_TRIGGER_TYPE = "single"


class FrameSelectGesture(SafeDisposableFrame):

    def __init__(
        self,
        master,
        localization: Localization,
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self.indicators = GestureIndicators(
            self, lambda: FaceMesh().get_blendshapes(), shape_list.blendshape_indices)

        self.grid_rowconfigure(MAX_ROWS, weight=1)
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

        # Divs
        self.divs = self.create_divs(localization)
        self.load_initial_keybinds()
        self.slider_dragging = False

        def refresh():
            self.shared_dropdown.refresh_labels(self.divs.values())
            for name, div in self.divs.items():
                action = shape_list.available_actions[name][1]
                div["label"].configure(text=localization.text(f"mouse.actions.{action}"))
                div["tips_label"].configure(text=localization.text("gestures.threshold"))
                div["subtle_label"].configure(text=localization.text("gestures.subtle"))
                div["exaggerated_label"].configure(text=localization.text("gestures.exaggerated"))

        localization.subscribe(refresh)
        refresh()

    def set_div_inactive(self, div):
        none_gesture = shape_list.available_gestures_keys[0]
        div["selected_gesture"] = none_gesture
        div["combobox"].set(self.shared_dropdown.gesture_label(none_gesture))
        div["slider"].grid_remove()
        div["tips_label"].grid_remove()
        div["scale"].grid_remove()
        div["volume_bar"].grid_remove()

    def set_div_active(self, div, gesture_name, thres):
        div["selected_gesture"] = gesture_name
        div["combobox"].set(self.shared_dropdown.gesture_label(gesture_name))
        div["slider"].set(int(thres * 100))
        div["slider"].configure(state="normal")

        div["tips_label"].grid()
        div["scale"].grid()
        div["slider"].grid()
        div["volume_bar"].grid()

    def load_initial_keybinds(self):
        """Load default from config and set the UI
        """

        for div_name, div in self.divs.items():
            self.set_div_inactive(div)

        for gesture_name, (
                device, action_key, thres,
                trigger_type) in ConfigManager().mouse_bindings.items():
            if [device, action_key] not in shape_list.available_actions_values:
                continue
            action_idx = shape_list.available_actions_values.index(
                [device, action_key])
            target_action_name = shape_list.available_actions_keys[action_idx]
            div = self.divs[target_action_name]
            self.set_div_active(div, gesture_name, thres)
            self.shared_dropdown.disable_item(gesture_name)
        self.shared_dropdown.refresh_items()

    def create_divs(self, localization: Localization):
        none_gesture = shape_list.available_gestures_keys[0]
        out_dict = {}

        for idx, action_name in enumerate(shape_list.available_actions_keys):
            row = idx % (MAX_ROWS + 1)
            column = idx // (MAX_ROWS + 1)

            # Action label
            label = customtkinter.CTkLabel(master=self,
                                           text="",
                                           height=175,
                                           width=300,
                                           anchor='nw',
                                           justify=tk.LEFT)
            label.cget("font").configure(weight='bold')
            label.grid(row=row,
                       column=column,
                       padx=(20, 20),
                       pady=(0, 0),
                       sticky="nw")

            # Combobox
            drop = customtkinter.CTkOptionMenu(master=self,
                                               values=[self.shared_dropdown.gesture_label(none_gesture)],
                                               width=240,
                                               dynamic_resizing=False,
                                               state="disabled")
            drop.grid(row=row,
                      column=column,
                      padx=(20, 20),
                      pady=(28, 10),
                      sticky="nw")
            self.shared_dropdown.register_widget(drop, action_name)

            # Label ?
            tips_label = customtkinter.CTkLabel(master=self,
                                                image=self.help_icon,
                                                compound='right',
                                                text="",
                                                text_color="#5E5E5E",
                                                justify='left')
            tips_label.cget("font").configure(size=12)
            tips_label.grid(row=row,
                            column=column,
                            padx=(20, 20),
                            pady=(62, 10),
                            sticky="nw")
            tips_label.grid_remove()
            self.shared_info_balloon.register_widget(
                tips_label, partial(localization.text, "gestures.hint"))

            # Volume bar
            volume_bar = customtkinter.CTkProgressBar(
                master=self,
                width=240,
            )
            self.indicators.watch(volume_bar)
            volume_bar.grid(row=row,
                            column=column,
                            padx=(20, 20),
                            pady=(92, 10),
                            sticky="nw")
            volume_bar.grid_remove()

            # Slider
            slider = customtkinter.CTkSlider(master=self,
                                             from_=1,
                                             to=100,
                                             width=250,
                                             number_of_steps=100,
                                             command=partial(
                                                 self.slider_drag_callback,
                                                 action_name))
            slider.bind("<Button-1>",
                        partial(self.slider_mouse_down_callback, action_name))
            slider.bind("<ButtonRelease-1>",
                        partial(self.slider_mouse_up_callback, action_name))
            slider.configure(state="disabled", hover=False)
            slider.grid(row=row,
                        column=column,
                        padx=(15, 20),
                        pady=(112, 10),
                        sticky="nw")
            slider.grid_remove()

            scale = customtkinter.CTkFrame(self, width=DIV_WIDTH, height=28,
                                           fg_color="transparent")
            scale.grid(row=row, column=column, padx=20, pady=(128, 10), sticky="nw")
            scale.pack_propagate(False)
            scale_font = customtkinter.CTkFont(size=11)
            subtle_label = customtkinter.CTkLabel(
                scale, text="", text_color="#868686", font=scale_font)
            subtle_label.pack(side=tk.LEFT)
            exaggerated_label = customtkinter.CTkLabel(
                scale, text="", text_color="#868686", font=scale_font)
            exaggerated_label.pack(side=tk.RIGHT)
            scale.grid_remove()

            out_dict[action_name] = {
                "scale": scale,
                "exaggerated_label": exaggerated_label,
                "label": label,
                "combobox": drop,
                "tips_label": tips_label,
                "slider": slider,
                "volume_bar": volume_bar,
                "subtle_label": subtle_label,
                "selected_gesture": none_gesture,
            }

        return out_dict

    def slider_drag_callback(self, caller_name: str, slider_value: str):
        self.slider_dragging = True

    def slider_mouse_down_callback(self, caller_name: str, event):
        self.slider_dragging = True

    def slider_mouse_up_callback(self, caller_name: str, event):
        self.slider_dragging = False
        div = self.divs[caller_name]
        target_device, target_action = shape_list.available_actions[caller_name]

        # change int [0,100] to float [0,1]
        thres_value = div["slider"].get() / 100

        ConfigManager().set_temp_mouse_binding(
            div["selected_gesture"],
            device=target_device,
            action=target_action,
            threshold=thres_value,
            trigger_type=DEFAULT_TRIGGER_TYPE)
        ConfigManager().apply_mouse_bindings()

    def dropdown_callback(self, caller_name: str, target_gesture: str):
        div = self.divs[caller_name]

        # Release old item
        if div["selected_gesture"] != target_gesture:
            self.shared_dropdown.enable_item(div["selected_gesture"])
        div["selected_gesture"] = target_gesture
        div["combobox"].set(self.shared_dropdown.gesture_label(target_gesture))

        # Set keybind
        target_device, target_action = shape_list.available_actions[caller_name]

        # get float [0,1] value
        if target_gesture != "None":
            div["slider"].configure(state="normal")
            div["slider"].grid()
            div["volume_bar"].grid()
            div["tips_label"].grid()
            div["scale"].grid()
            thres_value = div["slider"].get() / 100
            ConfigManager().set_temp_mouse_binding(
                target_gesture,
                device=target_device,
                action=target_action,
                threshold=thres_value,
                trigger_type=DEFAULT_TRIGGER_TYPE)

        # Remove keybind if "None"
        else:
            div["slider"].configure(state="disabled")
            div["slider"].grid_remove()
            div["volume_bar"].grid_remove()
            div["tips_label"].grid_remove()
            div["scale"].grid_remove()
            ConfigManager().remove_temp_mouse_binding(device=target_device,
                                                      action=target_action)

        ConfigManager().apply_mouse_bindings()

    def inner_refresh_profile(self):
        # Create new divs form the new profile
        self.load_initial_keybinds()

    def enter(self):
        super().enter()
        self.indicators.start()

    def leave(self):
        super().leave()
        self.indicators.stop()

    def destroy(self):
        self.indicators.stop()
        super().destroy()


class PageSelectGestures(SafeDisposableFrame):

    def __init__(self, master, localization: Localization, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_rowconfigure(2, weight=1)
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
                                           wraplength=680,
                                           justify=tk.LEFT)
        des_label.cget("font").configure(size=14)
        des_label.grid(row=1, column=0, padx=20, pady=10, sticky="nw")

        # Inner frame
        self.inner_frame = FrameSelectGesture(self, localization,
                                              logger_name="FrameSelectGesture")
        self.inner_frame.grid(row=2, column=0, padx=5, pady=5, sticky="nw")

        def refresh():
            self.top_label.configure(text=localization.text("menu.gestures"))
            des_label.configure(text=localization.text("mouse.description"))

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
