import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")

from PIL import Image
from PyQt5.QtWidgets import QApplication

from nexus.cloud_sync import CloudSyncManager
from nexus.database import GameDatabase
from nexus.game_mode import (
    HIGH_PERF_GUID,
    ULTIMATE_PERF_GUID,
    parse_power_schemes,
    should_apply_power_boost,
    trim_process_memory,
)
from nexus.hotkey import HOTKEY_PRESETS, parse_hotkey_preset
from nexus.models import Game, GameLauncherApp
from nexus.pixmap_cache import PixmapCache
from nexus.ui.dialogs.quick_palette import filter_palette_items
from nexus.ui.widgets.virtual_game_grid import VirtualGameGridView


class TestV002Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def test_pixmap_cache_lru_and_trim(self):
        cache = PixmapCache(max_bytes=10 * 1024 * 1024, max_items=3)
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for i in range(4):
                p = Path(td) / f"img_{i}.png"
                Image.new("RGB", (180, 260), (40 * i, 80, 200)).save(p, "PNG")
                paths.append(str(p))

            self.assertIsNotNone(cache.get_sync(paths[0], 180, 260))
            self.assertIsNotNone(cache.get_sync(paths[1], 180, 260))
            self.assertIsNotNone(cache.get_sync(paths[2], 180, 260))
            self.assertEqual(cache.stats()["count"], 3)

            # Adding 4th must evict oldest (LRU)
            self.assertIsNotNone(cache.get_sync(paths[3], 180, 260))
            self.assertEqual(cache.stats()["count"], 3)

            # Corrupt file returns None cleanly
            bad = Path(td) / "bad.jpg"
            bad.write_bytes(b"corrupted" * 20)
            self.assertIsNone(cache.get_sync(str(bad), 180, 260))

            cache.trim_to(0.34)
            self.assertLessEqual(cache.stats()["count"], 1)

            cache.invalidate(paths[3])
            cache.clear()
            self.assertEqual(cache.stats()["count"], 0)

    def test_game_mode_power_parsing_and_battery_guard(self):
        sample = f"""
Existing Power Schemes (* Active)
-----------------------------------
Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced) *
Power Scheme GUID: {HIGH_PERF_GUID}  (High performance)
Power Scheme GUID: {ULTIMATE_PERF_GUID}  (Ultimate Performance)
"""
        active, schemes = parse_power_schemes(sample)
        self.assertEqual(active, "381b4222-f694-41f0-9685-ff5bb260df2e")
        self.assertIn(HIGH_PERF_GUID, schemes)
        self.assertIn(ULTIMATE_PERF_GUID, schemes)

        self.assertFalse(should_apply_power_boost(False, True, True))
        self.assertFalse(should_apply_power_boost(True, False, False))  # On battery without opt-in
        self.assertTrue(should_apply_power_boost(True, True, False))    # On battery with opt-in
        self.assertTrue(should_apply_power_boost(True, False, True))    # Plugged in
        self.assertIsInstance(trim_process_memory(), bool)

    def test_hotkey_presets(self):
        for key in ("alt+space", "ctrl+shift+g", "alt+g", "none"):
            self.assertIn(key, HOTKEY_PRESETS)
            mods, vk = parse_hotkey_preset(key)
            if key == "none":
                self.assertEqual((mods, vk), (0, 0))
            else:
                self.assertGreater(mods, 0)
                self.assertGreater(vk, 0)

    def test_cloud_sync_push_rotate_and_restore(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            sync_dir = td_path / "OneDrive"
            sync_dir.mkdir()
            db1 = GameDatabase(td_path / "db1.db")
            db1.add_game(
                Game(
                    title="Liên Minh Huyền Thoại",
                    platform="riot",
                    external_id="league_of_legends.live",
                    executable_path=r"C:\Riot\RiotClientServices.exe",
                    tags=["MOBA"],
                )
            )
            db1.add_launcher(
                GameLauncherApp(name="Steam", category="store", executable_path=r"C:\Steam\steam.exe")
            )

            mgr = CloudSyncManager()
            for _ in range(5):
                ok, _ = mgr.push_sync(db1, sync_dir)
                self.assertTrue(ok)

            backups = list((sync_dir / "NexusGameLauncher" / "backups").glob("nexus_backup_*.json"))
            self.assertLessEqual(len(backups), mgr.MAX_BACKUPS)
            self.assertIn("Lần cuối:", mgr.get_sync_status(str(sync_dir)))

            db2 = GameDatabase(td_path / "db2.db")
            ok_r, msg_r = mgr.pull_restore(db2, sync_dir)
            self.assertTrue(ok_r)
            self.assertIn("1 game", msg_r)
            self.assertEqual(len(db2.list_games()), 1)
            self.assertEqual(len(db2.list_launchers()), 1)

            db1.close()
            db2.close()

    def test_virtual_grid_handles_200_games(self):
        games = [
            Game(id=i, title=f"Game Title {i}", platform="steam" if i % 2 == 0 else "riot", total_playtime_seconds=i * 600)
            for i in range(1, 201)
        ]
        view = VirtualGameGridView(card_size="medium")
        view.resize(1000, 700)
        view.set_games(games, running_map={3: 45})
        self.assertEqual(view.row_count(), 200)
        view.set_selected_id(5)
        self.assertEqual(view.selected_game_id, 5)
        view.set_card_size("small")
        self.assertEqual(view.card_size, "small")
        view.set_running_state(7, True, 120)
        self.assertEqual(view.running_info(7), (True, 120))
        view.set_running_state(7, False)
        self.assertEqual(view.running_info(7), (False, 0))
        view.close()

    def test_quick_palette_vietnamese_filtering(self):
        games = [
            Game(id=1, title="Liên Minh Huyền Thoại", platform="riot", tags=["MOBA"]),
            Game(id=2, title="Grand Theft Auto V Legacy", platform="steam", tags=["Hành động"]),
        ]
        launchers = [
            GameLauncherApp(id=1, name="Steam", category="store"),
            GameLauncherApp(id=2, name="BlueStacks", category="emulator"),
        ]
        r1 = filter_palette_items(games, launchers, "lien minh", scope="all")
        self.assertEqual(len(r1), 1)
        self.assertEqual(r1[0][0], "game")

        r2 = filter_palette_items(games, launchers, "steam", scope="launchers")
        self.assertEqual(len(r2), 1)
        self.assertEqual(r2[0][0], "launcher")


if __name__ == "__main__":
    unittest.main()
