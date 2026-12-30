import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from nexus.cloud_sync import CloudSyncManager
from nexus.database import GameDatabase
from nexus.models import Game, GameFolder
from nexus.ui.dialogs.folder_dialog import FolderEditorDialog, FolderManagerDialog
from nexus.ui.dialogs.game_editor import GameEditorDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.widgets.detail_panel import DetailPanel
from nexus.ui.widgets.sidebar import Sidebar


class TestFolders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = GameDatabase(Path(self._tmp.name) / "test.db")
        self.g1 = self.db.add_game(Game(title="Grand Theft Auto V", platform="steam", executable_path=r"C:\Games\gta5.exe"))
        self.g2 = self.db.add_game(Game(title="FiveM", platform="pc", executable_path=r"C:\Games\fivem.exe"))
        self.g3 = self.db.add_game(Game(title="VALORANT", platform="riot", executable_path=r"C:\Games\val.exe"))
        self.g_hidden = self.db.add_game(
            Game(title="Hidden Game", platform="pc", executable_path=r"C:\Games\hid.exe", is_hidden=True)
        )

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_folder_crud_and_duplicate_validation(self):
        f1 = self.db.add_folder(GameFolder(name="GTA & Roleplay", color="#F59E0B", description="Chơi RP"))
        self.assertIsNotNone(f1.id)
        self.assertEqual(len(self.db.list_folders()), 1)

        with self.assertRaises(ValueError):
            self.db.add_folder(GameFolder(name="   "))
        with self.assertRaises(ValueError):
            self.db.add_folder(GameFolder(name="gta & roleplay"))

        f2 = self.db.add_folder(GameFolder(name="Riot & TFT", color="#F43F5E"))
        f1.name = "GTA Series"
        f1.color = "#10B981"
        self.db.update_folder(f1)
        loaded = self.db.get_folder(f1.id)
        self.assertEqual(loaded.name, "GTA Series")
        self.assertEqual(loaded.color, "#10B981")

        with self.assertRaises(ValueError):
            f2.name = "gta series"
            self.db.update_folder(f2)

        # Delete folder keeps games intact
        self.db.add_game_to_folder(self.g1.id, f1.id)
        self.db.delete_folder(f1.id)
        self.assertIsNone(self.db.get_folder(f1.id))
        self.assertIsNotNone(self.db.get_game(self.g1.id))

    def test_game_folder_assignments_counts_and_cascade(self):
        f1 = self.db.add_folder(GameFolder(name="Folder A", color="#38BDF8"))
        f2 = self.db.add_folder(GameFolder(name="Folder B", color="#A78BFA"))

        self.db.add_game_to_folder(self.g1.id, f1.id)
        self.db.add_game_to_folder(self.g1.id, f1.id)  # idempotent
        self.db.add_game_to_folder(self.g_hidden.id, f1.id)
        self.assertEqual(self.db.get_folder_counts(include_hidden=False)[f1.id], 1)
        self.assertEqual(self.db.get_folder_counts(include_hidden=True)[f1.id], 2)
        self.assertEqual(self.db.get_folder_counts(include_hidden=False)[f2.id], 0)

        self.db.set_folder_games(f1.id, [self.g1.id, self.g2.id])
        self.assertEqual(self.db.get_folder_game_ids(f1.id), {self.g1.id, self.g2.id})

        self.db.set_game_folders(self.g1.id, [f1.id, f2.id])
        self.assertEqual(set(self.db.get_game_folder_ids(self.g1.id)), {f1.id, f2.id})

        fmap = self.db.get_all_game_folder_map()
        self.assertIn(self.g1.id, fmap[f2.id])

        self.db.remove_game_from_folder(self.g1.id, f1.id)
        self.assertNotIn(self.g1.id, self.db.get_folder_game_ids(f1.id))

        # Deleting a game cascades out of game_folders
        self.db.delete_game(self.g1.id)
        self.assertNotIn(self.g1.id, self.db.get_folder_game_ids(f2.id))

    def test_json_v3_and_cloud_sync_roundtrip_plus_v2_compat(self):
        f1 = self.db.add_folder(GameFolder(name="Bắn súng", color="#F43F5E", description="FPS"))
        self.db.set_folder_games(f1.id, [self.g3.id])

        backup_path = Path(self._tmp.name) / "backup_v3.json"
        self.db.export_to_json(backup_path)
        raw = json.loads(backup_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 3)
        self.assertEqual(len(raw["folders"]), 1)

        db2 = GameDatabase(Path(self._tmp.name) / "restored.db")
        try:
            imported, _ = db2.import_from_json(backup_path)
            self.assertEqual(imported, 4)
            rf = db2.get_folder_by_name("Bắn súng")
            self.assertIsNotNone(rf)
            self.assertEqual(rf.color, "#F43F5E")
            self.assertEqual(len(db2.get_folder_game_ids(rf.id)), 1)

            # Importing again should keep links and handle dup games smoothly
            sync_dir = Path(self._tmp.name) / "cloud"
            mgr = CloudSyncManager()
            ok, _ = mgr.push_sync(self.db, sync_dir)
            self.assertTrue(ok)
            db3 = GameDatabase(Path(self._tmp.name) / "cloud_restored.db")
            try:
                ok_pull, _ = mgr.pull_restore(db3, sync_dir)
                self.assertTrue(ok_pull)
                self.assertIsNotNone(db3.get_folder_by_name("Bắn súng"))
            finally:
                db3.close()

            # Backward-compatible import of v2 JSON without "folders"
            v2_path = Path(self._tmp.name) / "legacy_v2.json"
            v2_path.write_text(
                json.dumps(
                    {
                        "version": 2,
                        "games": [
                            {"title": "Old Game", "platform": "pc", "executable_path": r"C:\old.exe"}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            imp2, _ = db2.import_from_json(v2_path)
            self.assertEqual(imp2, 1)
        finally:
            db2.close()

    def test_folder_dialogs_and_widgets_offline(self):
        f1 = self.db.add_folder(GameFolder(name="GTA & Roleplay", color="#F59E0B"))
        self.db.set_folder_games(f1.id, [self.g1.id, self.g2.id])
        all_games = self.db.list_games(include_hidden=True)

        # FolderEditorDialog search + save
        ed = FolderEditorDialog(all_games=all_games, folder=f1, selected_game_ids={self.g1.id})
        ed._checklist.set_filter_text("fivem")
        self.assertEqual(ed._checklist._list.count(), 1)
        ed._checklist._list.item(0).setCheckState(Qt.Checked)
        ed._on_save()
        self.assertEqual(ed.result_folder.name, "GTA & Roleplay")
        self.assertEqual(set(ed.result_game_ids), {self.g1.id, self.g2.id})
        ed.close()

        # FolderManagerDialog edit + save + signal
        mgr = FolderManagerDialog(self.db, initial_folder_id=f1.id)
        changed = []
        mgr.folders_changed.connect(lambda: changed.append(True))
        mgr._name_edit.setText("GTA RP Pro")
        mgr._save_current_folder()
        self.assertEqual(len(changed), 1)
        self.assertEqual(self.db.get_folder(f1.id).name, "GTA RP Pro")
        mgr.close()

        # Sidebar folder section
        sb = Sidebar()
        sb.update_counts(3, 0, 0, 0, 1, {"steam": 1}, [], 0, folders=[(self.db.get_folder(f1.id), 2)])
        self.assertTrue(any(b.property("nav_kind") == "folder" for b in sb._buttons))
        sb.select_folder(f1.id)
        sb.close()

        # DetailPanel folder chips + signal
        dp = DetailPanel()
        removed = []
        dp.folder_removed.connect(lambda gid, fid: removed.append((gid, fid)))
        dp.set_game(self.g1, folders=[self.db.get_folder(f1.id)])
        dp.folder_removed.emit(self.g1.id, f1.id)
        self.assertEqual(removed, [(self.g1.id, f1.id)])
        dp.close()

        # GameEditorDialog folder chips
        ged = GameEditorDialog(self.g1, all_folders=[self.db.get_folder(f1.id)], selected_folder_ids=[f1.id])
        self.assertEqual(ged.selected_folder_ids, [f1.id])
        ged._toggle_folder_chip(f1.id, False)
        self.assertEqual(ged.selected_folder_ids, [])
        ged.close()

    def test_mainwindow_folder_filtering_and_empty_folder_state(self):
        f_full = self.db.add_folder(GameFolder(name="GTA Group", color="#F59E0B"))
        f_empty = self.db.add_folder(GameFolder(name="Thư mục rỗng", color="#10B981"))
        self.db.set_folder_games(f_full.id, [self.g1.id, self.g2.id])

        win = MainWindow(self.db)
        try:
            win._on_sidebar_filter("folder", f_full.id)
            self.assertEqual(len(win._filtered_games), 2)
            self.assertEqual(win._heading_lbl.text(), "GTA Group")
            self.assertFalse(win._btn_folder_games.isHidden())

            win._on_sidebar_filter("folder", f_empty.id)
            self.assertEqual(len(win._filtered_games), 0)
            self.assertEqual(win._stack.currentIndex(), 2)
            self.assertIn("Thư mục rỗng", win._empty_state._title.text())

            win._reset_filters()
            self.assertIsNone(win._filter.folder_id)
            self.assertTrue(win._btn_folder_games.isHidden())
            self.assertEqual(len(win._filtered_games), 3)
        finally:
            win._force_quit = True
            win._cleanup_resources()


if __name__ == "__main__":
    unittest.main()
