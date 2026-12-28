from functools import partial
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from zipfile import ZipFile

from tests.test_release_archive import ARCHIVE_NAME, BUILD_FILES
from tests.test_release_assets import MACOS, WINDOWS, collect_release_assets


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/release_draft.py"
WORKFLOW = SCRIPT.parents[1] / "workflows/release.yml"
REPO = "Jefrry/project-gameface"
TAG = "v1.2.3"
COMMIT = "a" * 40
REF = f"refs/tags/{TAG}"
URL = f"https://github.com/{REPO}/releases/tag/untagged-fixture"
RELEASES = f"repos/{REPO}/releases"
RELEASE_ID = 42
SETTINGS_TOKEN = "test-settings-token"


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
        self.assets = {}
        self.next_asset_id = 1
        self.failed_asset = None
        self.truncated_asset = None
        self.before_asset_list = None
        self.after_asset_delete = None
        self.before_asset_delete = None
        self.immutable_releases = True

    def add_asset(self, name, data, state="uploaded"):
        asset_id = self.next_asset_id
        self.next_asset_id += 1
        asset = {"id": asset_id, "name": name, "state": state, "size": len(data)}
        self.assets[asset_id] = (asset, data)
        return asset

    @property
    def uploaded(self):
        return {asset["name"]: data for asset, data in self.assets.values() if asset["state"] == "uploaded"}

    def existing_draft(self):
        draft = {"id": RELEASE_ID, "tag_name": TAG, "draft": True, "html_url": URL, "body": "Owner's edits"}
        self.releases = [[], [draft]]
        self.refs = [{"ref": REF, "object": {"type": "commit", "sha": COMMIT}}]
        self.add_asset(self.archive.name, b"old zip")
        self.add_asset(self.checksum.name, b"old checksum")
        return draft

    def github(self, command, **_kwargs):
        args = command[1:]
        self.assertEqual(command[0], "gh")
        stdout = ""
        if args == ["api", f"repos/{REPO}/immutable-releases"]:
            self.assertEqual(_kwargs["env"]["GH_TOKEN"], SETTINGS_TOKEN)
            self.assertNotIn("RELEASE_SETTINGS_TOKEN", _kwargs["env"])
            if not self.immutable_releases:
                raise subprocess.CalledProcessError(1, command, stderr="Not Found (HTTP 404)")
            stdout = json.dumps({"enabled": True})
        elif args == ["api", f"{RELEASES}?per_page=100", "--paginate", "--slurp"]:
            stdout = json.dumps(self.releases)
        elif args == ["api", f"repos/{REPO}/git/matching-refs/tags/{TAG}"]:
            stdout = json.dumps(self.refs)
        elif args == ["api", f"repos/{REPO}/git/refs", "--method", "POST", "-f", f"ref={REF}", "-f", f"sha={COMMIT}"]:
            self.assertFalse(any(ref["ref"] == REF for ref in self.refs))
            self.writes.append("tag")
            self.refs.append({"ref": REF, "object": {"type": "commit", "sha": COMMIT}})
            stdout = "{}"
        elif args[0] == "api" and args[1].startswith(f"repos/{REPO}/git/tags/"):
            stdout = json.dumps(self.annotated_tags[args[1].rsplit("/", 1)[-1]])
        elif args[:4] == ["api", RELEASES, "--method", "POST"]:
            self.assertCountEqual(args[4:], [
                "-f", f"tag_name={TAG}", "-f", f"target_commitish={COMMIT}",
                "-F", "draft=true", "-F", "generate_release_notes=true", "-f", "make_latest=false",
            ])
            self.assertFalse(any(release["tag_name"] == TAG for page in self.releases for release in page))
            self.writes.append("draft")
            draft = {"id": RELEASE_ID, "tag_name": TAG, "draft": True, "html_url": URL, "body": "Generated notes"}
            self.releases[-1].append(draft)
            stdout = json.dumps(draft)
        elif args == ["api", f"{RELEASES}/{RELEASE_ID}"]:
            stdout = json.dumps(self.releases[-1][0])
        elif args == ["api", f"{RELEASES}/{RELEASE_ID}/assets?per_page=100", "--paginate", "--slurp"]:
            if self.before_asset_list:
                self.before_asset_list()
                self.before_asset_list = None
            stdout = json.dumps([[asset for asset, _ in self.assets.values()]])
        elif args[0] == "api" and args[1].startswith(f"{RELEASES}/assets/"):
            self.assertEqual(args[2:], ["--method", "DELETE"])
            if self.before_asset_delete:
                self.before_asset_delete()
            if self.immutable_releases and not self.releases[-1][0]["draft"]:
                raise subprocess.CalledProcessError(1, command, stderr="Release is immutable")
            asset, _ = self.assets.pop(int(args[1].rsplit("/", 1)[-1]))
            self.writes.append(f"delete {asset['name']}")
            if self.after_asset_delete:
                self.after_asset_delete()
                self.after_asset_delete = None
        elif args[0] == "api" and args[1].startswith(f"https://uploads.github.com/{RELEASES}/{RELEASE_ID}/assets?"):
            name, = parse_qs(urlparse(args[1]).query)["name"]
            path = Path(args[args.index("--input") + 1])
            data = path.read_bytes()
            self.assertCountEqual(args[2:], [
                "--method", "POST", "--input", str(path),
                "-H", "Content-Type: application/octet-stream", "-H", f"Content-Length: {len(data)}",
            ])
            self.assertEqual(name, path.name)
            self.assertNotIn(name, [asset["name"] for asset, _ in self.assets.values()])
            self.writes.append(f"upload {name}")
            if name == self.failed_asset:
                self.add_asset(name, b"", state="starter")
                raise subprocess.CalledProcessError(1, command, stderr="asset upload failed")
            stored_data = data[:-1] if name == self.truncated_asset else data
            stdout = json.dumps(self.add_asset(name, stored_data))
        else:
            self.fail(f"Unexpected GitHub command: {command}")
        return subprocess.CompletedProcess(command, 0, stdout, "")

    def run_draft(self, assets=None, settings_token=SETTINGS_TOKEN):
        argv = [str(SCRIPT), TAG, COMMIT, str(assets or self.archive.parent)]
        with patch.object(sys, "argv", argv), patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]):
            with patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(self.summary), RELEASE_SETTINGS_TOKEN=settings_token), patch(
                "subprocess.run", side_effect=self.github
            ):
                runpy.run_path(str(SCRIPT), run_name="__main__")

    def test_creates_only_a_draft_for_the_build_commit_with_both_assets(self):
        self.refs = [{"ref": f"{REF}0", "object": {"type": "commit", "sha": "b" * 40}}]
        self.run_draft()

        self.assertEqual(self.writes[:2], ["tag", "draft"])
        self.assert_build_uploaded()
        self.assertIn(URL, self.summary.read_text(encoding="utf-8"))

    def test_refuses_published_release_on_any_page(self):
        self.releases = [[{"tag_name": "v1.0.0", "draft": False}], [{"tag_name": TAG, "draft": False}]]
        self.assert_rejected()

    def test_refuses_to_mutate_if_immutable_releases_are_disabled(self):
        self.immutable_releases = False

        self.assert_rejected()
        self.assertEqual(self.refs, [])
        self.assertEqual(self.releases, [[]])

    def test_refuses_to_mutate_without_the_settings_token(self):
        self.existing_draft()
        with self.assertRaises(SystemExit) as failure:
            self.run_draft(settings_token="")

        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.writes, [])

    def test_reuses_draft_and_preserves_owner_notes(self):
        draft = self.existing_draft()
        self.add_asset("owner-attachment.txt", b"owner attachment")

        self.run_draft()

        self.assertEqual(self.releases, [[], [draft]])
        self.assertEqual(draft["body"], "Owner's edits")
        self.assertNotIn("draft", self.writes)
        self.assert_build_uploaded()
        self.assertEqual(self.uploaded["owner-attachment.txt"], b"owner attachment")
        self.assertIn(URL, self.summary.read_text(encoding="utf-8"))

    def test_refuses_a_draft_published_after_initial_lookup(self):
        draft = self.existing_draft()
        original_assets = self.uploaded

        def publish_draft():
            draft["draft"] = False

        self.before_asset_list = publish_draft
        self.assert_rejected()

        self.assertEqual(self.uploaded, original_assets)
        self.assertEqual(draft["body"], "Owner's edits")

    def test_stops_mutating_assets_if_owner_publishes_mid_update(self):
        draft = self.existing_draft()

        def publish_draft():
            draft["draft"] = False

        self.after_asset_delete = publish_draft
        with self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.uploaded, {self.archive.name: b"old zip"})
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "")

    def test_github_blocks_delete_if_owner_publishes_after_the_draft_check(self):
        draft = self.existing_draft()
        original_assets = self.uploaded

        def publish_draft():
            draft["draft"] = False

        self.before_asset_delete = publish_draft
        self.assert_rejected()
        self.assertFalse(draft["draft"])
        self.assertEqual(self.uploaded, original_assets)

    def test_draft_job_serializes_release_mutations_by_tag(self):
        self.assertRegex(
            WORKFLOW.read_text(encoding="utf-8"),
            r"(?m)^  draft-release:\n(?:^    .*\n)*?^    concurrency:\n"
            r"^      group: release-draft-\$\{\{ needs\.[\w-]+\.outputs\.tag \}\}\n"
            r"^      cancel-in-progress: false$",
        )

    def test_waiting_run_refuses_release_published_after_the_first_run(self):
        self.run_draft()
        published = self.releases[-1][0]
        published["draft"] = False
        original_assets = self.uploaded
        original_refs = json.dumps(self.refs)
        self.writes.clear()
        self.summary.write_text("", encoding="utf-8")

        self.assert_rejected()

        self.assertEqual(self.uploaded, original_assets)
        self.assertEqual(json.dumps(self.refs), original_refs)
        self.assertEqual(len(self.releases[-1]), 1)

    def test_refuses_tag_pointing_to_another_commit(self):
        self.existing_draft()
        self.refs[0]["object"]["sha"] = "b" * 40
        self.assert_rejected()
        self.assertEqual(self.refs[0]["object"]["sha"], "b" * 40)

    def test_refuses_to_assign_a_missing_tag_to_a_draft_with_existing_assets(self):
        self.existing_draft()
        self.refs.clear()
        original_assets = self.uploaded

        self.assert_rejected()

        self.assertEqual(self.uploaded, original_assets)
        self.assertEqual(self.refs, [])

    def test_reuses_an_annotated_tag_pointing_to_the_build_commit(self):
        tag_object = "c" * 40
        self.refs = [{"ref": REF, "object": {"type": "tag", "sha": tag_object}}]
        self.annotated_tags[tag_object] = {"object": {"type": "commit", "sha": COMMIT}}
        self.run_draft()

        self.assertNotIn("tag", self.writes)
        self.assert_build_uploaded()

    def test_refuses_missing_or_mismatched_build_outputs(self):
        with patch.object(self, "github", side_effect=AssertionError("GitHub must not be called")):
            self.checksum.write_text("invalid checksum", encoding="ascii")
            self.assert_rejected()
            self.archive.unlink()
            self.assert_rejected()

    def test_refreshes_an_existing_draft_only_with_the_complete_platform_set(self):
        draft = self.existing_draft()
        original_assets = self.uploaded
        assets = self.archive.parent
        windows_dir = assets / f"{ARCHIVE_NAME}-{TAG}-{COMMIT}"
        windows_dir.mkdir()
        for path in (self.archive, self.checksum, assets / "build-info.txt"):
            path.rename(windows_dir / path.name)

        collect_matrix = partial(collect_release_assets, targets=(WINDOWS, MACOS))
        with patch("release_assets.collect_release_assets", collect_matrix):
            with patch.object(self, "github", side_effect=AssertionError("GitHub must not be called")):
                with self.assertRaises(SystemExit) as failure:
                    self.run_draft(assets)
            self.assertEqual(failure.exception.code, 1)
            self.assertEqual(self.uploaded, original_assets)
            self.assertEqual(self.summary.read_text(encoding="utf-8"), "")

            macos_dir = assets / f"{MACOS.archive_name}-{TAG}-{COMMIT}"
            macos_dir.mkdir()
            (macos_dir / "build-info.txt").write_bytes(f"{TAG}\n{COMMIT}\n".encode("ascii"))
            macos_archive = macos_dir / MACOS.archive_name
            with ZipFile(macos_archive, "w") as archive:
                archive.writestr("Gameface.app/Contents/MacOS/Gameface", b"fixture")
            macos_checksum = macos_archive.with_suffix(".zip.sha256")
            digest = hashlib.sha256(macos_archive.read_bytes()).hexdigest()
            macos_checksum.write_bytes(f"{digest}  {macos_archive.name}\n".encode("ascii"))
            self.run_draft(assets)

        expected_assets = (
            windows_dir / self.archive.name,
            windows_dir / self.checksum.name,
            macos_archive,
            macos_checksum,
        )
        self.assertEqual(self.uploaded, {path.name: path.read_bytes() for path in expected_assets})
        self.assertEqual(self.releases, [[], [draft]])
        self.assertEqual(draft["body"], "Owner's edits")
        self.assertIn(URL, self.summary.read_text(encoding="utf-8"))

    def test_refuses_to_create_a_draft_if_the_run_summary_cannot_be_opened(self):
        self.summary = self.summary.parent / "missing-directory" / "summary"

        with self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.writes, [])

    def test_recovers_full_set_after_failure_leaves_partial_draft(self):
        self.existing_draft()
        self.failed_asset = self.checksum.name
        output = io.StringIO()
        with patch("sys.stdout", output), self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertIn("asset upload failed", output.getvalue())
        self.assertIn("rerun the workflow", output.getvalue())
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "")
        self.assertEqual(self.uploaded, {self.archive.name: self.archive.read_bytes()})

        self.failed_asset = None
        self.run_draft()

        self.assertNotIn("draft", self.writes)
        self.assertTrue(self.releases[-1][0]["draft"])
        self.assert_build_uploaded()
        self.assertEqual(len(self.assets), 2)
        self.assertIn(URL, self.summary.read_text(encoding="utf-8"))

    def test_does_not_upload_a_checksum_for_an_unconfirmed_archive(self):
        self.truncated_asset = self.archive.name
        with self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertNotIn(self.checksum.name, self.uploaded)
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "")

    def assert_build_uploaded(self):
        self.assertEqual(self.uploaded[self.archive.name], self.archive.read_bytes())
        self.assertEqual(self.uploaded[self.checksum.name], self.checksum.read_bytes())

    def assert_rejected(self):
        with self.assertRaises(SystemExit) as failure:
            self.run_draft()

        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(self.writes, [])
        self.assertEqual(self.summary.read_text(encoding="utf-8"), "")
