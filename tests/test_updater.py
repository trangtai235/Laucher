import hashlib
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

import main as app_main
from nexus import APP_VERSION
from nexus.config import get_data_dir
from nexus.ui.dialogs.update_dialog import UpdateDialog
from nexus.ui.widgets.sidebar import Sidebar
from nexus.ui.widgets.topbar import TopBar
from nexus.updater import (
    GitUpdateInfo,
    ReleaseInfo,
    UpdateCheckResult,
    apply_installer_update,
    apply_source_zip_update,
    build_relaunch_command,
    check_git_updates,
    check_latest_release,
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

    def test_check_latest_release_fallback_skips_draft(self):
        resp_404 = MagicMock(status_code=404)
        resp_list = MagicMock(status_code=200)
        resp_list.raise_for_status.return_value = None
        resp_list.json.return_value = [
            {"tag_name": "v0.0.5-draft", "draft": True, "assets": []},
            {
                "tag_name": "v0.0.4",
                "draft": False,
                "name": "Nexus v0.0.4",
                "body": "Fallback release",
                "html_url": "https://github.com/trangtai235/Laucher/releases/tag/v0.0.4",
                "zipball_url": "https://api.github.com/repos/trangtai235/Laucher/zipball/v0.0.4",
                "assets": [],
            },
        ]
        with patch("nexus.updater.requests.get", side_effect=[resp_404, resp_list]) as mock_get:
            info = check_latest_release()
        self.assertEqual(mock_get.call_count, 2)
        self.assertIsNotNone(info)
        self.assertEqual(info.version, "0.0.4")
        self.assertEqual(info.zipball_url, "https://api.github.com/repos/trangtai235/Laucher/zipball/v0.0.4")

    def test_check_git_updates_behind_and_dirty(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / ".git").mkdir()

            def fake_run(cmd, **kwargs):
                args = cmd[1:]
                if args[:2] == ["rev-parse", "--abbrev-ref"]:
                    return subprocess.CompletedProcess(cmd, 0, "main\n", "")
                if args[:2] == ["fetch", "--quiet"]:
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                if args == ["rev-parse", "--short", "HEAD"]:
                    return subprocess.CompletedProcess(cmd, 0, "aaa1111\n", "")
                if args == ["rev-parse", "--short", "origin/main"]:
                    return subprocess.CompletedProcess(cmd, 0, "bbb2222\n", "")
                if args[:2] == ["rev-list", "--count"]:
                    return subprocess.CompletedProcess(cmd, 0, "2\n", "")
                if args[0] == "log":
                    return subprocess.CompletedProcess(
                        cmd, 0, "bbb2222 feat: add auto update\nccc3333 fix: tray menu\n", ""
                    )
                if args[0] == "status":
                    return subprocess.CompletedProcess(cmd, 0, " M README.md\n", "")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with patch("nexus.updater.subprocess.run", side_effect=fake_run):
                info = check_git_updates(repo)
            self.assertTrue(info.is_git)
            self.assertEqual(info.branch, "main")
            self.assertEqual(info.local_sha, "aaa1111")
            self.assertEqual(info.remote_sha, "bbb2222")
            self.assertEqual(info.behind_count, 2)
            self.assertEqual(len(info.commits), 2)
            self.assertTrue(info.dirty)
            self.assertEqual(info.error, "")

    def test_check_git_updates_network_error(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / ".git").mkdir()

            def fake_run(cmd, **kwargs):
                args = cmd[1:]
                if args[:2] == ["rev-parse", "--abbrev-ref"]:
                    return subprocess.CompletedProcess(cmd, 0, "main\n", "")
                if args[:2] == ["fetch", "--quiet"]:
                    return subprocess.CompletedProcess(cmd, 128, "", "fatal: Could not resolve host: github.com")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with patch("nexus.updater.subprocess.run", side_effect=fake_run):
                info = check_git_updates(repo)
            self.assertTrue(info.is_git)
            self.assertIn("phân giải", info.error.lower())

    def test_build_relaunch_command_and_parse_wait_pid(self):
        frozen_cmd = build_relaunch_command(
            Path(r"C:\Apps\Nexus"), is_frozen=True, executable=r"C:\Apps\Nexus\NexusGameLauncher.exe", current_pid=4321
        )
        self.assertEqual(frozen_cmd, [r"C:\Apps\Nexus\NexusGameLauncher.exe", "--wait-pid", "4321"])

        with tempfile.TemporaryDirectory() as td:
            fake_bin = Path(td)
            py = fake_bin / "python.exe"
            pyw = fake_bin / "pythonw.exe"
            py.write_bytes(b"")
            pyw.write_bytes(b"")
            src_cmd = build_relaunch_command(fake_bin, is_frozen=False, executable=str(py), current_pid=99)
            self.assertEqual(src_cmd[0], str(pyw))
            self.assertEqual(src_cmd[1], str(fake_bin / "main.py"))
            self.assertEqual(src_cmd[2:], ["--wait-pid", "99"])

        self.assertEqual(app_main._parse_wait_pid(["main.py", "--wait-pid", "1234"]), 1234)
        self.assertEqual(app_main._parse_wait_pid(["main.py", "--wait-pid=5678"]), 5678)
        self.assertIsNone(app_main._parse_wait_pid(["main.py", "--wait-pid", "bad"]))
        self.assertIsNone(app_main._parse_wait_pid(["main.py"]))

    def test_apply_installer_update_generates_bat(self):
        with tempfile.TemporaryDirectory() as td:
            installer = Path(td) / "NexusGameLauncher-Setup-v0.0.4.exe"
            installer.write_bytes(b"MZ-fake")
            relaunch = Path(td) / "NexusGameLauncher.exe"
            with patch("nexus.updater.subprocess.Popen") as mock_popen:
                ok = apply_installer_update(installer, current_pid=424242, relaunch_exe=relaunch)
            self.assertTrue(ok)
            mock_popen.assert_called_once()
            bat_path = Path(mock_popen.call_args[0][0][2])
            try:
                content = bat_path.read_text(encoding="utf-8")
                self.assertIn("/SILENT /NORESTART /CLOSEAPPLICATIONS", content)
                self.assertIn(str(relaunch), content)
            finally:
                if bat_path.exists():
                    bat_path.unlink()

    def test_apply_source_zip_update_protects_data_and_git(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            zip_path = tmp_path / "src.zip"
            app_dir = tmp_path / "app"
            app_dir.mkdir()
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("repo-main/main.py", "print('ok')")
                zf.writestr("repo-main/data/library.db", "SHOULD_BE_REMOVED")
                zf.writestr("repo-main/.git/HEAD", "ref: refs/heads/main")

            with patch("nexus.updater.subprocess.Popen") as mock_popen:
                ok = apply_source_zip_update(zip_path, app_dir, current_pid=515151)
            self.assertTrue(ok)
            bat_path = Path(mock_popen.call_args[0][0][2])
            content = bat_path.read_text(encoding="utf-8")
            try:
                self.assertIn("xcopy", content)
                self.assertIn(str(app_dir), content)
                self.assertIn("main.py", content)
                # Confirm staged folder excluded data and .git
                import re
                m = re.search(r'xcopy "([^"]+)\\\*"', content)
                self.assertIsNotNone(m)
                staged_root = Path(m.group(1))
                self.assertTrue((staged_root / "main.py").is_file())
                self.assertFalse((staged_root / "data").exists())
                self.assertFalse((staged_root / ".git").exists())
                import shutil
                shutil.rmtree(staged_root.parent, ignore_errors=True)
            finally:
                if bat_path.exists():
                    bat_path.unlink()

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

    def test_update_dialog_states_and_signal(self):
        # 1) Up-to-date
        up_res = UpdateCheckResult(
            current_version=APP_VERSION,
            release=ReleaseInfo(
                version=APP_VERSION,
                tag_name=f"v{APP_VERSION}",
                name=f"v{APP_VERSION}",
                body="Current",
                html_url="https://github.com/trangtai235/Laucher/releases",
            ),
            has_release_update=False,
            checked_at="15:00:00 30/12/2026",
        )
        dlg = UpdateDialog(check_result=up_res, auto_check=False)
        self.assertIn("mới nhất", dlg._title_lbl.text().lower())
        self.assertIn("Đã mới nhất", dlg._state_pill.text())
        dlg.close()

        # 2) Git commits behind
        git_res = UpdateCheckResult(
            current_version=APP_VERSION,
            git_info=GitUpdateInfo(
                is_git=True,
                branch="main",
                local_sha="1111111",
                remote_sha="2222222",
                behind_count=3,
                commits=["2222222 feat: direct updater", "3333333 fix: icon"],
            ),
            checked_at="15:01:00 30/12/2026",
        )
        dlg2 = UpdateDialog(check_result=git_res, auto_check=False)
        self.assertTrue(git_res.has_update)
        self.assertEqual(git_res.badge_label, "+3 mới")
        self.assertIn("3 thay đổi mới", dlg2._title_lbl.text())
        self.assertIn("2222222 feat: direct updater", dlg2._notes_edit.toPlainText())
        dlg2.close()

        # 3) Network error + check_completed signal emission
        err_res = UpdateCheckResult(current_version=APP_VERSION, error="Không thể kết nối GitHub.")
        dlg3 = UpdateDialog(auto_check=False)
        emitted = []
        dlg3.check_completed.connect(emitted.append)
        dlg3._on_check_done(err_res)
        self.assertEqual(len(emitted), 1)
        self.assertIn("Lỗi kết nối", dlg3._state_pill.text())
        self.assertIn("Không thể kết nối GitHub", dlg3._status_lbl.text())
        dlg3.close()

    def test_sidebar_and_topbar_update_badges(self):
        sb = Sidebar()
        self.assertEqual(sb._upd_lbl.text(), "Phiên bản")
        self.assertTrue(sb._upd_dot.isHidden())
        self.assertEqual(sb._upd_pill.text(), f"v{APP_VERSION}")
        sb.set_update_status(True, "v0.0.9")
        self.assertEqual(sb._upd_lbl.text(), "Cập nhật mới")
        self.assertFalse(sb._upd_dot.isHidden())
        self.assertEqual(sb._upd_pill.text(), "v0.0.9")
        sb.set_update_status(False, f"v{APP_VERSION}")
        self.assertEqual(sb._upd_lbl.text(), "Phiên bản")
        self.assertTrue(sb._upd_dot.isHidden())
        sb.close()

        tb = TopBar()
        tb.show_update_available("v0.0.9")
        self.assertEqual(tb._btn_update.text(), "Cập nhật v0.0.9")
        self.assertFalse(tb._btn_update.isHidden())
        tb.show_update_available("+3 mới")
        self.assertEqual(tb._btn_update.text(), "Cập nhật (+3 mới)")
        tb.hide_update_available()
        self.assertTrue(tb._btn_update.isHidden())
        tb.close()


if __name__ == "__main__":
    unittest.main()
