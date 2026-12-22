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

"""Per-user profile data shared by source and packaged Gameface."""

import json
from pathlib import Path
import shutil
from uuid import UUID, uuid4

from platformdirs import user_data_path


CURSOR = "cursor.json"
MOUSE_BINDINGS = "mouse_bindings.json"
KEYBOARD_BINDINGS = "keyboard_bindings.json"
PROFILE_FILES = (CURSOR, MOUSE_BINDINGS, KEYBOARD_BINDINGS)


def read_object(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


class ProfileStorage:
    def __init__(self, template: Path, root: Path = None):
        self.template = template
        self.root = root if root is not None else user_data_path("ProjectGameface", appauthor=False)
        self.profiles = self.root / "profiles_by_id"
        self.settings = self.root / "settings.json"

    def open_settings(self) -> dict:
        self.root.mkdir(parents=True, exist_ok=True)
        # Missing or unreadable settings in a populated store are not a first run.
        if not any(self.root.iterdir()):
            self.write_settings({"active_profile_id": self.create_profile("default")})
        settings = read_object(self.settings)
        if "schema_version" in settings:
            raise ValueError(f"Unsupported profile schema in {self.settings}")
        if "active_profile_id" not in settings and isinstance(settings.get("default"), str):
            settings = self._upgrade_named_profiles(settings)
        active = settings.get("active_profile_id")
        if not isinstance(active, str) or not self.profile_path(active).is_dir():
            raise ValueError(f"Missing active profile in {self.settings}")
        return settings

    def _upgrade_named_profiles(self, settings: dict) -> dict:
        # Keep the original directories intact until and after publishing the UUID selection.
        legacy = self.root / "profiles"
        sources = [p for p in legacy.iterdir() if p.is_dir() and not p.is_symlink()]
        active = settings["default"]
        if active not in {p.name for p in sources}:
            raise ValueError(f"Missing active profile in {self.settings}")
        upgraded = settings.copy()
        del upgraded["default"]
        self.profiles.mkdir()
        try:
            shutil.copyfile(self.settings, self.root / "settings.before-uuid.json")
            for source in sources:
                profile_id = self._copy_profile(source, source.name)
                if source.name == active:
                    upgraded["active_profile_id"] = profile_id
            if self.list_profiles()[active] != upgraded["active_profile_id"]:
                raise ValueError("Active profile identity changed during upgrade")
            self.read_profile(upgraded["active_profile_id"])
            self.write_settings(upgraded)
        except Exception:
            shutil.rmtree(self.profiles)
            raise
        return upgraded

    def write_settings(self, settings: dict):
        self._write_json(self.settings, settings)

    @staticmethod
    def _write_json(path: Path, data: dict):
        temporary = path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False)
        temporary.replace(path)

    def profile_path(self, profile_id: str) -> Path:
        if str(UUID(profile_id)) != profile_id:
            raise ValueError(f"Invalid profile ID: {profile_id!r}")
        path = self.profiles / profile_id
        if path.is_symlink():
            raise ValueError(f"Unexpected profile link: {path}")
        return path

    def list_profiles(self) -> dict[str, str]:
        result = {}
        if not self.profiles.exists():
            return result
        seen = set()
        for directory in self.profiles.iterdir():
            if not directory.is_dir() or directory.is_symlink():
                continue
            path = self.profile_path(directory.name)
            name = read_object(path / "profile.json").get("name")
            if not isinstance(name, str) or not name.strip() or name.casefold() in seen:
                raise ValueError(f"Invalid or duplicate profile name in {path}")
            seen.add(name.casefold())
            result[name] = directory.name
        return result

    def _check_name(self, name: str, profile_id: str = None):
        if not name.strip():
            raise ValueError("Empty profile name")
        for existing, existing_id in self.list_profiles().items():
            if existing.casefold() == name.casefold() and existing_id != profile_id:
                raise FileExistsError(name)

    def create_profile(self, name: str) -> str:
        self._check_name(name)
        return self._copy_profile(self.template, name)

    def _copy_profile(self, source: Path, name: str) -> str:
        profile_id = str(uuid4())
        target = self.profile_path(profile_id)
        files = {filename: (source / filename).read_bytes() for filename in PROFILE_FILES}
        target.mkdir(parents=True)
        try:
            for filename, contents in files.items():
                (target / filename).write_bytes(contents)
            self._write_json(target / "profile.json", {"name": name})
        except Exception:
            shutil.rmtree(target)
            raise
        return profile_id

    def remove_profile(self, profile_id: str):
        if read_object(self.settings)["active_profile_id"] == profile_id:
            raise OSError("Cannot remove the saved active profile")
        shutil.rmtree(self.profile_path(profile_id))

    def rename_profile(self, profile_id: str, name: str):
        self._check_name(name, profile_id)
        self._write_json(self.profile_path(profile_id) / "profile.json", {"name": name})

    def read_profile(self, profile_id: str):
        directory = self.profile_path(profile_id)
        return tuple(read_object(directory / filename) for filename in PROFILE_FILES)

    def write_profile_file(self, profile_id: str, filename: str, data: dict):
        if filename not in PROFILE_FILES:
            raise ValueError(filename)
        path = self.profile_path(profile_id) / filename
        with path.open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=4, sort_keys=filename != CURSOR)
