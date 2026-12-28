import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/release_metadata.py"
COMMIT = "abcdef0123456789abcdef0123456789abcdef01"


class ReleaseMetadataTest(unittest.TestCase):
    def run_metadata(self, source: str, ref: str = "refs/heads/main"):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "src/config_manager.py"
            config.parent.mkdir()
            config.write_text(source, encoding="utf-8")
            output = root / "github-output"
            env = dict(os.environ, GITHUB_REF=ref, GITHUB_SHA=COMMIT, GITHUB_OUTPUT=str(output))
            result = subprocess.run(
                [sys.executable, str(SCRIPT)], cwd=root, env=env, capture_output=True, text=True
            )
            outputs = output.read_text(encoding="utf-8").splitlines() if output.exists() else []
            return result, outputs

    def test_reads_version_without_importing_app_and_records_commit(self):
        result, outputs = self.run_metadata('raise RuntimeError("GUI must not run")\nVERSION = "1.2.3"\n')

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual(outputs, ["version=1.2.3", "tag=v1.2.3", f"commit={COMMIT}"])

    def test_refuses_invalid_or_missing_version(self):
        for source in ('VERSION = "1.2"\n', 'VERSION = "1.2.3-rc1"\n', 'OTHER = "1.2.3"\n'):
            with self.subTest(source=source):
                result, outputs = self.run_metadata(source)

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("::error::", result.stdout)
                self.assertIn("VERSION", result.stdout)
                self.assertIn("MAJOR.MINOR.PATCH", result.stdout)
                self.assertEqual(outputs, [])

    def test_refuses_other_branches_and_tags_before_reading_version(self):
        for ref in ("refs/heads/feature", "refs/tags/main"):
            with self.subTest(ref=ref):
                result, outputs = self.run_metadata('VERSION = "invalid"\n', ref=ref)

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("only from refs/heads/main", result.stdout)
                self.assertIn(ref, result.stdout)
                self.assertEqual(outputs, [])
