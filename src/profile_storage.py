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
        self.profiles = self.root / "profiles"
        self.settings = self.root / "settings.json"

    def open_settings(self) -> dict:
        self.root.mkdir(parents=True, exist_ok=True)
        # Missing or unreadable settings in a populated store are not a first run.
        if not any(self.root.iterdir()):
            self.create_profile("default")
            self.write_settings({"default": "default"})
        settings = read_object(self.settings)
        if not isinstance(settings.get("default"), str):
            raise ValueError(f"Missing active profile in {self.settings}")
        return settings

    def write_settings(self, settings: dict):
        temporary = self.settings.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as file:
            json.dump(settings, file)
        temporary.replace(self.settings)

    def profile_path(self, name: str) -> Path:
        if not name or Path(name).name != name or name == "..":
            raise ValueError(f"Invalid profile name: {name!r}")
        path = self.profiles / name
        if path.is_symlink():
            raise ValueError(f"Unexpected profile link: {path}")
        return path

    def list_profiles(self) -> list[str]:
        return sorted(p.name for p in self.profiles.iterdir() if p.is_dir() and not p.is_symlink())

    def create_profile(self, name: str):
        target = self.profile_path(name)
        files = {filename: (self.template / filename).read_bytes() for filename in PROFILE_FILES}
        target.mkdir(parents=True)
        for filename, contents in files.items():
            (target / filename).write_bytes(contents)

    def remove_profile(self, name: str):
        shutil.rmtree(self.profile_path(name))

    def rename_profile(self, old: str, new: str):
        source = self.profile_path(old)
        target = self.profile_path(new)
        if target != source and target.exists():
            raise FileExistsError(target)
        source.rename(target)

    def read_profile(self, name: str):
        directory = self.profile_path(name)
        return tuple(read_object(directory / filename) for filename in PROFILE_FILES)

    def write_profile_file(self, name: str, filename: str, data: dict):
        if filename not in PROFILE_FILES:
            raise ValueError(filename)
        path = self.profile_path(name) / filename
        with path.open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=4, sort_keys=filename != CURSOR)
