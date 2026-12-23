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

from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import wraps
import json
import math
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import UUID, uuid4
from zipfile import ZipFile

from platformdirs import user_data_path

from src import shape_list


CURSOR = "cursor.json"
MOUSE_BINDINGS = "mouse_bindings.json"
KEYBOARD_BINDINGS = "keyboard_bindings.json"
PROFILE_FILES = (CURSOR, MOUSE_BINDINGS, KEYBOARD_BINDINGS)
BACKUP_NAME = "gameface-%Y%m%dT%H%M%S.%fZ.zip"
BACKUP_LIMIT = 5
SCHEMA_VERSION = 2


def read_object(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


class InvalidImportSource(ValueError):
    """The selected folder does not contain legacy Gameface profiles."""


@dataclass(frozen=True)
class ImportItem:
    name: str
    status: str
    detail: str = ""


def _legacy_source(folder: Path):
    try:
        # A build unpacked over an older one may still contain bundled examples.
        candidates = [folder / "configs", folder / "_internal" / "configs"]
        if folder.name.casefold() == "configs":
            candidates.insert(0, folder)
        for directory in candidates:
            if not directory.is_dir():
                continue
            profiles = sorted(p for p in directory.iterdir() if p.is_dir())
            if not any((p / f).is_file() for p in profiles for f in PROFILE_FILES):
                continue
            for filename in ("settings.json", "default.json"):
                with suppress(OSError, ValueError, RecursionError):
                    active = read_object(directory / filename).get("default")
                    if isinstance(active, str) and active:
                        return profiles, active
            return profiles, None
    except OSError as error:
        raise InvalidImportSource(folder) from error
    raise InvalidImportSource(folder)


def _validate_cursor(cursor, defaults):
    for key, default in defaults.items():
        value = cursor[key]
        if type(value) is not type(default):
            raise ValueError(key)
        minimum = 0 if key == "camera_id" or key.startswith("spd_") else 1
        if type(value) is int and value < minimum:
            raise ValueError(key)
    for key in ("pointer_smooth", "shape_smooth", "spd_up", "spd_down", "spd_left", "spd_right"):
        if cursor[key] > 100:
            raise ValueError(key)
    indices = cursor["tracking_vert_idxs"]
    if not indices or any(type(i) is not int or not 0 <= i < 478 for i in indices):
        raise ValueError("tracking_vert_idxs")


def _normalize_bindings(bindings, device):
    for gesture, binding in bindings.items():
        if gesture not in shape_list.available_gestures or gesture == "None" or not isinstance(binding, list):
            raise ValueError(gesture)
        if device == "keyboard" and len(binding) == 4:
            # Same defaults as KeyBinder for pre-throttle keyboard commands.
            binding.extend([True, 200.0])
        if len(binding) != (6 if device == "keyboard" else 4):
            raise ValueError(gesture)
        kind, action, threshold, mode = binding[:4]
        if (kind != device or not isinstance(action, str) or not action.strip()
                or type(threshold) not in (int, float) or not 0 <= threshold <= 1
                or mode != ("hold" if device == "keyboard" else "single")):
            raise ValueError(gesture)
        if device == "mouse" and [kind, action] not in shape_list.available_actions_values:
            raise ValueError(gesture)
        if device == "keyboard":
            if action not in shape_list.keyboard_keys.values():
                raise ValueError(gesture)
            hold, delay = binding[4:]
            if (type(hold) is not bool or type(delay) not in (int, float)
                    or delay < 0 or not math.isfinite(delay)):
                raise ValueError(gesture)


def _normalized_profile(directory, defaults, *, legacy=True):
    data = {}
    for filename in PROFILE_FILES:
        try:
            values = read_object(directory / filename)
            if filename == CURSOR:
                if legacy:
                    values = {**defaults, **values}
                elif not defaults.keys() <= values.keys():
                    raise ValueError("Incomplete cursor settings")
                _validate_cursor(values, defaults)
            else:
                _normalize_bindings(values, "mouse" if filename == MOUSE_BINDINGS else "keyboard")
            data[filename] = values
        except (OSError, ValueError, RecursionError, OverflowError) as error:
            raise ValueError(filename) from error
    return data


class BackupError(OSError):
    """The protected operation could not start."""


class SchemaError(OSError):
    def __init__(self, path: Path, settings: dict, reason: str):
        super().__init__(None, reason, str(path))
        self.language = settings.get("language")


class NewerSchemaError(SchemaError):
    """Only a newer Gameface can open these profiles."""


class MigrationError(SchemaError):
    """A schema transition failed before its version was published."""


class StorageConflict(OSError):
    """Another process owns the lock or changed the store since we loaded it."""

    def __init__(self, path, *, busy=False):
        super().__init__(str(path))
        self.busy = busy


@contextmanager
def _locked_file(path: Path):
    # Never unlink the lock file. All processes must lock the same inode.
    def create_if_missing(name, flags):
        return os.open(name, flags | os.O_CREAT, 0o600)

    with open(path, "r+b", opener=create_if_missing) as file:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (PermissionError, BlockingIOError) as error:
            raise StorageConflict(path.parent, busy=True) from error
        yield file  # Closing releases the OS lock, including on process exit.


def _locked_operation(operation):
    @wraps(operation)
    def protected(self, *args, **kwargs):
        with self.write_operation():
            return operation(self, *args, **kwargs)
    return protected


class ProfileStorage:
    def __init__(self, template: Path, root: Path = None):
        self.template = template
        self.root = root if root is not None else user_data_path("ProjectGameface", appauthor=False)
        self.profiles = self.root / "profiles_by_id"
        self.settings = self.root / "settings.json"
        self.backups = self.root / "backups"

        self._lock_path = self.root / ".profiles.lock"
        self._mutex = RLock()
        self._lock_file = None
        self._revision = None

    @contextmanager
    def write_operation(self):
        """Hold across an entire import or migration, including nested saves."""
        with self._mutex:
            if self._lock_file is not None:
                yield
                return
            self.root.mkdir(parents=True, exist_ok=True)
            # A restored store may lack the lock file. Reject newer data without
            # creating one. Startup checks the version again under the lock.
            if not self._lock_path.exists() and self.settings.is_file():
                self._schema_version(read_object(self.settings))
            with _locked_file(self._lock_path) as file:
                # Byte zero is reserved for the Windows range lock.
                file.seek(1)
                revision = file.read(16) or bytes(16)
                if self._revision is not None and revision != self._revision:
                    raise StorageConflict(self.root)
                self._revision = revision
                self._lock_file = file
                try:
                    yield
                finally:
                    self._lock_file = None

    @contextmanager
    def backed_up_operation(self, *, named_profiles=False):
        """Publish a snapshot before yielding, keeping the lock through the change."""
        with self.write_operation():
            try:
                backup = self._create_backup(named_profiles)
            except (OSError, ValueError, OverflowError) as error:
                raise BackupError(None, str(error), str(self.backups)) from error
            yield backup

    def _previous_backups(self) -> list[tuple[datetime, Path]]:
        previous = []
        for path in self.backups.glob("gameface-*.zip"):
            if path.is_file() and not path.is_symlink():
                with suppress(ValueError):
                    stamp = datetime.strptime(path.name, BACKUP_NAME)
                    if stamp.strftime(BACKUP_NAME) == path.name:
                        previous.append((stamp, path))
        return sorted(previous)

    def _backup_files(self, named_profiles):
        yield self.settings
        profiles = self.root / "profiles" if named_profiles else self.profiles
        files = PROFILE_FILES if named_profiles else ("profile.json", *PROFILE_FILES)
        for directory in profiles.iterdir():
            if directory.is_symlink():
                raise ValueError(f"Unexpected profile link: {directory}")
            if directory.is_dir():
                for filename in files:
                    yield directory / filename

    def _create_backup(self, named_profiles) -> Path:
        self.backups.mkdir(exist_ok=True)
        previous = self._previous_backups()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if previous:
            # Keep names unique and ordered even if the clock moves backwards.
            last, _ = previous[-1]
            now = max(now, last + timedelta(microseconds=1))
        target = self.backups / now.strftime(BACKUP_NAME)
        temporary = NamedTemporaryFile(dir=self.backups, suffix=".tmp", delete=False)
        pending = Path(temporary.name)
        try:
            with temporary, ZipFile(temporary, "w") as archive:
                for source in self._backup_files(named_profiles):
                    if source.is_symlink() or not source.is_file():
                        raise ValueError(f"Expected a regular file: {source}")
                    archive.writestr(source.relative_to(self.root).as_posix(), source.read_bytes())
            pending.rename(target)
            # Retire old copies only after publication. Undo publication on failure.
            pending = target
            for _, expired in previous[:1 - BACKUP_LIMIT]:
                expired.unlink()
        except Exception:
            with suppress(OSError):
                pending.unlink()
            raise

        return target

    def _set_revision(self, revision: bytes):
        self._lock_file.seek(1)
        self._lock_file.write(revision)
        self._lock_file.flush()
        self._revision = revision

    def _schema_version(self, settings: dict) -> int:
        # Before versioning, profiles were keyed by name (0), then UUID (1).
        version = settings.get("schema_version", 1 if "active_profile_id" in settings else 0)
        if type(version) is not int or version < 0:
            raise MigrationError(self.settings, settings, "Invalid schema_version")
        if version > SCHEMA_VERSION:
            raise NewerSchemaError(self.settings, settings, "Unsupported profile schema")
        return version

    @_locked_operation
    def open_settings(self) -> dict:
        # Missing or unreadable settings in a populated store are not a first run.
        if not any(p != self._lock_path for p in self.root.iterdir()):
            try:
                self.write_settings({"schema_version": SCHEMA_VERSION,
                                     "active_profile_id": self.create_profile("default")})
            except Exception:
                if self.profiles.exists():
                    shutil.rmtree(self.profiles)
                raise
        settings = read_object(self.settings)
        version = self._schema_version(settings)
        while version < SCHEMA_VERSION:
            settings = self._migrate_step(settings, version)
            version = settings["schema_version"]
        # Resolve the selected UUID against the catalog at startup. Its
        # directory or metadata may be missing even in a current store.
        return settings

    def _migrate_step(self, settings: dict, version: int) -> dict:
        try:
            with self.backed_up_operation(named_profiles=version == 0):
                if version == 0:
                    return self._upgrade_named_profiles(settings)
                if version == 1:
                    self._complete_cursor_settings(settings)
                    upgraded = dict(settings, schema_version=2)
                    self.write_settings(upgraded)
                    return upgraded
                raise ValueError(f"No migration from schema {version}")
        except BackupError as error:
            error.language = settings.get("language")
            raise
        except (OSError, ValueError, KeyError) as cause:
            raise MigrationError(self.root, settings, str(cause)) from cause

    def _complete_cursor_settings(self, settings: dict):
        defaults = read_object(self.template / CURSOR)
        profiles = self.list_profiles(strict=True)
        if settings.get("active_profile_id") not in profiles.values():
            raise ValueError(f"Missing active profile in {self.settings}")
        for profile_id in profiles.values():
            cursor, mouse, keyboard = self.read_profile(profile_id)
            # Bindings are user-owned sets, including when deliberately empty.
            updated = {**defaults, **cursor}
            if updated != cursor:
                self.write_profile_file(profile_id, CURSOR, updated)
            if self.read_profile(profile_id) != (updated, mouse, keyboard):
                raise ValueError(f"Profile verification failed: {profile_id}")

    def _upgrade_named_profiles(self, settings: dict) -> dict:
        # Keep the original directories intact until and after publishing the UUID selection.
        legacy = self.root / "profiles"
        sources = [p for p in legacy.iterdir() if p.is_dir() and not p.is_symlink()]
        active = settings.get("default")
        if not isinstance(active, str) or active not in {p.name for p in sources}:
            raise ValueError(f"Missing active profile in {self.settings}")
        upgraded = settings.copy()
        del upgraded["default"]
        self.profiles.mkdir()
        try:
            for source in sources:
                profile_id = self._copy_profile(source, source.name)
                if self.read_profile(profile_id) != tuple(read_object(source / f) for f in PROFILE_FILES):
                    raise ValueError(f"Profile verification failed: {profile_id}")
                if source.name == active:
                    upgraded["active_profile_id"] = profile_id
            if self.list_profiles(strict=True)[active] != upgraded["active_profile_id"]:
                raise ValueError("Active profile identity changed during upgrade")
            upgraded["schema_version"] = 1
            self.write_settings(upgraded)
        except Exception:
            shutil.rmtree(self.profiles)
            raise
        return upgraded

    @_locked_operation
    def write_settings(self, settings: dict):
        self._write_json(self.settings, settings)

    def _write_json(self, path: Path, data: dict, **options):
        file = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                  suffix=".tmp", delete=False)
        temporary = Path(file.name)
        try:
            with file:
                json.dump(data, file, ensure_ascii=False, **options)
            # Publish the revision first so a crash after replace cannot leave
            # old writers valid. A rejected replace leaves the old data intact.
            previous = self._revision
            self._set_revision(uuid4().bytes)
            try:
                temporary.replace(path)
            except OSError:
                self._set_revision(previous)
                raise
        except Exception:
            with suppress(OSError):
                temporary.unlink()
            raise

    def profile_path(self, profile_id: str) -> Path:
        if str(UUID(profile_id)) != profile_id:
            raise ValueError(f"Invalid profile ID: {profile_id!r}")
        path = self.profiles / profile_id
        if path.is_symlink():
            raise ValueError(f"Unexpected profile link: {path}")
        return path

    def list_profiles(self, *, strict=False) -> dict[str, str]:
        result = {}
        if not self.profiles.exists():
            return result
        seen = {}
        for directory in self.profiles.iterdir():
            if not directory.is_dir() or directory.is_symlink():
                continue
            try:
                path = self.profile_path(directory.name)
                name = read_object(path / "profile.json").get("name")
                if not isinstance(name, str) or not name.strip():
                    raise ValueError(f"Invalid profile name in {path}")
            except (OSError, ValueError, RecursionError):
                if strict:
                    raise
                continue
            previous = seen.get(name.casefold())
            if previous is not None:
                if strict:
                    raise ValueError(f"Duplicate profile name in {path}")
                # Damaged data must not mask a usable profile with the same name.
                try:
                    self.read_current_profile(result[previous])
                except ValueError:
                    del result[previous]
                else:
                    continue
            seen[name.casefold()] = name
            result[name] = directory.name
        return result

    def _check_name(self, name: str, profile_id: str = None):
        if not name.strip():
            raise ValueError("Empty profile name")
        for existing, existing_id in self.list_profiles().items():
            if existing.casefold() == name.casefold() and existing_id != profile_id:
                raise FileExistsError(name)

    @_locked_operation
    def create_profile(self, name: str) -> str:
        self._check_name(name)
        return self._copy_profile(self.template, name)

    def _copy_profile(self, source: Path, name: str) -> str:
        files = {filename: (source / filename).read_bytes() for filename in PROFILE_FILES}
        return self._create_profile({"name": name}, files)

    def _create_profile(self, metadata, files):
        profile_id = str(uuid4())
        target = self.profile_path(profile_id)
        target.mkdir(parents=True)
        try:
            for filename, contents in files.items():
                (target / filename).write_bytes(contents)
            self._write_json(target / "profile.json", metadata)
        except Exception:
            shutil.rmtree(target)
            raise
        return profile_id

    def _import_matches(self, profiles, prepared, defaults):
        # Only a suffix added by import is ignored. A manual rename replaces
        # profile.json, so the new name becomes the profile's own identity.
        matches = {}
        for name, uid in profiles.items():
            directory = self.profile_path(uid)
            metadata = read_object(directory / "profile.json")
            original = metadata.get("import_name", name)
            if isinstance(original, str) and original in prepared:
                with suppress(ValueError):
                    if _normalized_profile(directory, defaults) == prepared[original]:
                        matches[original] = name
        return matches

    def import_profiles(self, folder: Path) -> list[ImportItem]:
        sources, active = _legacy_source(folder)
        defaults = read_object(self.template / CURSOR)
        prepared = {}
        report = []
        for source in sources:
            if not source.name.strip():
                report.append(ImportItem(source.name, "invalid_name"))
                continue
            try:
                prepared[source.name] = _normalized_profile(source, defaults)
            except ValueError as error:
                report.append(ImportItem(source.name, "invalid", str(error)))
        if not prepared:
            return report

        with self.backed_up_operation():
            settings = read_object(self.settings)
            profiles = self.list_profiles()
            taken = {name.casefold() for name in profiles}
            matches = self._import_matches(profiles, prepared, defaults)
            selected = None
            for original, content in prepared.items():
                if original in matches:
                    name = matches[original]
                    report.append(ImportItem(original, "duplicate", name))
                else:
                    name = original
                    suffix = 2
                    while name.casefold() in taken:
                        name = f"{original} ({suffix})"
                        suffix += 1
                    metadata = {"name": name}
                    if name != original:
                        metadata["import_name"] = original
                    files = {key: json.dumps(value, indent=4).encode() for key, value in content.items()}
                    try:
                        profiles[name] = self._create_profile(metadata, files)
                    except OSError:
                        report.append(ImportItem(original, "write_failed"))
                        continue
                    taken.add(name.casefold())
                    report.append(ImportItem(original, "imported", name))
                if original == active and profiles[name] != settings["active_profile_id"]:
                    selected = name
            if selected:
                try:
                    self.write_settings(dict(settings, active_profile_id=profiles[selected]))
                except OSError:
                    report.append(ImportItem(selected, "selection_failed"))
        return report

    @_locked_operation
    def remove_profile(self, profile_id: str):
        if read_object(self.settings)["active_profile_id"] == profile_id:
            raise OSError("Cannot remove the saved active profile")
        self._set_revision(uuid4().bytes)
        shutil.rmtree(self.profile_path(profile_id))

    @_locked_operation
    def rename_profile(self, profile_id: str, name: str):
        self._check_name(name, profile_id)
        self._write_json(self.profile_path(profile_id) / "profile.json", {"name": name})

    def read_profile(self, profile_id: str):
        directory = self.profile_path(profile_id)
        return tuple(read_object(directory / filename) for filename in PROFILE_FILES)

    def read_current_profile(self, profile_id: str):
        defaults = read_object(self.template / CURSOR)
        data = _normalized_profile(self.profile_path(profile_id), defaults, legacy=False)
        return tuple(data[filename] for filename in PROFILE_FILES)

    @_locked_operation
    def write_profile_file(self, profile_id: str, filename: str, data: dict):
        if filename not in PROFILE_FILES:
            raise ValueError(filename)
        path = self.profile_path(profile_id) / filename
        self._write_json(path, data, indent=4, sort_keys=filename != CURSOR)
