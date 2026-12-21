import logging
import tkinter
import webbrowser

import customtkinter

from src.localization import Localization
from src.config_manager import ConfigManager
from src.gui.frames.safe_disposable_frame import SafeDisposableFrame

logger = logging.getLogger("PageAbout")

LINK_COLOR = "#1A73E8"
TITLE_SIZE = 20
TEXT_SIZE = 14
SMALL_TEXT_SIZE = 12


class PageAbout(SafeDisposableFrame):

    def __init__(self, master, localization: Localization, **kwargs):
        super().__init__(master, **kwargs)
        logging.info("Create PageAbout")

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(10, weight=1)

        row = 0

        # Page title
        title_label = customtkinter.CTkLabel(
            master=self,
            text="",
            anchor="w",
        )
        title_label.cget("font").configure(size=TITLE_SIZE, weight="bold")
        title_label.grid(row=row, column=0, padx=30, pady=(20, 10), sticky="nw")
        row += 1

        # Application name and version
        version = ConfigManager().version
        app_name_label = customtkinter.CTkLabel(
            master=self,
            text=f"Project Gameface  v{version}",
            anchor="w",
        )
        app_name_label.cget("font").configure(size=16, weight="bold")
        app_name_label.grid(row=row, column=0, padx=30, pady=(10, 5), sticky="nw")
        row += 1

        # Description
        desc_label = customtkinter.CTkLabel(
            master=self,
            text="",
            wraplength=500,
            justify=tkinter.LEFT,
            anchor="w",
        )
        desc_label.cget("font").configure(size=TEXT_SIZE)
        desc_label.grid(row=row, column=0, padx=30, pady=(5, 15), sticky="nw")
        row += 1

        # Separator
        sep1 = customtkinter.CTkFrame(master=self, height=1, fg_color="gray80")
        sep1.grid(row=row, column=0, padx=30, pady=5, sticky="ew")
        row += 1

        # Author section
        author_title = customtkinter.CTkLabel(
            master=self,
            text="",
            anchor="w",
        )
        author_title.cget("font").configure(size=16, weight="bold")
        author_title.grid(row=row, column=0, padx=30, pady=(8, 5), sticky="nw")
        row += 1

        author_name = customtkinter.CTkLabel(
            master=self,
            text="",
            anchor="w",
        )
        author_name.cget("font").configure(size=TEXT_SIZE)
        author_name.grid(row=row, column=0, padx=30, pady=(0, 5), sticky="nw")
        row += 1

        website = "jefrry.dev"
        website_link = customtkinter.CTkLabel(
            master=self,
            text="",
            text_color=LINK_COLOR,
            cursor="hand2",
            anchor="w",
        )
        website_link.cget("font").configure(size=SMALL_TEXT_SIZE)
        website_link.bind("<Button-1>", lambda e: webbrowser.open(f"https://{website}"))
        website_link.grid(row=row, column=0, padx=30, pady=(0, 15), sticky="nw")
        row += 1

        # Separator
        sep2 = customtkinter.CTkFrame(master=self, height=1, fg_color="gray80")
        sep2.grid(row=row, column=0, padx=30, pady=5, sticky="ew")
        row += 1

        # Technology section
        tech_title = customtkinter.CTkLabel(
            master=self,
            text="",
            anchor="w",
        )
        tech_title.cget("font").configure(size=16, weight="bold")
        tech_title.grid(row=row, column=0, padx=30, pady=(8, 5), sticky="nw")
        row += 1

        tech_label = customtkinter.CTkLabel(
            master=self,
            text="",
            justify=tkinter.LEFT,
            anchor="w",
            text_color="gray40",
        )
        tech_label.cget("font").configure(size=SMALL_TEXT_SIZE)
        tech_label.grid(row=row, column=0, padx=30, pady=(0, 15), sticky="nw")
        row += 1

        # Disclaimer at bottom
        disclaimer = customtkinter.CTkLabel(
            master=self,
            text="",
            text_color="gray60",
            anchor="w",
        )
        disclaimer.cget("font").configure(size=SMALL_TEXT_SIZE)
        disclaimer.grid(row=row, column=0, padx=30, pady=(5, 20), sticky="sw")

        def refresh():
            title_label.configure(text=localization.text("menu.about"))
            desc_label.configure(text=localization.text("about.description"))
            author_title.configure(text=localization.text("about.author"))
            author_name.configure(text=localization.text("about.name"))
            website_link.configure(text=localization.text("about.website").format(domain=website))
            tech_title.configure(text=localization.text("about.technology"))
            tech_label.configure(text=localization.text("about.details"))
            disclaimer.configure(text=localization.text("home.disclaimer"))

        localization.subscribe(refresh)
        refresh()
