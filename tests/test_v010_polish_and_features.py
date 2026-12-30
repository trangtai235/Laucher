import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")
os.environ.setdefault("NEXUS_NO_GAMEPAD", "1")

from PIL import Image
from PyQt5.QtWidgets import QApplication

from nexus.database import GameDatabase
from nexus.models import Game, GameFolder
from nexus.ui.dialogs.library_doctor_dialog import LibraryDoctorDialog
from nexus.ui.dialogs.shortcuts_dialog import ShortcutsDialog
from nexus.ui.dialogs.update_dialog import UpdateDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.theme import THEMES, get_stylesheet, get_ui_glyph_url
from nexus.updater import ReleaseInfo, UpdateCheckResult
from nexus.utils import compute_dir_size_bytes, format_disk_size, get_fixed_drives_usage


class TestV010PolishAndFeatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tdp = Path(self._tmp.name)
        self.db = GameDatabase(self.tdp / "v010.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_theme_glyphs_sliders_and_five_themes_invariant(self):
        self.assertEqual(len(THEMES), 5)
        for gname in ("check_dark", "check_light", "chevron_dark", "chevron_light"):
            p = Path(get_ui_glyph_url(gname))
            self.assertTrue(p.is_file())
            self.assertGreater(p.stat().st_size, 50)
        qss = get_stylesheet("cyber_nebula")
        self.assertIn("QSlider::groove:horizontal", qss)
        self.assertIn("QCheckBox::indicator:checked", qss)
        self.assertIn("image: url(", qss)
        self.assertIn("min-height: 22px", qss)

    def test_disk_size_helpers_and_safety_guard(self):
        self.assertEqual(format_disk_size(0), "")
        self.assertEqual(format_disk_size(512 * 1024), "512.0 KB")
        self.assertEqual(format_disk_size(250 * 1024 * 1024), "250 MB")
        self.assertEqual(format_disk_size(int(42.5 * 1024 ** 3)), "42.5 GB")

        game_dir = self.tdp / "MyTestGame"
        sub_dir = game_dir / "bin"
        sub_dir.mkdir(parents=True)
        (game_dir / "data.pak").write_bytes(b"a" * 4096)
        (sub_dir / "game.exe").write_bytes(b"b" * 2048)
        self.assertEqual(compute_dir_size_bytes(str(game_dir)), 6144)

        # Reject drive root safely
        self.assertEqual(compute_dir_size_bytes(str(Path(self.tdp.anchor))), 0)

        drives = get_fixed_drives_usage()
        self.assertIsInstance(drives, list)
        if drives:
            self.assertIn("free_gb", drives[0])
            self.assertGreater(drives[0]["total_gb"], 0)

    def test_db_pin_and_size_fields_and_json_roundtrip(self):
        g = self.db.add_game(
            Game(
                title="Pinned Heavy Game",
                platform="steam",
                executable_path="C:/heavy/game.exe",
                is_pinned=True,
                install_size_bytes=50 * 1024 ** 3,
            )
        )
        got = self.db.get_game(g.id)
        self.assertTrue(got.is_pinned)
        self.assertEqual(got.install_size_bytes, 50 * 1024 ** 3)

        self.db.update_game_install_size(g.id, 62 * 1024 ** 3)
        self.assertEqual(self.db.get_game(g.id).install_size_bytes, 62 * 1024 ** 3)

        export_p = self.tdp / "backup.json"
        self.db.export_to_json(export_p)

        db2 = GameDatabase(self.tdp / "v010_copy.db")
        try:
            imp, _ = db2.import_from_json(export_p)
            self.assertEqual(imp, 1)
            loaded = db2.list_games()[0]
            self.assertTrue(loaded.is_pinned)
            self.assertEqual(loaded.install_size_bytes, 62 * 1024 ** 3)
        finally:
            db2.close()

    def test_mainwindow_pin_sort_sidebar_filter_dnd_reminder_and_session(self):
        g_small = self.db.add_game(
            Game(title="Alpha Small", platform="steam", executable_path="C:/a.exe", install_size_bytes=2 * 1024 ** 3)
        )
        g_big = self.db.add_game(
            Game(title="Zulu Big", platform="epic", executable_path="C:/z.exe", install_size_bytes=80 * 1024 ** 3)
        )
        g_pin = self.db.add_game(
            Game(title="Middle Pin", platform="pc", executable_path="C:/m.exe", is_pinned=True, install_size_bytes=5 * 1024 ** 3)
        )
        fld = self.db.add_folder(GameFolder(name="Favorites Pack", color="#F59E0B"))
        self.db.set_folder_games(fld.id, [g_small.id, g_big.id])
        self.db.set_setting("play_reminder_minutes", 60)

        # Save a valid last folder before creating window
        self.db.set_setting("last_section_kind", "folder")
        self.db.set_setting("last_section_value", fld.id)

        win = MainWindow(self.db)
        try:
            # Restored last active folder
            self.assertEqual(win._filter.folder_id, fld.id)

            # Reset to all games & test pinned-first + size_desc sorting
            win._reset_filters()
            win._on_sort_changed("size_desc")
            ordered_ids = [g.id for g in win._filtered_games]
            self.assertEqual(ordered_ids, [g_pin.id, g_big.id, g_small.id])

            # Toggle pin off on g_pin -> g_big moves first
            win._toggle_pin_game(g_pin.id)
            self.assertEqual([g.id for g in win._filtered_games], [g_big.id, g_pin.id, g_small.id])

            # Smart filter counter badge + clear
            win._on_smart_filter_clicked("unassigned")
            self.assertEqual(win._btn_smart_filter.text(), "Lọc (1)")
            self.assertFalse(win._btn_clear_smart_filter.isHidden())
            win._clear_smart_filters()
            self.assertEqual(win._btn_smart_filter.text(), "Lọc")
            self.assertTrue(win._btn_clear_smart_filter.isHidden())

            # Sidebar collapse & persistence
            win._toggle_sidebar()
            self.assertTrue(bool(self.db.get_setting("sidebar_collapsed", False)))
            self.assertTrue(win.sidebar.isHidden())
            win._toggle_sidebar()
            self.assertFalse(bool(self.db.get_setting("sidebar_collapsed", False)))

            # Play break reminder fires once per milestone
            self.assertIsNone(win._check_play_reminder(g_big.id, 300))
            msg1 = win._check_play_reminder(g_big.id, 3605)
            self.assertIsNotNone(msg1)
            self.assertIn("60 phút", msg1)
            self.assertIsNone(win._check_play_reminder(g_big.id, 3700))
            msg2 = win._check_play_reminder(g_big.id, 7205)
            self.assertIsNotNone(msg2)
            self.assertIn("120 phút", msg2)

            # Drag-and-drop cover artwork onto DetailPanel handler
            src_img = self.tdp / "dropped_cover.png"
            Image.new("RGB", (300, 450), (200, 80, 120)).save(src_img, "PNG")
            win._on_detail_artwork_dropped(g_small.id, str(src_img))
            self.assertTrue(bool(self.db.get_game(g_small.id).cover_path))
        finally:
            win._force_quit = True
            win._cleanup_resources()
            win.close()

        # Deleting the remembered folder must safely fall back to All Games
        self.db = GameDatabase(self.tdp / "v010.db")
        self.db.delete_folder(fld.id)
        win2 = MainWindow(self.db)
        try:
            self.assertIsNone(win2._filter.folder_id)
            self.assertEqual(win2._filter.collection, "all")
        finally:
            win2._force_quit = True
            win2._cleanup_resources()
            win2.close()

    def test_dialogs_smoke_shortcuts_doctor_storage_and_update(self):
        sd = ShortcutsDialog()
        sd.show()
        sd.grab()
        sd.close()

        self.db.add_game(
            Game(title="Big RPG", platform="steam", executable_path="C:/rpg.exe", install_size_bytes=45 * 1024 ** 3)
        )
        doc = LibraryDoctorDialog(self.db, initial_tab=1)
        self.assertEqual(doc.tabs.count(), 2)
        self.assertEqual(doc._size_list.count(), 1)
        self.assertIn("45.0 GB", doc._size_list.item(0).text())
        doc.close()

        res = UpdateCheckResult(
            current_version="0.1.0",
            release=ReleaseInfo(
                version="0.2.0",
                tag_name="v0.2.0",
                name="v0.2.0",
                body="Update notes",
                html_url="https://example.com",
                published_at="2026-12-30T00:00:00Z",
                installer_url="https://example.com/setup.exe",
                installer_name="setup.exe",
                installer_size=40 * 1024 * 1024,
            ),
            has_release_update=True,
        )
        ud = UpdateDialog(check_result=res, auto_check=False)
        ud.show()
        self._app.processEvents()
        self.assertGreaterEqual(ud._btn_install.width(), ud._btn_install.sizeHint().width() - 2)
        ud.close()


if __name__ == "__main__":
    unittest.main()
