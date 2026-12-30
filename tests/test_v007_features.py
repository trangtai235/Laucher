import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")

from PyQt5.QtWidgets import QApplication

from nexus.database import GameDatabase
from nexus.launcher import GameLauncher, _apply_cpu_priority, _launch_companion_apps
from nexus.library_doctor import clean_orphan_cache_files, scan_library_health
from nexus.models import Game, GameFolder
from nexus.ui.dialogs.library_doctor_dialog import LibraryDoctorDialog
from nexus.ui.dialogs.theme_dialog import ThemeCustomizerDialog
from nexus.ui.dialogs.update_dialog import UpdateDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.theme import (
    CUSTOM_THEME_KEY,
    THEMES,
    build_custom_theme,
    get_all_themes,
    get_stylesheet,
    set_custom_theme_colors,
)
from nexus.ui.widgets.virtual_game_grid import VirtualGameGridView
from nexus.updater import fetch_release_history


class TestV007Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = GameDatabase(Path(self._tmp.name) / "v007.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_custom_theme_engine_and_dialog(self):
        self.assertEqual(len(THEMES), 5)
        self.assertIn(CUSTOM_THEME_KEY, get_all_themes())

        pal = build_custom_theme({"bg": "#080716", "surface": "#161233", "accent": "#fff", "accent2": "badhex", "play": "#10b981"})
        self.assertEqual(pal["accent"], "#FFFFFF")
        self.assertEqual(pal["accent_fg"], "#06111F")  # dark fg on bright white accent
        self.assertTrue(pal["accent2"].startswith("#"))

        set_custom_theme_colors({"accent": "#EC4899", "accent2": "#06B6D4"})
        qss = get_stylesheet(CUSTOM_THEME_KEY)
        self.assertIn("#EC4899", qss)
        self.assertNotIn("{p[", qss)

        dlg = ThemeCustomizerDialog()
        dlg._apply_preset({"bg": "#080716", "surface": "#161233", "accent": "#2DD4BF", "accent2": "#38BDF8", "play": "#22C55E"})
        dlg._on_save()
        self.assertEqual(dlg.result_colors["accent"], "#2DD4BF")
        dlg.close()

    def test_db_profile_fields_bulk_ops_and_json_roundtrip(self):
        g1 = self.db.add_game(
            Game(
                title="ĐTCL",
                platform="riot",
                executable_path=r"C:\Riot\RiotClientServices.exe",
                completion_status="daily",
                cpu_priority="high",
                companion_apps=[{"name": "MetaTFT", "path": r"C:\Apps\MetaTFT.exe", "args": "", "auto_close": True}],
            )
        )
        g2 = self.db.add_game(Game(title="GTA V", platform="steam", executable_path=r"C:\Games\gta5.exe"))
        f1 = self.db.add_folder(GameFolder(name="Top Picks", color="#38BDF8"))

        loaded = self.db.get_game(g1.id)
        self.assertEqual(loaded.completion_status, "daily")
        self.assertEqual(loaded.cpu_priority, "high")
        self.assertEqual(loaded.companion_apps[0]["name"], "MetaTFT")

        self.assertEqual(self.db.bulk_update_status([g1.id, g2.id], "completed"), 2)
        self.assertEqual(self.db.get_game(g2.id).completion_status, "completed")
        self.assertEqual(self.db.bulk_add_to_folder([g1.id, g2.id], f1.id), 2)
        self.assertEqual(self.db.get_folder_game_ids(f1.id), {g1.id, g2.id})
        self.assertEqual(self.db.bulk_set_hidden([g2.id], True), 1)
        self.assertTrue(self.db.get_game(g2.id).is_hidden)

        # JSON roundtrip preserves profile fields
        bak = Path(self._tmp.name) / "v007.json"
        self.db.export_to_json(bak)
        db2 = GameDatabase(Path(self._tmp.name) / "v007_copy.db")
        try:
            db2.import_from_json(bak)
            g_rest = next(g for g in db2.list_games(include_hidden=True) if g.title == "ĐTCL")
            self.assertEqual(g_rest.cpu_priority, "high")
            self.assertEqual(g_rest.companion_apps[0]["name"], "MetaTFT")
        finally:
            db2.close()

    def test_companion_apps_and_cpu_priority(self):
        comp_exe = Path(self._tmp.name) / "helper.exe"
        comp_exe.write_bytes(b"MZ-fake")

        fake_proc = MagicMock(pid=9999)
        with patch("nexus.launcher._is_exe_running", return_value=False), patch(
            "nexus.launcher.subprocess.Popen", return_value=fake_proc
        ) as mock_popen:
            spawned = _launch_companion_apps([{"name": "Helper", "path": str(comp_exe), "args": "--tray", "auto_close": True}])
        self.assertEqual(spawned, [(9999, True)])
        mock_popen.assert_called_once()

        fake_ps = MagicMock()
        applied = set()
        with patch("nexus.launcher.psutil.Process", return_value=fake_ps):
            _apply_cpu_priority({123}, "high", applied)
        self.assertIn(123, applied)
        fake_ps.nice.assert_called_once()

    def test_library_doctor_scan_and_clean(self):
        root = Path(self._tmp.name)
        covers = root / "covers"
        heroes = root / "heroes"
        icons = root / "icons"
        covers.mkdir()
        heroes.mkdir()
        icons.mkdir()

        used_cov = covers / "used.jpg"
        used_cov.write_bytes(b"USED" * 20)
        orphan_cov = covers / "orphan.jpg"
        orphan_cov.write_bytes(b"JUNK" * 30)
        valid_exe = root / "ok.exe"
        valid_exe.write_bytes(b"MZ")

        self.db.add_game(Game(title="Valid", executable_path=str(valid_exe), cover_path=str(used_cov)))
        self.db.add_game(Game(title="Gone", executable_path=str(root / "deleted.exe")))

        rep = scan_library_health(self.db, covers_dir=covers, heroes_dir=heroes, icons_dir=icons)
        self.assertEqual([g.title for g in rep["missing_games"]], ["Gone"])
        self.assertEqual(rep["orphan_files"], [orphan_cov])

        deleted, freed = clean_orphan_cache_files(rep["orphan_files"])
        self.assertEqual(deleted, 1)
        self.assertEqual(freed, 120)
        self.assertTrue(used_cov.is_file())
        self.assertFalse(orphan_cov.exists())

        dlg = LibraryDoctorDialog(self.db)
        dlg.close()

    def test_multiselect_grid_and_bulk_bar(self):
        g1 = self.db.add_game(Game(title="A", executable_path=r"C:\a.exe"))
        g2 = self.db.add_game(Game(title="B", executable_path=r"C:\b.exe"))
        grid = VirtualGameGridView()
        grid.set_games([g1, g2])

        emitted = []
        grid.multi_selection_changed.connect(emitted.append)
        grid.set_multi_select_mode(True)
        grid.toggle_multi_select(g1.id)
        self.assertEqual(grid.multi_selected_ids, {g1.id})
        grid.select_all_visible()
        self.assertEqual(grid.multi_selected_ids, {g1.id, g2.id})
        grid.clear_multi_selection()
        self.assertEqual(grid.multi_selected_ids, set())
        grid.close()

        win = MainWindow(self.db)
        try:
            win._btn_multi_select.setChecked(True)
            self.assertFalse(win._bulk_bar_widget.isHidden())
            win._exit_multi_select()
            self.assertTrue(win._bulk_bar_widget.isHidden())
        finally:
            win._force_quit = True
            win._cleanup_resources()

    def test_fetch_release_history_skips_draft_and_toggle(self):
        mock_resp = MagicMock(status_code=200)
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = [
            {"tag_name": "v0.0.8-draft", "draft": True, "body": "WIP"},
            {"tag_name": "v0.0.7", "draft": False, "published_at": "2026-12-30T08:00:00Z", "body": "Custom theme studio"},
            {"tag_name": "v0.0.6", "draft": False, "published_at": "2026-12-30T07:00:00Z", "body": "Version badge fix"},
        ]
        with patch("nexus.updater.requests.get", return_value=mock_resp):
            hist = fetch_release_history(limit=5)
        self.assertEqual([h.tag_name for h in hist], ["v0.0.7", "v0.0.6"])

        dlg = UpdateDialog(auto_check=False)
        dlg._showing_history = True
        dlg._on_history_done(hist, "")
        self.assertIn("v0.0.7", dlg._notes_edit.toPlainText())
        self.assertIn("Custom theme studio", dlg._notes_edit.toPlainText())
        dlg.close()


if __name__ == "__main__":
    unittest.main()
