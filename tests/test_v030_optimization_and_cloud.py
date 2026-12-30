import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")
os.environ.setdefault("NEXUS_NO_GAMEPAD", "1")

from PIL import Image
from PyQt5.QtWidgets import QApplication

from nexus.database import GameDatabase
from nexus.models import Game, GameFolder, GameLauncherApp
from nexus.monitor import SystemMonitor
from nexus.pixmap_cache import PixmapCache, get_pixmap_cache
from nexus.supabase_sync import (
    AVATAR_BUCKET,
    MAX_CLOUD_SAVE_BYTES,
    SAVES_BUCKET,
    SupabaseSession,
    SupabaseSyncClient,
    compute_gamer_level,
    compute_launcher_key,
    compute_library_fingerprint,
    prepare_avatar_jpeg_bytes,
    save_session_to_db,
)
from nexus.ui.dialogs.account_dialog import AccountDialog
from nexus.ui.dialogs.media_saves_dialog import GameExtrasDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.widgets.game_card import deterministic_palette, match_brand_style
from nexus.ui.widgets.virtual_game_grid import VirtualGameGridView
from nexus.ui.widgets.virtual_game_list import VirtualGameListView


def _fake_resp(status: int, json_data=None, content: bytes = b"", text: str = ""):
    r = MagicMock()
    r.status_code = status
    r.content = content
    r.text = text or ("" if json_data is None else str(json_data))
    r.json.return_value = json_data if json_data is not None else {}
    return r


class TestV030OptimizationAndCloud(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tdp = Path(self._tmp.name)
        self.db = GameDatabase(self.tdp / "v030.db")

    def tearDown(self):
        get_pixmap_cache()._pool.waitForDone(2000)
        get_pixmap_cache().clear()
        self.db.close()
        self._tmp.cleanup()

    def _seed_session(self, uid: str = "uid-300", email: str = "pro@nexus.vn") -> None:
        save_session_to_db(
            self.db,
            SupabaseSession(
                access_token="tok_300",
                refresh_token="ref_300",
                expires_at=int(time.time()) + 3600,
                user_id=uid,
                email=email,
            ),
        )

    def test_database_sync_pragma_and_started_index(self):
        mode = self.db._conn.execute("PRAGMA synchronous;").fetchone()[0]
        self.assertEqual(int(mode), 1)  # NORMAL
        idxs = {r["name"] for r in self.db._conn.execute("PRAGMA index_list(play_sessions);").fetchall()}
        self.assertIn("idx_sessions_started", idxs)

        self.db.set_setting("device_id", "dev-secret-1")
        self.db.set_setting("supabase_sync_hash", "abc123")
        exported = self.db.export_payload_dict()["settings"]
        self.assertNotIn("device_id", exported)
        self.assertNotIn("supabase_sync_hash", exported)

    def test_pixmap_cache_eliminates_repeat_os_stat(self):
        img_p = self.tdp / "cover.jpg"
        Image.new("RGB", (200, 300), (40, 120, 220)).save(img_p, "JPEG", quality=85)
        cache = PixmapCache(max_bytes=4 * 1024 * 1024, max_items=16)
        real_stat = os.stat
        calls = {"n": 0}

        def counting_stat(path, *a, **kw):
            if str(path) == str(img_p):
                calls["n"] += 1
            return real_stat(path, *a, **kw)

        with patch("nexus.pixmap_cache.os.stat", side_effect=counting_stat):
            pm1 = cache.get_sync(str(img_p), 100, 150)
            self.assertIsNotNone(pm1)
            after_first = calls["n"]
            self.assertLessEqual(after_first, 2)
            for _ in range(10):
                pm_hit = cache.get_or_request(str(img_p), 100, 150)
                self.assertIsNotNone(pm_hit)
            # Zero additional os.stat() syscalls on repeated hits!
            self.assertEqual(calls["n"], after_first)
            cache.invalidate(str(img_p))
            cache.get_sync(str(img_p), 100, 150)
            self.assertGreater(calls["n"], after_first)

    def test_system_monitor_throttles_battery_polling(self):
        mon = SystemMonitor(interval_ms=3000)
        fake_batt = MagicMock(percent=78, power_plugged=True)
        with patch("nexus.monitor.psutil.sensors_battery", return_value=fake_batt) as mock_batt:
            for _ in range(6):
                st = mon.sample()
                self.assertEqual(st.battery_percent, 78)
            # Sampled on tick 0 and tick 5 only (2 calls across 6 ticks)
            self.assertEqual(mock_batt.call_count, 2)

    def test_game_card_caches_and_virtual_views_scroll_step(self):
        p1 = deterministic_palette("VALORANT")
        p2 = deterministic_palette("VALORANT")
        self.assertEqual(p1, p2)
        self.assertIsNotNone(match_brand_style("VALORANT"))

        grid = VirtualGameGridView()
        lst = VirtualGameListView()
        self.assertEqual(grid.verticalScrollBar().singleStep(), 26)
        self.assertEqual(lst.verticalScrollBar().singleStep(), 26)
        g1 = Game(id=1, title="One", executable_path="C:/1.exe")
        g2 = Game(id=2, title="Two", executable_path="C:/2.exe")
        grid.set_games([g1, g2])
        lst.set_games([g1, g2])
        grid.set_selected_id(1)
        grid.set_selected_id(2)
        lst.set_selected_id(2)
        self.assertEqual(grid.selected_game_id, 2)
        self.assertEqual(lst.selected_game_id, 2)

    def test_avatar_compression_level_launcher_key_and_fingerprint(self):
        src = self.tdp / "raw_avatar.png"
        Image.new("RGBA", (640, 480), (56, 189, 248, 255)).save(src, "PNG")
        jpg_bytes = prepare_avatar_jpeg_bytes(src, size=128)
        self.assertGreater(len(jpg_bytes), 300)
        self.assertLess(len(jpg_bytes), 25 * 1024)

        self.assertEqual(compute_gamer_level(0), (1, 0))
        self.assertEqual(compute_gamer_level(5 * 3600), (2, 0))
        self.assertEqual(compute_gamer_level(int(7.5 * 3600)), (2, 50))

        la = GameLauncherApp(name="Riot Client!", category="Client", executable_path="C:/riot.exe")
        self.assertEqual(compute_launcher_key(la), "client:riot-client")

        fp1 = compute_library_fingerprint(self.db)
        fp2 = compute_library_fingerprint(self.db)
        self.assertEqual(fp1, fp2)
        self.db.add_game(Game(title="New Game", platform="steam", external_id="99", executable_path="C:/n.exe"))
        fp3 = compute_library_fingerprint(self.db)
        self.assertNotEqual(fp1, fp3)

    @patch("nexus.supabase_sync.requests.post")
    @patch("nexus.supabase_sync.requests.get")
    def test_storage_avatar_cloud_save_and_catalog(self, mock_get, mock_post):
        self._seed_session()
        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        game = self.db.add_game(Game(title="GTA V", platform="steam", external_id="271590", executable_path="C:/gta.exe"))

        # Upload & download avatar
        src = self.tdp / "av.png"
        Image.new("RGB", (300, 300), (236, 72, 153)).save(src, "PNG")
        mock_post.return_value = _fake_resp(200, {})
        with patch("nexus.supabase_sync.AVATARS_DIR", self.tdp / "avatars"):
            ok, msg, local_av = client.upload_avatar(self.db, src)
            self.assertTrue(ok, msg)
            self.assertTrue(Path(local_av).is_file())
            self.assertIn(f"/storage/v1/object/{AVATAR_BUCKET}/uid-300/avatar.jpg", mock_post.call_args_list[0].args[0])

            mock_get.return_value = _fake_resp(200, content=b"\xff\xd8\xff\xe0DEMO")
            dl_av = client.download_avatar(self.db, "uid-300/avatar.jpg")
            self.assertIsNotNone(dl_av)
            self.assertTrue(Path(dl_av).is_file())

        # Cloud save size guard + upload/download
        huge = self.tdp / "huge.zip"
        with open(huge, "wb") as f:
            f.truncate(MAX_CLOUD_SAVE_BYTES + 10)
        ok_huge, msg_huge = client.upload_game_save_zip(self.db, game, huge)
        self.assertFalse(ok_huge)
        self.assertIn("5 MB", msg_huge)

        good_zip = self.tdp / "save.zip"
        good_zip.write_bytes(b"PK\x03\x04DEMO_SAVE")
        mock_post.return_value = _fake_resp(200, {})
        ok_up, _ = client.upload_game_save_zip(self.db, game, good_zip)
        self.assertTrue(ok_up)
        self.assertIn(f"/storage/v1/object/{SAVES_BUCKET}/uid-300/steam_271590/latest.zip", mock_post.call_args.args[0])

        mock_get.return_value = _fake_resp(200, content=b"PK\x03\x04CLOUD")
        ok_dl, _, out_p = client.download_game_save_zip(self.db, game, self.tdp / "dl")
        self.assertTrue(ok_dl)
        self.assertEqual(out_p.read_bytes(), b"PK\x03\x04CLOUD")

        # Artwork catalog lookup & contribute
        mock_get.return_value = _fake_resp(
            200,
            [{"game_key": "steam:271590", "cover_url": "https://cdn.example/cov.jpg", "hero_url": "", "source": "steam"}],
        )
        hits = client.lookup_artwork_catalog(["steam:271590", "bad key with spaces"])
        self.assertIn("steam:271590", hits)
        self.assertTrue(client.contribute_artwork_catalog(self.db, game, "https://cdn.example/cov.jpg"))

    @patch("nexus.supabase_sync.requests.post")
    @patch("nexus.supabase_sync.requests.get")
    def test_sync_fingerprint_skip_and_launcher_merge(self, mock_get, mock_post):
        self._seed_session()
        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        # Initial sync pushes nothing extra, pulls one cloud launcher
        mock_get.side_effect = [
            _fake_resp(200, []),  # profiles
            _fake_resp(200, []),  # folders
            _fake_resp(200, []),  # games
            _fake_resp(200, []),  # sessions
            _fake_resp(200, [{"launcher_key": "store:steam", "name": "Steam", "category": "store", "launch_count": 9}]),
            _fake_resp(200, []),  # devices (prune)
        ]
        mock_post.return_value = _fake_resp(201, {})
        ok, _, stats = client.sync_library(self.db, app_version="0.3.0", force=True)
        self.assertTrue(ok)
        self.assertEqual(stats["pulled_launchers"], 1)
        self.assertEqual(len(self.db.list_launchers()), 1)

        # Unchanged debounced sync skips ALL network traffic
        mock_get.reset_mock()
        mock_post.reset_mock()
        ok_skip, _, stats_skip = client.sync_library(self.db, app_version="0.3.0", force=False)
        self.assertTrue(ok_skip)
        self.assertTrue(stats_skip["skipped"])
        self.assertEqual(mock_get.call_count, 0)
        self.assertEqual(mock_post.call_count, 0)

    def test_ui_level_badge_cloud_saves_and_o1_mainwindow(self):
        g = self.db.add_game(
            Game(title="GTA V", platform="steam", external_id="271590", executable_path="C:/g.exe", total_playtime_seconds=12 * 3600, tags=["Action"])
        )
        f = self.db.add_folder(GameFolder(name="Pack", color="#38BDF8"))
        self.db.set_folder_games(f.id, [g.id])

        # Guest Cloud Save buttons disabled
        ex_guest = GameExtrasDialog(self.db, g)
        ex_guest.show()
        self.assertFalse(ex_guest._btn_cloud_push.isEnabled())
        self.assertFalse(ex_guest._btn_cloud_pull.isEnabled())
        ex_guest.close()

        # Signed-in Cloud Save buttons enabled + AccountDialog Level badge
        self._seed_session()
        ex_auth = GameExtrasDialog(self.db, g)
        ex_auth.show()
        self.assertTrue(ex_auth._btn_cloud_push.isEnabled())
        self.assertTrue(ex_auth._btn_cloud_pull.isEnabled())
        ex_auth.close()

        ad = AccountDialog(self.db)
        ad.show()
        self.assertEqual(ad._level_badge.text(), "Lv.3")
        ad.close()

        # MainWindow O(1) caches & single-pass counts parity
        win = MainWindow(self.db)
        self.assertIsNotNone(win._get_game(g.id))
        self.assertIsNotNone(win._get_folder(f.id))
        self.assertEqual(win._games_by_id[g.id].title, "GTA V")
        win._force_quit = True
        win._cleanup_resources()


if __name__ == "__main__":
    unittest.main()
