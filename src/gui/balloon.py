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
from typing import Callable, Union

import customtkinter
from PIL import Image

BALLOON_SIZE = (305, 80)


class Balloon():

    def __init__(self, master, image_path: str, *, compact: bool = False):

        self.compact = compact
        self.float_window = customtkinter.CTkToplevel(master)
        self.float_window.wm_overrideredirect(True)
        self.float_window.lift()
        self.float_window.wm_attributes("-topmost", True)
        self.float_window.wm_attributes("-disabled", True)
        self.float_window.wm_attributes("-transparentcolor", "white")

        # Hide icon in taskbar
        self.float_window.wm_attributes('-toolwindow', 'True')

        self.balloon_image = customtkinter.CTkImage(
            Image.open(image_path).resize(BALLOON_SIZE), size=BALLOON_SIZE)

        self.label = customtkinter.CTkLabel(
            self.float_window,
            text="",
            compound='center',
            #anchor="nw",
            justify='left',
            width=BALLOON_SIZE[0],
            height=BALLOON_SIZE[1],
            text_color="#3C4043",
            image=self.balloon_image)
        self.label.cget("font").configure(size=16)

        self.label.grid(row=0, column=0, sticky="nsew")

        self._displayed = False
        self.float_window.withdraw()
        self.float_window.group(master)

    def register_widget(self, widget, text: Union[str, Callable[[], str]]):
        if text != "":
            widget.bind("<Enter>", partial(self.show_balloon, widget, text))
            widget.bind("<Leave>", partial(self.hide_balloon, widget))

    def show_balloon(self, widget, text, event):

        if not self._displayed:
            caption = text() if callable(text) else text
            width, height = BALLOON_SIZE
            if self.compact:
                font = self.label.cget("font")
                # Leave room for the pointer on the left of the centered text.
                width = font.measure(caption) + 32
                height = font.metrics("linespace") + 12
                self.balloon_image.configure(size=(width, height))
                self.label.configure(width=width, height=height)
            self.label.configure(text=caption)
            self._displayed = True
            y = widget.winfo_rooty() - (0 if self.compact else 10)
            self.float_window.wm_geometry(
                f"{width}x{height}+{widget.winfo_rootx()+widget.winfo_width()}+{y}"
            )

            self.float_window.lift()
            self.float_window.deiconify()

    def hide_balloon(self, widget, event):

        if self._displayed:

            self._displayed = False
            self.float_window.withdraw()
