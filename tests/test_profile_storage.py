import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.config_manager import ConfigManager
from src.profile_storage import ProfileStorage, read_object


class LegacyImportTest(unittest.TestCase):
    def test_default_stays_first_across_import_switch_and_restart(self):
        template = Path(__file__).resolve().parents[1] / "configs" / "default"
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "user"
            source = Path(tmp) / "configs"
            for name in ("Arc", "Dota", "default (2)"):
                shutil.copytree(template, source / name)
            (source / "default.json").write_text('{"default": "Dota"}', encoding="utf-8")

            def start_manager():
                with patch.dict(ConfigManager._instances, clear=True), patch(
                    "src.config_manager.tk.StringVar"
                ), patch("src.profile_storage.user_data_path", return_value=root):
                    manager = ConfigManager()
                manager.start()
                return manager

            manager = start_manager()
            expected = ["default", "Arc", "Dota", "default (2)"]
            manager.import_profiles(source)
            self.assertEqual(manager.list_profile(), expected)
            self.assertEqual(manager.active_profile_id, manager.profile_ids["Dota"])
            manager.switch_profile("Arc")
            self.assertEqual(manager.list_profile(), expected)
            manager = start_manager()
            self.assertEqual(manager.active_profile_id, manager.profile_ids["Arc"])
            self.assertEqual(manager.list_profile(), expected)

    def test_build_root_prefers_external_profiles_over_bundled_examples(self):
        template = Path(__file__).resolve().parents[1] / "configs" / "default"
        with TemporaryDirectory() as tmp:
            build = Path(tmp) / "old"
            external = build / "configs"
            bundled = build / "_internal" / "configs"
            for name in ("Dota", "hades"):
                shutil.copytree(template, external / name)
            (external / "default.json").write_text('{"default": "hades"}', encoding="utf-8")
            shutil.copytree(template, bundled / "profile_1")

            storage = ProfileStorage(template, Path(tmp) / "user")
            with storage.write_operation():
                storage.open_settings()
            storage.import_profiles(build)
            profiles = storage.list_profiles()
            self.assertEqual(set(profiles), {"default", "Dota", "hades"})
            self.assertEqual(read_object(storage.settings)["active_profile_id"], profiles["hades"])

            # Explicit selection still allows importing from the other directory.
            storage.import_profiles(bundled)
            self.assertIn("profile_1", storage.list_profiles())
