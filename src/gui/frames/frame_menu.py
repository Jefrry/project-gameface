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

from functools import partial

import customtkinter
from PIL import Image
from src.utils.paths import resource_path

from src.localization import Localization
from src.config_manager import ConfigManager
from src.gui.frames.safe_disposable_frame import SafeDisposableFrame

LIGHT_BLUE = "#F9FBFE"
ACTIVE_BG = "#E8F0FE"
SECTIONS = ("home", "camera", "cursor", "gestures", "keyboard", "about")
PROF_DROP_SIZE = 220, 40


class FrameMenu(SafeDisposableFrame):

    def __init__(self, master, master_callback: callable, localization: Localization, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_rowconfigure(7, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.grid_propagate(False)
        self.configure(fg_color=LIGHT_BLUE)

        self.master_callback = master_callback

        # Profile button
        prof_drop = customtkinter.CTkImage(
            Image.open(resource_path("assets/images/prof_drop_head.png")), size=PROF_DROP_SIZE)
        profile_btn = customtkinter.CTkLabel(
            master=self,
            textvariable=ConfigManager().curr_profile_name,
            image=prof_drop,
            height=42,
            compound="center",
            anchor="w",
            cursor="hand2",
        )
        profile_btn.bind("<Button-1>",
                         partial(self.master_callback, "show_profile_switcher"))

        profile_btn.grid(row=0,
                         column=0,
                         padx=(35, 5),
                         pady=10,
                         ipadx=0,
                         ipady=0,
                         sticky="nw",
                         columnspan=1,
                         rowspan=1)

        self.btns = {}
        self.menu_btn_images = {}
        for row, section in enumerate(SECTIONS, start=1):
            target = f"page_{section}"
            normal = self._icon(section)
            active = normal if section == "home" else self._icon(section, "_selected")
            self.menu_btn_images[target] = normal, active
            button = customtkinter.CTkButton(
                self, width=225, height=48, corner_radius=24, border_spacing=0, anchor="w",
                image=normal, text="",
                fg_color=LIGHT_BLUE, text_color="#202124", hover=False,
                command=partial(master_callback, function_name="change_page",
                                args={"target": target}))
            button.grid(row=row, column=0, sticky="w")
            self.btns[target] = button

        def refresh():
            for section in SECTIONS:
                self.btns[f"page_{section}"].configure(text=localization.text(f"menu.{section}"))

        localization.subscribe(refresh)
        refresh()

    @staticmethod
    def _icon(section, suffix=""):
        # Only the left strip contains the icon. The rest is baked-in English text.
        with Image.open(resource_path(f"assets/images/menu_btn_{section}{suffix}.png")) as image:
            return customtkinter.CTkImage(image.crop((24, 10, 55, 38)), size=(31, 28))

    def set_tab_active(self, tab_name: str):
        for target, button in self.btns.items():
            selected = target == tab_name
            background = ACTIVE_BG if selected else LIGHT_BLUE
            normal, active = self.menu_btn_images[target]
            button.configure(
                image=active if selected else normal,
                fg_color=background, text_color="#1967D2" if selected else "#202124",
                background_corner_colors=(background, LIGHT_BLUE, LIGHT_BLUE, background))
