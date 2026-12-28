import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests.test_release_archive import ARCHIVE_NAME, BUILD_FILES


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/release_draft.py"
REPO = "Jefrry/project-gameface"
TAG = "v1.2.3"
COMMIT = "a" * 40
REF = f"refs/tags/{TAG}"
URL = f"https://github.com/{REPO}/releases/tag/untagged-fixture"


class ReleaseDraftTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        assets = root / "release-assets"
        assets.mkdir()
        (assets / "build-info.txt").write_bytes(f"{TAG}\n{COMMIT}\n".encode("ascii"))
        self.archive = assets / ARCHIVE_NAME
        self.checksum = self.archive.with_suffix(".zip.sha256")
        self.summary = root / "summary"
        self.summary.touch()
        with ZipFile(self.archive, "w") as archive:
            for name in BUILD_FILES:
                archive.writestr(f"project_gameface/{name}", b"fixture")
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.checksum.write_text(f"{digest}  {ARCHIVE_NAME}\n", encoding="ascii")
        self.releases = [[]]
        self.refs = []
        self.annotated_tags = {}
        self.writes = []
        self.uploaded = {}
        self.upload_fails = False

    def github(self, command, **_kwargs):
        args = command[1:]
        self.assertEqual(command[0], "gh")
        if args == ["api", f"repos/{REPO}/releases?per_page=100", "--paginate", "--slurp"]:
            stdout = json.dumps(self.releases)
        elif args == ["api", f"repos/{REPO}/git/matching-refs/tags/{TAG}"]:
            stdout = json.dumps(self.refs)
        elif args == ["api", f"repos/{REPO}/git/refs", "--method", "POST", "-f", f"ref={REF}", "-f", f"sha={COMMIT}"]:
            self.writes.append("tag")
            stdout = "{}"
        elif args[0] == "api" and args[1].startswith(f"repos/{REPO}/git/tags/"):
            stdout = json.dumps(self.annotated_tags[args[1].rsplit("/", 1)[-1]])
        else:
            self.assertEqual(args[:3], ["release", "create", TAG])
            self.assertCountEqual(
                args[3:],
                [
                    "--repo", REPO, "--target", COMMIT, "--verify-tag", "--draft",
                    "--generate-notes", "--latest=false", str(self.archive), str(self.checksum),
                ],
            )
            self.writes.append("draft")
            if self.upload_fails:
                raise subprocess.CalledProcessError(1, command, stderr="asset upload failed")
            self.uploaded = {Path(path).name: Path(path).read_bytes() for path in args[-2:]}
            stdout = URL + "\n"
        return subprocess.CompletedProcess(command, 0, stdout, "")

    def run_draft(self):
        argv = [str(SCRIPT), TAG, COMMIT, str(self.archive.parent)]
        with patch.object(sys, "argv", argv), patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]):
            with patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(self.summary)), patch(
                "subprocess.run", side_effect=self.github
            ):
                runpy.run_path(str(SCRIPT), run_name="__main__")

    def test_creates_only_a_draft_for_the_build_commit_with_both_assets(self):
        self.refs = [{"ref": f"{REF}0", "object": {"type": "commit", "sha": "b" * 40}}]
        self.run_draft()

        self.assertEqual(self.writes, ["tag", "draft"])
        self.assertEqual(self.uploaded, {
            self.archive.name: self.archive.read_bytes(),
            self.checksum.name: self.checksum.read_bytes(),
        })
        self.assertIn(URL, self.summary.read_text(encoding="utf-8"))

    def test_refuses_published_release_or_existing_draft_on_any_page(self):
        for draft in (False, True):
            with self.subTest(draft=draft):
                self.releases = [[{"tag_name": "v1.0.0", "draft": False}], [{"tag_name": TAG, "draft": draft}]]
                self.assert_rejected()

    def test_refuses_tag_pointing_to_another_commit(self):
        self.refs = [{"ref": REF, "object": {"type": "commit", "sha": "b" * 40}}]
        self.assert_rejected()

    def test_reuses_an_annotated_tag_pointing_to_the_build_commit(self):
        tag_object = "c" * 40
        self.refs = [{"ref": REF, "object": {"type": "tag", "sha": tag_object}}]
        self.annotated_tags[tag_object] = {"object": {"type": "commit", "sha": COMMIT}}
        self.run_draft()

        self.assertEqual(self.writes, ["draft"])

    def test_refuses_missing_or_mismatched_build_outputs(self):
        with patch.object(self, "github", side_effect=AssertionError("GitHub must not be called")):
            self.checksum.write_text("invalid checksum", encoding="ascii")
            self.assert_rejected()
            self.archive.unlink()
            self.assert_rejected()

    def test_refuses_to_create_a_draft_if_the_run_summary_cannot_be_opened(self):
        self.summary = self.summary.parent / "missing-directory" / "summary"

        with self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.writes, [])

    def test_reports_failure_without_a_ready_link_when_upload_fails(self):
        self.upload_fails = True
        with self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.writes, ["tag", "draft"])
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "")

    def assert_rejected(self):
        with self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.writes, [])
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "")
