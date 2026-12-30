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
from nexus.gamepad import XInputGamepadController
from nexus.icon_extractor import has_image_file, is_valid_image_file
from nexus.models import Game, GameLauncherApp
from nexus.monitor import SystemMonitor
from nexus.pixmap_cache import PixmapCache, get_pixmap_cache
from nexus.ui.main_window import MainWindow
from nexus.ui.widgets.virtual_game_list import VirtualGameListView


class TestV009Lightweight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tdp = Path(self._tmp.name)
        self.db = GameDatabase(self.tdp / "test_v009.db")

    def tearDown(self):
        get_pixmap_cache()._pool.waitForDone(2000)
        get_pixmap_cache().clear()
        self.db.close()
        self._tmp.cleanup()

    def _make_jpg(self, name: str, size=(900, 1350), color=(40, 100, 180)) -> str:
        p = self.tdp / name
        Image.new("RGB", size, color).save(p, "JPEG", quality=85)
        return str(p)

    def test_pixmap_cache_low_ram_and_rgb888_and_generation_guard(self):
        cache = PixmapCache()
        cov = self._make_jpg("opaque_cover.jpg")

        # Default normal config
        st = cache.stats()
        self.assertFalse(st["low_ram"])
        self.assertEqual(st["max_mb"], 24.0)
        self.assertEqual(st["max_items"], 140)
        self.assertEqual(cache._pool.maxThreadCount(), 2)

        # Decode opaque JPEG -> stored as RGB (3 bytes/px, not 4!)
        pm = cache.get_sync(cov, 184, 276)
        self.assertIsNotNone(pm)
        expected_bytes = pm.width() * pm.height() * 3
        self.assertEqual(cache.stats()["bytes"], expected_bytes)

        # Switch to low-RAM mode clears old scale cache & lowers limits
        cache.configure(low_ram=True)
        st2 = cache.stats()
        self.assertTrue(st2["low_ram"])
        self.assertEqual(st2["max_mb"], 10.0)
        self.assertEqual(st2["max_items"], 64)
        self.assertEqual(cache._pool.maxThreadCount(), 1)
        self.assertEqual(st2["count"], 0)

        # Generation guard drops stale decoded callbacks after clear()
        stale_gen = cache._generation
        cache.clear()
        fake_key = ("fake", 1, 10, 10)
        cache._inflight.add(fake_key)
        cache.clear()
        cache._on_decoded(stale_gen, fake_key, cov, pm.toImage())
        self.assertEqual(cache.stats()["count"], 0)

    def test_has_image_file_fast_stat(self):
        cov = self._make_jpg("small.jpg", size=(100, 100))
        self.assertTrue(has_image_file(cov))
        self.assertTrue(is_valid_image_file(cov))
        self.assertFalse(has_image_file(""))
        self.assertFalse(has_image_file(str(self.tdp / "missing.jpg")))

        tiny = self.tdp / "tiny.jpg"
        tiny.write_bytes(b"123")
        self.assertFalse(has_image_file(str(tiny)))

    def test_database_low_memory_pragmas(self):
        cs = self.db._conn.execute("PRAGMA cache_size;").fetchone()[0]
        mm = self.db._conn.execute("PRAGMA mmap_size;").fetchone()[0]
        self.assertEqual(cs, -2000)
        self.assertEqual(mm, 0)
        self.db.optimize_memory()

    def test_monitor_and_gamepad_idle_controls(self):
        mon = SystemMonitor(interval_ms=3000)
        stats = mon.sample()
        self.assertGreaterEqual(stats.app_ram_mb, 0.0)
        mon.set_interval(6000)
        self.assertEqual(mon._timer.interval(), 6000)
        mon.set_enabled(False)
        mon.start()
        self.assertFalse(mon._timer.isActive())
        mon.set_enabled(True)
        self.assertTrue(mon._timer.isActive())
        mon.stop()

        gp = XInputGamepadController()
        self.assertEqual(gp._timer.interval(), 2000)
        gp.set_low_power(True)
        self.assertEqual(gp._timer.interval(), 4000)
        gp.set_window_visible(False)
        self.assertFalse(gp._timer.isActive())

    def test_virtual_game_list_view_operations(self):
        cov = self._make_jpg("list_cov.jpg", size=(600, 900))
        games = [
            Game(id=i + 1, title=f"List Game {i + 1}", platform="steam", executable_path=f"C:/g{i}.exe", cover_path=cov)
            for i in range(60)
        ]
        lv = VirtualGameListView()
        lv.resize(900, 500)
        lv.set_games(games, running_map={1: 42})
        self.assertEqual(lv.row_count(), 60)
        lv.set_selected_id(2)
        self.assertEqual(lv.selected_game_id, 2)
        lv.set_running_state(2, True, 99)
        self.assertEqual(lv.running_info(2), (True, 99))
        lv.set_fast_render(True)
        self.assertTrue(lv.fast_render)
        lv.set_folder_colors_map({1: ["#38BDF8", "#F59E0B"]})
        self.assertEqual(lv.folder_colors_for(1), ["#38BDF8", "#F59E0B"])
        lv.grab()
        lv.close()

    def test_mainwindow_lazy_views_ultralite_and_tray_hibernation(self):
        cov = self._make_jpg("mw_cov.jpg", size=(900, 1350))
        wp = self._make_jpg("mw_wp.jpg", size=(1280, 720), color=(20, 40, 90))
        self.db.set_setting("wallpaper_path", wp)
        g1 = self.db.add_game(Game(title="Alpha Game", platform="steam", executable_path="C:/a.exe", cover_path=cov))
        self.db.add_launcher(GameLauncherApp(name="Steam", executable_path="C:/s.exe", is_pinned=True))

        win = MainWindow(self.db)
        try:
            # Heavy secondary views & quick palette must NOT be built eagerly at startup
            self.assertIsNone(win._quick_palette)
            self.assertIsNone(win._launchers_view)
            self.assertIsNone(win._stats_view)

            # Wallpaper loaded in normal mode
            self.assertIsNotNone(win._center_host._wp_pm)

            # Open detail panel and decode image into cache
            win.show()
            win._select_game(g1.id)
            get_pixmap_cache().get_sync(cov, 184, 276)
            self.assertGreater(get_pixmap_cache().stats()["count"], 0)
            self.assertIsNotNone(win.detail_panel._hero._cover_pm)

            # Hibernate on hide() clears cache, wallpaper, detail pixmaps & stops monitor
            win.hibernate_memory()
            self.assertTrue(win._memory_hibernated)
            self.assertEqual(get_pixmap_cache().stats()["count"], 0)
            self.assertIsNone(win._center_host._wp_pm)
            self.assertIsNone(win.detail_panel._hero._cover_pm)
            self.assertFalse(win.monitor._timer.isActive())

            # Wake restores wallpaper & detail panel cleanly
            win.wake_memory()
            self.assertFalse(win._memory_hibernated)
            self.assertIsNotNone(win._center_host._wp_pm)
            self.assertIsNotNone(win.detail_panel._hero._cover_pm)

            # Toggle Ultra-Lite mode via handler
            win._on_low_ram_toggled(True)
            self.assertTrue(bool(self.db.get_setting("low_ram_mode", False)))
            self.assertTrue(get_pixmap_cache().stats()["low_ram"])
            self.assertTrue(win.grid_view.fast_render)
            self.assertTrue(win.list_view.fast_render)
            self.assertIsNone(win._center_host._wp_pm)
            self.assertFalse(win._banner_wrap.isVisible())

            # Lazy creation triggered only on first access
            _ = win.launchers_view
            self.assertIsNotNone(win._launchers_view)
            _ = win.stats_view
            self.assertIsNotNone(win._stats_view)
            _ = win.quick_palette
            self.assertIsNotNone(win._quick_palette)

            # Restore normal cache mode cleanly for other tests
            win._on_low_ram_toggled(False)
            self.assertFalse(get_pixmap_cache().stats()["low_ram"])
        finally:
            win._force_quit = True
            win._cleanup_resources()
            win.close()


if __name__ == "__main__":
    unittest.main()
