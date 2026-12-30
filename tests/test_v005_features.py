import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")

from PyQt5.QtCore import QMimeData, QPointF, Qt
from PyQt5.QtGui import QDropEvent, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication

from nexus.database import GameDatabase
from nexus.models import Game, GameFolder, GameLauncherApp
from nexus.ui.dialogs.quick_palette import QuickLaunchPalette, filter_palette_items
from nexus.ui.main_window import MainWindow
from nexus.ui.widgets.game_card import GAME_DRAG_MIME, make_game_drag_pixmap, paint_game_card_to_painter
from nexus.ui.widgets.sidebar import Sidebar
from nexus.ui.widgets.stats_view import StatsView


class TestV005Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = GameDatabase(Path(self._tmp.name) / "v005.db")
        self.g1 = self.db.add_game(Game(title="GTA V", platform="steam", executable_path=r"C:\Games\gta5.exe"))
        self.g2 = self.db.add_game(Game(title="VALORANT", platform="riot", executable_path=r"C:\Games\val.exe"))
        self.g3 = self.db.add_game(Game(title="FiveM", platform="pc", executable_path=r"C:\Games\fivem.exe"))

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_folder_reorder_and_append_order(self):
        fa = self.db.add_folder(GameFolder(name="Alpha", color="#38BDF8"))
        fb = self.db.add_folder(GameFolder(name="Beta", color="#F59E0B"))
        fc = self.db.add_folder(GameFolder(name="Gamma", color="#10B981"))

        self.db.reorder_folders([fc.id, fa.id, fb.id])
        self.assertEqual([f.name for f in self.db.list_folders()], ["Gamma", "Alpha", "Beta"])

        fd = self.db.add_folder(GameFolder(name="Delta", color="#F43F5E"))
        self.assertIsNotNone(fd.id)
        self.assertEqual([f.name for f in self.db.list_folders()], ["Gamma", "Alpha", "Beta", "Delta"])

    def test_sidebar_accepts_game_drop_on_folder(self):
        f = self.db.add_folder(GameFolder(name="RP", color="#F59E0B"))
        sb = Sidebar()
        sb.update_counts(3, 0, 0, 0, 0, {"steam": 1}, [], 0, folders=[(f, 0)], stats_count=1)

        dropped = []
        sb.game_dropped_on_folder.connect(lambda gid, fid: dropped.append((gid, fid)))

        fbtn = next(b for b in sb._buttons if b.property("nav_kind") == "folder")
        mime = QMimeData()
        mime.setData(GAME_DRAG_MIME, str(self.g1.id).encode("utf-8"))
        ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        fbtn.dropEvent(ev)
        self.assertEqual(dropped, [(self.g1.id, f.id)])
        sb.close()

    def test_quick_palette_folder_search_and_signal(self):
        f = self.db.add_folder(GameFolder(name="Bắn Súng Hay", color="#F43F5E", description="FPS nhóm"))
        fg_map = {f.id: {self.g2.id}}
        games = self.db.list_games(include_hidden=True)
        launchers = [GameLauncherApp(id=1, name="Steam", executable_path="steam.exe")]

        # Searching folder name returns both matching game inside it and the folder itself
        res_all = filter_palette_items(games, launchers, "ban sung", scope="all", folders=[f], folder_games_map=fg_map)
        kinds = [k for k, _ in res_all]
        self.assertIn("game", kinds)
        self.assertIn("folder", kinds)

        # Scope "folders" returns only folders
        res_fld = filter_palette_items(games, launchers, "", scope="folders", folders=[f], folder_games_map=fg_map)
        self.assertEqual(len(res_fld), 1)
        self.assertEqual(res_fld[0][0], "folder")

        pal = QuickLaunchPalette()
        opened = []
        pal.open_folder_requested.connect(opened.append)
        pal.popup(games, launchers, folders=[f], folder_games_map=fg_map)
        pal._set_scope("folders")
        pal._activate_current()
        self.assertEqual(opened, [f.id])
        pal.close()

    def test_card_painting_with_folder_colors_and_drag_pixmap(self):
        pm = QPixmap(200, 290)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        from PyQt5.QtCore import QRectF
        for colors in ([], ["#38BDF8"], ["#38BDF8", "#F59E0B", "#10B981"], ["#38BDF8", "#F59E0B", "#10B981", "#F43F5E", "#A78BFA"]):
            paint_game_card_to_painter(p, QRectF(0, 0, 184, 276), self.g1, folder_colors=colors)
        p.end()

        drag_pm = make_game_drag_pixmap("Grand Theft Auto V Legacy")
        self.assertFalse(drag_pm.isNull())
        self.assertGreater(drag_pm.width(), 40)

    def test_playtime_analytics_and_delete_session(self):
        now = datetime.now()
        s1_start = (now - timedelta(days=1)).isoformat(timespec="seconds")
        s1_end = (now - timedelta(days=1) + timedelta(minutes=90)).isoformat(timespec="seconds")
        s2_start = now.isoformat(timespec="seconds")
        s2_end = (now + timedelta(minutes=45)).isoformat(timespec="seconds")

        self.db.record_play_session(self.g1.id, s1_start, s1_end, 5400)
        self.db.record_play_session(self.g2.id, s2_start, s2_end, 2700)

        summary = self.db.get_playtime_summary()
        self.assertEqual(summary["total_seconds"], 8100)
        self.assertEqual(summary["total_sessions"], 2)
        self.assertEqual(summary["played_games_count"], 2)
        self.assertEqual(summary["total_games_count"], 3)
        self.assertEqual(summary["longest_session_seconds"], 5400)

        daily_7 = self.db.get_daily_playtime(7)
        self.assertEqual(len(daily_7), 7)
        self.assertEqual(sum(sec for _, sec in daily_7), 8100)

        top = self.db.get_top_games_by_playtime(limit=5)
        self.assertEqual(top[0].id, self.g1.id)
        self.assertEqual(top[1].id, self.g2.id)

        plat = self.db.get_platform_playtime_breakdown()
        self.assertEqual(plat[0][0], "steam")
        self.assertEqual(plat[0][1], 5400)

        hist = self.db.get_recent_play_history(limit=10)
        self.assertEqual(len(hist), 2)
        self.assertEqual(hist[0]["game_id"], self.g2.id)

        # Delete session decrements game totals safely (never negative)
        ok = self.db.delete_play_session(hist[0]["session_id"])
        self.assertTrue(ok)
        self.assertEqual(self.db.get_game(self.g2.id).total_playtime_seconds, 0)
        self.assertEqual(self.db.get_game(self.g2.id).play_count, 0)
        self.assertFalse(self.db.delete_play_session(999999))

    def test_stats_view_and_mainwindow_search_by_folder(self):
        f = self.db.add_folder(GameFolder(name="Roleplay VIP", color="#F59E0B"))
        self.db.set_folder_games(f.id, [self.g1.id, self.g3.id])
        now_s = datetime.now().isoformat(timespec="seconds")
        self.db.record_play_session(self.g1.id, now_s, now_s, 3600)

        sv = StatsView()
        sv.set_data(
            self.db.get_playtime_summary(),
            self.db.get_daily_playtime(14),
            self.db.get_top_games_by_playtime(6),
            self.db.get_platform_playtime_breakdown(),
            self.db.get_recent_play_history(10),
            days=14,
        )
        sv.refresh_theme()
        self.assertEqual(sv._kpi_sessions[1].text(), "1")
        sv.close()

        win = MainWindow(self.db)
        try:
            # Searching by folder name on topbar finds member games
            win._pending_query = "roleplay vip"
            win._flush_search_filter()
            self.assertEqual({g.id for g in win._filtered_games}, {self.g1.id, self.g3.id})

            # Switching to Stats view
            win._reset_filters()
            win._on_sidebar_filter("collection", "stats")
            self.assertEqual(win._stack.currentIndex(), 4)
        finally:
            win._force_quit = True
            win._cleanup_resources()


if __name__ == "__main__":
    unittest.main()
