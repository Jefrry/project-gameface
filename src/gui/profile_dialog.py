import logging
from tkinter import simpledialog, ttk

from src.config_manager import ConfigManager
from src.localization import Localization


class ProfileDialog(simpledialog.Dialog):
    """Use the app language for both the message and the modal buttons."""

    def __init__(self, parent, localization: Localization, key: str, name: str = ""):
        self.text = localization.text
        self.message = self.text(f"profiles.{key}").format(name=name)
        self.confirm_delete = key == "confirm_delete"
        super().__init__(parent, self.text("profiles.title"))

    def body(self, master):
        ttk.Label(master, text=self.message, wraplength=320).pack(padx=15, pady=12)
        close = ttk.Button(master, command=self.cancel,
                           text=self.text("common.cancel" if self.confirm_delete else "common.close"))
        close.pack(side="right", padx=8, pady=6)
        if self.confirm_delete:
            ttk.Button(master, text=self.text("common.delete"),
                       command=self.ok).pack(side="right")
        return close

    def buttonbox(self):
        self.bind("<Escape>", self.cancel)

    def apply(self):
        self.result = True


def add_profile(parent, localization: Localization) -> bool:
    try:
        ConfigManager().add_profile()
    except OSError:
        logging.exception("Could not create profile")
        ProfileDialog(parent, localization, "add_error")
        return False
    return True


def switch_profile(parent, localization: Localization, name: str) -> bool:
    try:
        saved = ConfigManager().switch_profile(name)
    except (OSError, ValueError):
        logging.exception("Could not switch profile")
        ProfileDialog(parent, localization, "load_error", name)
        return False
    if not saved:
        ProfileDialog(parent, localization, "settings_error", name)
    return True
