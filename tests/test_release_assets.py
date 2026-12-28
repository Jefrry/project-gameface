import hashlib
from pathlib import Path
from shutil import rmtree
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests.test_release_archive import BUILD_FILES


SCRIPTS = Path(__file__).resolve().parents[1] / ".github/scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    from release_assets import collect_release_assets
    from release_targets import ReleaseTarget

TAG = "v1.2.3"
COMMIT = "a" * 40
WINDOWS = ReleaseTarget("windows", "x64", "windows-2022", "3.9.13")
MACOS = ReleaseTarget("macos", "arm64", "fixture-runner", "3.9.13")
WINDOWS_STEM = "project-gameface-windows-x64"
MACOS_STEM = "project-gameface-macos-arm64"


class ReleaseAssetsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.windows = self.write_artifact(WINDOWS_STEM, BUILD_FILES)
        self.macos = self.write_artifact(MACOS_STEM, ("Gameface.app/Contents/MacOS/Gameface",))

    def write_artifact(self, stem, files):
        directory = self.root / f"{stem}.zip-{TAG}-{COMMIT}"
        directory.mkdir()
        archive = directory / f"{stem}.zip"
        with ZipFile(archive, "w") as bundle:
            for name in files:
                bundle.writestr(f"project_gameface/{name}", b"fixture")
        self.write_checksum(archive)
        (directory / "build-info.txt").write_bytes(f"{TAG}\n{COMMIT}\n".encode("ascii"))
        return archive

    def write_checksum(self, archive):
        checksum = archive.with_suffix(".zip.sha256")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))

    def test_collects_the_archive_and_checksum_of_each_required_target(self):
        self.assertEqual(
            collect_release_assets(self.root, TAG, COMMIT, (WINDOWS, MACOS)),
            [self.windows, self.windows.with_suffix(".zip.sha256"), self.macos, self.macos.with_suffix(".zip.sha256")],
        )

    def test_refuses_a_result_from_another_version_or_commit(self):
        for tag, commit in (("v1.2.4", COMMIT), (TAG, "b" * 40)):
            with self.subTest(tag=tag, commit=commit):
                (self.macos.parent / "build-info.txt").write_bytes(f"{tag}\n{commit}\n".encode("ascii"))
                with self.assertRaisesRegex(ValueError, "Expected build metadata"):
                    collect_release_assets(self.root, TAG, COMMIT, (WINDOWS, MACOS))

    def test_refuses_a_missing_target(self):
        rmtree(self.macos.parent)
        with self.assertRaisesRegex(ValueError, "missing.*project-gameface-macos-arm64"):
            collect_release_assets(self.root, TAG, COMMIT, (WINDOWS, MACOS))

    def test_refuses_a_duplicate_target_result(self):
        (self.root / f"{MACOS_STEM}.zip-{TAG}-{'b' * 40}").mkdir()
        with self.assertRaisesRegex(ValueError, "unexpected.*project-gameface-macos-arm64"):
            collect_release_assets(self.root, TAG, COMMIT, (WINDOWS, MACOS))

    def test_refuses_duplicate_required_archive_names(self):
        with self.assertRaisesRegex(ValueError, "unique archive names"):
            collect_release_assets(self.root, TAG, COMMIT, (WINDOWS, MACOS, MACOS))

    def test_refuses_a_corrupt_archive_even_with_a_matching_checksum(self):
        self.macos.write_bytes(b"not a ZIP")
        self.write_checksum(self.macos)
        with self.assertRaisesRegex(ValueError, "Cannot read .*project-gameface-macos-arm64"):
            collect_release_assets(self.root, TAG, COMMIT, (WINDOWS, MACOS))

    def test_refuses_a_missing_checksum(self):
        self.macos.with_suffix(".zip.sha256").unlink()
        with self.assertRaisesRegex(ValueError, "missing.*project-gameface-macos-arm64.zip.sha256"):
            collect_release_assets(self.root, TAG, COMMIT, (WINDOWS, MACOS))
