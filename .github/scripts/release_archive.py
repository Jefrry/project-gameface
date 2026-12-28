import argparse
from contextlib import contextmanager
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import AbstractSet, Iterator, Optional
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile
import zlib

from release_targets import WINDOWS_X64


ARCHIVE_NAME = WINDOWS_X64.archive_name
CHECKSUM_NAME = f"{ARCHIVE_NAME}.sha256"
APP_DIR = "project_gameface"
FACTORY_PROFILE_FILES = {
    f"_internal/{path}"
    for path in Path(__file__).with_name("factory-profile.txt").read_text(encoding="utf-8").splitlines()
}
ASSET_PREFIX = "_internal/assets/"
REQUIRED_FILES = FACTORY_PROFILE_FILES | {
    "run_app.exe",
    "_internal/base_library.zip",
    "_internal/python39.dll",
    "_internal/cv2/cv2.pyd",
    "_internal/mediapipe/tasks/c/libmediapipe.dll",
    "_internal/numpy/core/_multiarray_umath.cp39-win_amd64.pyd",
    "_internal/win32/win32api.pyd",
    "_internal/pywin32_system32/pywintypes39.dll",
    "_internal/_tkinter.pyd",
    "_internal/tcl86t.dll",
    "_internal/tk86t.dll",
    "_internal/_tcl_data/init.tcl",
    "_internal/_tk_data/tk.tcl",
    "_internal/customtkinter/assets/themes/blue.json",
    "_internal/assets/task/face_landmarker_with_blendshapes.task",
    "_internal/assets/fonts/GoogleSans-Regular.ttf",
    "_internal/assets/images/icon.ico",
    "_internal/assets/images/placeholder.png",
    "_internal/assets/locales/en.json",
    "_internal/assets/locales/ru.json",
    "_internal/assets/themes/google_theme.json",
}
EXCLUDED_NAMES = {
    ".git", ".github", ".scratch", ".venv", "__pycache__", "backup", "backups",
    "benchmarks", "recordings", "src", "run_app.py", "settings.json", "profiles.json",
}
EXCLUDED_SUFFIXES = (".bak", ".backup", ".tmp", ".log", ".avi", ".mkv", ".mov", ".mp4", ".webm")


def validate_member(name: str) -> str:
    root, _, relative = name.partition("/")
    parts = relative.casefold().split("/")
    if root != APP_DIR or any(
        part in {"", ".", ".."} or part.endswith((".", " ")) or ":" in part or "\\" in part
        for part in parts
    ):
        raise ValueError(f"Unexpected archive path: {name}")
    if relative == "run_app.exe":
        return relative
    if len(parts) < 2 or parts[0] != "_internal":
        raise ValueError(f"Unexpected file outside _internal: {name}")
    if "configs" in parts and relative not in FACTORY_PROFILE_FILES:
        raise ValueError(f"Only the factory profile can be bundled: {name}")
    if any(part in EXCLUDED_NAMES or part.endswith(EXCLUDED_SUFFIXES) for part in parts):
        raise ValueError(f"Excluded file in archive: {name}")
    if relative != "_internal/base_library.zip" and parts[-1].endswith(".zip"):
        raise ValueError(f"Unexpected nested archive: {name}")
    return relative


@contextmanager
def checked_zip(path: Path) -> Iterator[ZipFile]:
    try:
        with ZipFile(path) as archive:
            yield archive
            damaged = archive.testzip()
            if damaged is not None:
                raise ValueError(f"Damaged archive member in {path.name}: {damaged}")
    except (BadZipFile, NotImplementedError, RuntimeError, zlib.error) as error:
        raise ValueError(f"Cannot read {path.name}: {error}") from error


def validate_archive(
    path: Path,
    expected_assets: AbstractSet[str] = frozenset(),
    bundle_files: Optional[AbstractSet[str]] = None,
) -> None:
    if path.name != ARCHIVE_NAME:
        raise ValueError(f"Expected archive name {ARCHIVE_NAME}, got {path.name}")
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Archive is missing or empty: {path}")

    present = set()
    members = {}
    with checked_zip(path) as archive:
        for entry in archive.infolist():
            # The packer writes files only. Directories are created on extraction.
            relative = validate_member(entry.filename)
            if expected_assets and relative.casefold().startswith(ASSET_PREFIX) and relative not in expected_assets:
                raise ValueError(f"Unexpected application resource: {entry.filename}")
            if bundle_files is not None and relative not in bundle_files:
                raise ValueError(f"File is absent from the PyInstaller manifest: {entry.filename}")
            key = relative.casefold()
            if key in members:
                raise ValueError(f"Duplicate file in archive: {entry.filename}")
            members[key] = relative
            if entry.file_size:
                present.add(relative)

        missing = (REQUIRED_FILES | expected_assets) - present
        if missing:
            raise ValueError(f"Missing or empty required files: {', '.join(sorted(missing))}")
        if bundle_files is not None:
            missing = bundle_files - set(members.values())
            if missing:
                raise ValueError(f"Missing PyInstaller files: {', '.join(sorted(missing))}")


def checksum_line(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as archive:
        for chunk in iter(lambda: archive.read(1024 * 1024), b""):
            digest.update(chunk)
    return f"{digest.hexdigest()}  {path.name}\n"


def verify_checksum(path: Path) -> None:
    checksum = path.with_name(f"{path.name}.sha256")
    if not checksum.is_file() or checksum.read_text(encoding="ascii") != checksum_line(path):
        raise ValueError(f"Missing or mismatched SHA-256 checksum: {checksum}")


def verify_release(
    path: Path,
    expected_assets: AbstractSet[str] = frozenset(),
    bundle_files: Optional[AbstractSet[str]] = None,
) -> None:
    validate_archive(path, expected_assets, bundle_files)
    verify_checksum(path)
    print(f"Verified ZIP contents and SHA-256 for {path.name}")


def build_release(source: Path, output: Path, assets_list: Path, bundle_manifest: Path) -> None:
    if not source.is_dir():
        raise ValueError(f"Onedir build is missing: {source}")
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Release output must be outside the onedir build")
    expected_assets = {f"_internal/{name}" for name in assets_list.read_text(encoding="utf-8-sig").splitlines()}
    if not expected_assets or any(not name.startswith(ASSET_PREFIX) for name in expected_assets):
        raise ValueError(f"Expected a non-empty list of paths under assets/: {assets_list}")
    bundle_files = set(bundle_manifest.read_text(encoding="utf-8").splitlines())
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        path = Path(temporary) / ARCHIVE_NAME
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
            for file in sorted(source.rglob("*")):
                if file.is_file():
                    archive.write(file, (Path(APP_DIR) / file.relative_to(source)).as_posix())
        checksum = path.with_name(CHECKSUM_NAME)
        with checksum.open("w", encoding="ascii", newline="\n") as sidecar:
            sidecar.write(checksum_line(path))
        verify_release(path, expected_assets, bundle_files)
        path.replace(output / path.name)
        checksum.replace(output / checksum.name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Package or verify the Gameface Windows x64 release.")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("source", type=Path)
    build.add_argument("output", type=Path)
    build.add_argument("--assets-list", type=Path, required=True, help="tracked assets/ paths, one per line")
    build.add_argument("--bundle-manifest", type=Path, required=True, help="file list written by build.spec")
    verify = commands.add_parser("verify")
    verify.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "build":
            build_release(args.source, args.output, args.assets_list, args.bundle_manifest)
        else:
            verify_release(args.archive)
    except (OSError, ValueError) as error:
        print(f"::error::{error}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
