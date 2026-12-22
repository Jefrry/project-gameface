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
from PIL import Image
from src.localization import LANGUAGES, Localization
from src.utils.paths import resource_path

from src.gui.frames.safe_disposable_frame import SafeDisposableFrame

SECTIONS = ("camera", "cursor", "gestures", "keyboard")
HOME_IM_SIZE = (441, 215)
LANGUAGE_MENU_WIDTH = 120


class PageHome(SafeDisposableFrame):

    def __init__(self, master, root_callback: callable, localization: Localization, **kwargs):
        super().__init__(master, **kwargs)
        logging.info("Create PageHome")

        self.grid_rowconfigure(6, weight=1)
        self.grid_columnconfigure(1, weight=1)

        header = customtkinter.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, columnspan=2, padx=20, pady=20, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        title = customtkinter.CTkLabel(header, text="")
        title.cget("font").configure(size=24)
        title.grid(row=0, column=0, padx=(LANGUAGE_MENU_WIDTH, 0))

        codes = {label: code for code, label in LANGUAGES.items()}

        def refresh():
            title.configure(text=localization.text("home.title"))
            des_label.configure(text=localization.text("home.description"))
            disc_label.configure(text=localization.text("home.disclaimer"))
            for section, (heading, hint) in cards.items():
                heading.configure(text=localization.text(f"menu.{section}"))
                hint.configure(text=localization.text(f"home.{section}"))
            language_menu.set(LANGUAGES[localization.language])

        def select_language(label):
            try:
                localization.select(codes[label])
            except OSError:
                self.logger.exception("Could not save interface language")
                refresh()

        language_menu = customtkinter.CTkOptionMenu(
            header, values=list(codes), width=LANGUAGE_MENU_WIDTH, command=select_language)
        language_menu.grid(row=0, column=1, sticky="e")

        des_label = customtkinter.CTkLabel(self, text="", wraplength=480, justify=tkinter.CENTER)
        des_label.grid(row=1, column=0, columnspan=2, padx=20, pady=5, sticky="new")
        disc_label = customtkinter.CTkLabel(
            self, text="", wraplength=700, text_color="gray60", justify=tkinter.CENTER)
        disc_label.grid(row=2, column=0, columnspan=2, padx=20, pady=(5, 10), sticky="new")

        cards = {}
        for row, section in enumerate(SECTIONS, start=3):
            command = partial(root_callback, function_name="change_page",
                              args={"target": f"page_{section}"})
            cards[section] = self._navigation_card(row, section, command)

        localization.subscribe(refresh)
        refresh()

        # home image
        home_im = customtkinter.CTkImage(
            Image.open(resource_path("assets/images/home_im.png")), size=HOME_IM_SIZE)
        label = customtkinter.CTkLabel(self,
                                       image=home_im,
                                       width=HOME_IM_SIZE[0],
                                       height=HOME_IM_SIZE[1],
                                       text="")
        label.grid(row=3, column=1, padx=20, pady=20, rowspan=3, sticky="we")

    def _navigation_card(self, row, section, command):
        card = customtkinter.CTkFrame(self, width=320, height=86, corner_radius=12,
                                      fg_color="white", cursor="hand2")
        card.grid(row=row, column=0, padx=60, pady=10, sticky="nw")
        card.grid_propagate(False)
        # Reuse the icon without the English heading and description.
        with Image.open(resource_path(f"assets/images/page_{section}_btn.png")) as image:
            icon = customtkinter.CTkImage(image.crop((0, 0, 28, 36)), size=(28, 36))
        symbol = customtkinter.CTkLabel(card, image=icon, text="")
        symbol.grid(row=0, column=0, padx=(12, 8), pady=(4, 0))
        heading = customtkinter.CTkLabel(card, text="", text_color="black",
                                        font=customtkinter.CTkFont(size=16, weight="bold"))
        heading.grid(row=0, column=1, sticky="w", pady=(4, 0))
        hint = customtkinter.CTkLabel(card, text="", wraplength=254, text_color="gray45",
                                     justify=tkinter.LEFT, anchor="nw", height=1)
        hint.grid(row=1, column=1, sticky="nw")

        for widget in (card, symbol, heading, hint):
            widget.bind("<Button-1>", lambda event: command())
            widget.bind("<Enter>", lambda event: card.configure(fg_color="#E8F0FE"))
            widget.bind("<Leave>", lambda event: card.configure(fg_color="white"))
        return heading, hint
