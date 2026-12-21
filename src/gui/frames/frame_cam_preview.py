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

import tkinter

import customtkinter
from PIL import Image, ImageTk

from src.utils.paths import resource_path
from src.camera_manager import CameraManager
from src.localization import Localization
from src.controllers import MouseController
from src.gui.frames.camera_preview import CameraPreview

CANVAS_WIDTH = 216
CANVAS_HEIGHT = 162
LIGHT_BLUE = "#F9FBFE"
TOGGLE_ICON_SIZE = (32, 20)


class FrameCamPreview(CameraPreview):
    preview_size = (CANVAS_WIDTH, CANVAS_HEIGHT)

    def __init__(self, master, master_callback: callable, localization: Localization, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.localization = localization
        self.configure(fg_color=LIGHT_BLUE)

        # Canvas.
        self.placeholder_im = Image.open(resource_path("assets/images/placeholder.png"))
        self.placeholder_im = ImageTk.PhotoImage(
            image=self.placeholder_im.resize((CANVAS_WIDTH, CANVAS_HEIGHT)))

        self.canvas = tkinter.Canvas(master=self,
                                     width=CANVAS_WIDTH,
                                     height=CANVAS_HEIGHT,
                                     bg=LIGHT_BLUE,
                                     bd=0,
                                     relief='ridge',
                                     highlightthickness=0)
        self.canvas.grid(row=0, column=0, columnspan=2, padx=10, pady=10, sticky="sw")

        self.toggle_label = customtkinter.CTkLabel(self, text="", text_color="black")
        self.toggle_label.cget("font").configure(size=14)
        self.toggle_label.grid(row=1, column=0, padx=(10, 0), pady=5, sticky="w")

        # Toggle switch
        self.toggle_switch = customtkinter.CTkSwitch(
            master=self,
            text="",
            width=40,
            border_color="transparent",
            switch_height=18,
            switch_width=32,
            variable=MouseController().is_active,
            command=lambda: master_callback(
                "toggle_switch", {"switch_status": self.toggle_switch.get()}),
            onvalue=1,
            offvalue=0,
        )
        self.toggle_switch.grid(row=1, column=1, padx=(0, 10), pady=5, sticky="e")

        self.hint = customtkinter.CTkLabel(
            self, text="", text_color="#444746", justify=tkinter.LEFT, wraplength=216)
        self.hint.cget("font").configure(size=12)
        self.hint.grid(row=2, column=0, columnspan=2, padx=10, pady=5, sticky="nw")

        self.canvas_im = self.canvas.create_image(
            0, 0, image=self.placeholder_im, anchor=tkinter.NW)
        self.caption = self.canvas.create_text(
            120, 18, fill="white", font=("Segoe UI", -13, "bold"))
        self.status = None
        localization.subscribe(self.refresh_text)
        self.refresh_text()

    def refresh_text(self):
        self.toggle_label.configure(text=self.localization.text("camera.control"))
        self.hint.configure(text=self.localization.text("camera.hint"))
        self.refresh_caption()

    def refresh_caption(self):
        text = self.localization.text(f"camera.{self.status}") if self.status else ""
        self.canvas.itemconfigure(self.caption, text=text)

    def preview_frame(self):
        camera = CameraManager()
        if not camera.is_destroyed:
            frame = camera.get_debug_frame()
            if self.status != camera.preview_status:
                self.status = camera.preview_status
                self.refresh_caption()
            return frame
