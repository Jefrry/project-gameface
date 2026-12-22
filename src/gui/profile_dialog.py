import logging
from pathlib import Path
from tkinter import filedialog, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from src.config_manager import ConfigManager, SaveCancelled
from src.profile_storage import (BackupError, InvalidImportSource, MigrationError,
                                 NewerSchemaError, StorageConflict)
from src.localization import Localization


class _ProfilePrompt(simpledialog.Dialog):
    """Use the app language for both the message and the modal buttons."""

    def __init__(self, parent, localization: Localization, message, action):
        self.text = localization.text
        self.message = message
        self.action = action
        super().__init__(parent, self.text("profiles.title"))

    def body(self, master):
        ttk.Label(master, text=self.message, wraplength=440).pack(padx=15, pady=12)
        close = ttk.Button(master, command=self.cancel,
                           text=self.text("common.cancel" if self.action else "common.close"))
        close.pack(side="right", padx=8, pady=6)
        if self.action:
            ttk.Button(master, text=self.text(self.action), command=self.ok).pack(side="right")
        return close

    def buttonbox(self):
        self.bind("<Escape>", self.cancel)

    def apply(self):
        self.result = True


class ImportReport(simpledialog.Dialog):
    def __init__(self, parent, localization, items, active):
        self.text = localization.text
        self.active = self.text("import.active").format(name=active)
        self.lines = [self.text(f"import.{item.status}").format(
            name=item.name, detail=item.detail) for item in items]
        super().__init__(parent, self.text("import.title"))

    def body(self, master):
        ttk.Label(master, text=self.active, wraplength=440).pack(anchor="w", padx=12, pady=8)
        results = ScrolledText(master, width=58, height=min(14, 2 * len(self.lines) + 2),
                               wrap="word", font="TkDefaultFont")
        results.insert("1.0", "\n".join(self.lines))
        results.configure(state="disabled")
        results.pack(padx=12, pady=6)

    def buttonbox(self):
        ttk.Button(self, text=self.text("common.close"), command=self.cancel).pack(pady=8)
        self.bind("<Escape>", self.cancel)


def import_profiles(parent, localization):
    folder = filedialog.askdirectory(parent=parent, mustexist=True,
                                     title=localization.text("import.choose"))
    if not folder:
        return False
    config = ConfigManager()
    previous = config.active_profile_id
    try:
        report = config.import_profiles(Path(folder))
    except SaveCancelled:
        return False
    except InvalidImportSource:
        _ProfilePrompt(parent, localization, localization.text("import.invalid_source"), None)
        return False
    except (ValueError, OSError):
        logging.exception("Could not import profiles")
        _ProfilePrompt(parent, localization, localization.text("import.error"), None)
        return False
    ImportReport(parent, localization, report, config.curr_profile_name.get())
    return previous != config.active_profile_id or any(item.status == "imported" for item in report)


class ProfileDialog(_ProfilePrompt):
    def __init__(self, parent, localization: Localization, key: str, name: str = ""):
        message = localization.text(f"profiles.{key}").format(name=name)
        action = "common.delete" if key == "confirm_delete" else None
        super().__init__(parent, localization, message, action)


class StorageDialog(_ProfilePrompt):
    def __init__(self, parent, localization, error, root):
        key = "backup_error" if isinstance(error, BackupError) else "write_error"
        if isinstance(error, StorageConflict):
            key = "busy" if error.busy else "conflict"
        elif isinstance(error, NewerSchemaError):
            key = "newer_schema"
        elif isinstance(error, MigrationError):
            key = "migration_error"
        action = None if key in ("conflict", "newer_schema") else "storage.retry"
        message = localization.text(f"storage.{key}").format(
            path=error.filename2 or error.filename or root,
            reason=error.strerror or str(error))
        super().__init__(parent, localization, message, action)


def add_profile(parent, localization: Localization) -> bool:
    try:
        ConfigManager().add_profile()
    except SaveCancelled:
        return False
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
    return saved
