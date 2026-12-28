import hashlib
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Union
import unittest
from zipfile import ZipFile


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/release_archive.py"
ARCHIVE_NAME = "project-gameface-windows-x64.zip"
BUILD_FILES = (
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
    "_internal/assets/images/a_button.png",
    "_internal/assets/locales/en.json",
    "_internal/assets/locales/ru.json",
    "_internal/assets/themes/google_theme.json",
    "_internal/configs/default/cursor.json",
    "_internal/configs/default/keyboard_bindings.json",
    "_internal/configs/default/mouse_bindings.json",
)


class ReleaseArchiveTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.build = root / "project_gameface"
        self.output = root / "release"
        self.archive = self.output / ARCHIVE_NAME
        self.checksum = self.archive.with_suffix(".zip.sha256")
        self.assets_list = root / "assets.txt"
        self.bundle_manifest = root / "windows-bundle-files.txt"
        self.bundle_manifest.write_text("\n".join(BUILD_FILES), encoding="utf-8")
        assets = [name.removeprefix("_internal/") for name in BUILD_FILES if name.startswith("_internal/assets/")]
        self.assets_list.write_text("\n".join(assets), encoding="utf-8-sig")
        for name in BUILD_FILES:
            self.write_build_file(name)

    def write_build_file(self, name: str):
        path = self.build / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")

    def run_archive(self, command: str, *args: Union[Path, str]):
        return subprocess.run(
            [sys.executable, str(SCRIPT), command, *map(str, args)],
            capture_output=True,
            text=True,
        )

    def build_release(self):
        return self.run_archive(
            "build", self.build, self.output,
            "--assets-list", self.assets_list, "--bundle-manifest", self.bundle_manifest,
        )

    def assert_rejected(self, result: subprocess.CompletedProcess, reason: str):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("::error::", result.stdout)
        self.assertIn(reason, result.stdout)

    def test_builds_named_zip_and_verifiable_checksum(self):
        result = self.build_release()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with ZipFile(self.archive) as archive:
            self.assertCountEqual(archive.namelist(), [f"project_gameface/{name}" for name in BUILD_FILES])
            self.assertEqual(archive.read("project_gameface/run_app.exe"), b"fixture")
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.assertEqual(self.checksum.read_text(encoding="ascii"), f"{digest}  {ARCHIVE_NAME}\n")
        result = self.run_archive("verify", self.archive)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_rejects_missing_or_empty_required_files(self):
        for name in BUILD_FILES:
            path = self.build / name
            for content in (None, b""):
                with self.subTest(name=name, content=content):
                    if content is None:
                        path.unlink()
                    else:
                        path.write_bytes(content)
                    self.assert_rejected(self.build_release(), name)
                    self.assertFalse(self.archive.exists())
                    self.assertFalse(self.checksum.exists())
                    self.write_build_file(name)

    def test_rejects_excluded_files(self):
        for name in (
            "run_app.py",
            "_internal/src/config_manager.py",
            "_internal/configs/profile_1/cursor.json",
            "_internal/configs/settings.json",
            "_internal/configs/default.json",
            "_internal/configs/default/cursor.json.bak",
            "_internal/assets/backups/profile.json",
            "_internal/assets/recordings/camera.mp4",
            "_internal/assets/benchmarks/results.csv",
            "_internal/assets/private_notes.txt",
            "_internal/assets/profile_1/cursor.json",
            "_internal/local-notes.txt",
            "_internal/mediapipe/local-notes.txt",
        ):
            with self.subTest(name=name):
                self.write_build_file(name)
                self.assert_rejected(self.build_release(), name)
                self.assertFalse(self.archive.exists())
                (self.build / name).unlink()

    def test_requires_dependencies_listed_in_the_pyinstaller_manifest(self):
        dependency = "_internal/runtime-support.dll"
        self.bundle_manifest.write_text("\n".join((*BUILD_FILES, dependency)), encoding="utf-8")

        self.assert_rejected(self.build_release(), dependency)
        self.assertFalse(self.archive.exists())

    def test_rejects_wrong_archive_name(self):
        result = self.run_archive("verify", self.output / "project-gameface-v1.2.3.zip")

        self.assert_rejected(result, ARCHIVE_NAME)

    def test_rejects_missing_empty_and_unreadable_archives(self):
        self.assert_rejected(self.run_archive("verify", self.archive), ARCHIVE_NAME)
        self.output.mkdir(exist_ok=True)
        for content in (b"", b"not a ZIP"):
            with self.subTest(content=content):
                self.archive.write_bytes(content)
                self.assert_rejected(self.run_archive("verify", self.archive), ARCHIVE_NAME)

    def test_checks_member_crc_even_if_the_checksum_matches(self):
        self.output.mkdir()
        with ZipFile(self.archive, "w") as archive:
            for name in BUILD_FILES:
                archive.writestr(f"project_gameface/{name}", b"unique payload" if name == "run_app.exe" else b"other")
        self.archive.write_bytes(self.archive.read_bytes().replace(b"unique payload", b"broken payload", 1))
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.checksum.write_text(f"{digest}  {ARCHIVE_NAME}\n", encoding="ascii")

        self.assert_rejected(self.run_archive("verify", self.archive), "run_app.exe")

    def test_detects_archive_changes_with_intact_zip_members(self):
        result = self.build_release()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with ZipFile(self.archive, "a") as archive:
            archive.comment = b"modified"

        self.assert_rejected(self.run_archive("verify", self.archive), "SHA-256")

    def test_rejects_checksum_for_a_different_filename(self):
        result = self.build_release()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        checksum = self.checksum.read_text(encoding="ascii")
        self.checksum.write_text(checksum.replace(ARCHIVE_NAME, "other.zip"), encoding="ascii")

        self.assert_rejected(self.run_archive("verify", self.archive), "SHA-256")
