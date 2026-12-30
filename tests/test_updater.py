import hashlib
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from nexus.config import get_data_dir
from nexus.ui.dialogs.update_dialog import UpdateDialog
from nexus.updater import (
    ReleaseInfo,
    is_newer_version,
    parse_sha256sums,
    parse_version,
    select_release_assets,
    verify_file_sha256,
)


class TestUpdaterAndPackaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def test_parse_and_compare_versions(self):
        self.assertEqual(parse_version("v2.2.0"), (2, 2, 0))
        self.assertEqual(parse_version("2.10.1-beta"), (2, 10, 1))
        self.assertEqual(parse_version("invalid"), (0,))

        self.assertTrue(is_newer_version("v2.2.0", "2.1.0"))
        self.assertTrue(is_newer_version("2.10.0", "2.9.9"))
        self.assertFalse(is_newer_version("v2.2.0", "2.2.0"))
        self.assertFalse(is_newer_version("v2.1.0", "2.2.0"))

    def test_select_release_assets(self):
        assets = [
            {
                "name": "NexusGameLauncher-Setup-v2.2.0.exe",
                "browser_download_url": "https://example.com/setup.exe",
                "size": 25000000,
            },
            {
                "name": "NexusGameLauncher-Portable-v2.2.0-win64.zip",
                "browser_download_url": "https://example.com/portable.zip",
                "size": 28000000,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.com/SHA256SUMS.txt",
                "size": 190,
            },
        ]
        picked = select_release_assets(assets)
        self.assertEqual(picked["installer_name"], "NexusGameLauncher-Setup-v2.2.0.exe")
        self.assertEqual(picked["portable_name"], "NexusGameLauncher-Portable-v2.2.0-win64.zip")
        self.assertEqual(picked["sha256sums_url"], "https://example.com/SHA256SUMS.txt")

    def test_sha256sums_parsing_and_verification(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "demo.exe"
            payload = b"nexus-installer-bytes"
            f.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()

            sums = parse_sha256sums(f"{digest}  demo.exe\n# comment\nbadline\n")
            self.assertEqual(sums["demo.exe"], digest)
            self.assertTrue(verify_file_sha256(f, digest))
            self.assertFalse(verify_file_sha256(f, "0" * 64))

    def test_data_dir_env_override(self):
        old = os.environ.get("NEXUS_DATA_DIR")
        try:
            with tempfile.TemporaryDirectory() as td:
                os.environ["NEXUS_DATA_DIR"] = td
                self.assertEqual(get_data_dir(), Path(td))
        finally:
            if old is None:
                os.environ.pop("NEXUS_DATA_DIR", None)
            else:
                os.environ["NEXUS_DATA_DIR"] = old

    def test_update_dialog_smoke_offline(self):
        info = ReleaseInfo(
            version="2.3.0",
            tag_name="v2.3.0",
            name="Nexus v2.3.0",
            body="- Performance polish",
            html_url="https://github.com/trangtai235/Laucher/releases/tag/v2.3.0",
            published_at="2026-12-30T07:00:00Z",
            installer_url="https://example.com/setup.exe",
            installer_name="NexusGameLauncher-Setup-v2.3.0.exe",
        )
        dlg = UpdateDialog(release_info=info, auto_check=False)
        self.assertIn("2.3.0", dlg._title_lbl.text())
        self.assertIn("Performance polish", dlg._notes_edit.toPlainText())
        dlg.close()


if __name__ == "__main__":
    unittest.main()
