import ctypes
import json
import logging
import sys
from typing import Callable

from src.config_manager import ConfigManager
from src.utils.paths import resource_path

LANGUAGES = {"ru": "Русский", "en": "English"}
logger = logging.getLogger(__name__)


def windows_language() -> str:
    if sys.platform == "win32":
        # PRIMARYLANGID ignores the regional variant of the UI language.
        language_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        if language_id & 0x3FF == 0x19:  # LANG_RUSSIAN
            return "ru"
    return "en"


class Localization:
    def __init__(self, config: ConfigManager = None, *, language=None):
        self.config = config
        saved = config.settings.get("language") if config else language
        self.language = saved if isinstance(saved, str) and saved in LANGUAGES else windows_language()
        self.listeners: list[Callable[[], None]] = []
        self.catalogs = {}
        for code in LANGUAGES:
            with open(resource_path(f"assets/locales/{code}.json"), encoding="utf-8") as file:
                self.catalogs[code] = json.load(file)

    def subscribe(self, callback: Callable[[], None]):
        self.listeners.append(callback)

    def select(self, code: str):
        if code not in LANGUAGES:
            raise ValueError(code)
        # Selecting the system default explicitly also pins it for future launches.
        self.config.update_settings(language=code)
        if code != self.language:
            self.language = code
            for callback in self.listeners:
                callback()

    def text(self, key: str) -> str:
        for code in dict.fromkeys((self.language, "en")):
            value = self.catalogs[code]
            for part in key.split("."):
                value = value.get(part) if isinstance(value, dict) else None
            if isinstance(value, str) and value.strip():
                return value
            logger.warning("Missing translation for %s in %s", key, code)
        return key
