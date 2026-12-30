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

from PyQt5.QtWidgets import QApplication

from nexus.config import DEFAULT_SETTINGS
from nexus.database import GameDatabase
from nexus.models import Game
from nexus.supabase_sync import (
    MAX_CLOUD_SAVE_BYTES,
    SupabaseSession,
    SupabaseSyncClient,
    estimate_cloud_footprint_kb,
    record_cloud_tombstone,
    save_session_to_db,
    translate_auth_error,
)
from nexus.ui import theme
from nexus.ui.dialogs.account_dialog import AccountDialog
from nexus.ui.dialogs.media_saves_dialog import GameExtrasDialog
from nexus.ui.widgets import game_card


def _fake_resp(status: int, json_data=None, text: str = ""):
    r = MagicMock()
    r.status_code = status
    r.text = text or ("" if json_data is None else str(json_data))
    r.json.return_value = json_data if json_data is not None else {}
    return r


class TestV031CleanupAndFreeTier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tdp = Path(self._tmp.name)
        self.db = GameDatabase(self.tdp / "v031.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def _seed_session(self) -> None:
        save_session_to_db(
            self.db,
            SupabaseSession(
                access_token="tok_31",
                refresh_token="ref_31",
                expires_at=int(time.time()) + 3600,
                user_id="uid-31",
                email="free@nexus.vn",
            ),
        )

    def test_dead_code_and_legacy_settings_removed(self):
        root = Path(__file__).resolve().parent.parent
        self.assertFalse((root / "nexus" / "ui" / "widgets" / "game_list_row.py").exists())
        self.assertFalse(hasattr(game_card, "GameCard"))
        self.assertFalse(hasattr(theme, "get_theme"))
        self.assertEqual(len(theme.THEMES), 5)

        for dead_key in ("show_detail_panel", "show_hidden", "supabase_auto_sync", "supabase_url", "supabase_key"):
            self.assertNotIn(dead_key, DEFAULT_SETTINGS)
        self.assertIn("cloud_tombstones", DEFAULT_SETTINGS)

    def test_free_tier_limits_footprint_and_paused_message(self):
        self.assertEqual(MAX_CLOUD_SAVE_BYTES, 5 * 1024 * 1024)
        self.db.add_game(Game(title="A", executable_path="C:/a.exe"))
        kb = estimate_cloud_footprint_kb(self.db)
        self.assertGreater(kb, 1.0)
        self.assertLess(kb, 20.0)

        msg_paused = translate_auth_error("project is paused")
        self.assertIn("tạm ngủ", msg_paused)
        self.assertIn("Offline", msg_paused)

        # Oversized save (>5 MB) blocked
        self._seed_session()
        big = self.tdp / "big.zip"
        with open(big, "wb") as f:
            f.truncate(MAX_CLOUD_SAVE_BYTES + 1)
        ok, msg = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_t").upload_game_save_zip(
            self.db, Game(title="A", platform="pc", executable_path="C:/a.exe"), big
        )
        self.assertFalse(ok)
        self.assertIn("5 MB", msg)

    @patch("nexus.supabase_sync.requests.delete")
    @patch("nexus.supabase_sync.requests.post")
    @patch("nexus.supabase_sync.requests.get")
    def test_tombstones_companion_apps_and_storage_delete(self, mock_get, mock_post, mock_delete):
        self._seed_session()
        local_g = self.db.add_game(Game(title="LOL", platform="riot", external_id="league_of_legends.live", executable_path="C:/r.exe"))
        record_cloud_tombstone(self.db, "games", "steam:999")
        record_cloud_tombstone(self.db, "folders", "RPG & FPS")
        record_cloud_tombstone(self.db, "launchers", "store:gog")

        mock_delete.return_value = _fake_resp(204)
        mock_get.side_effect = [
            _fake_resp(200, []),  # profiles
            _fake_resp(200, []),  # folders
            _fake_resp(
                200,
                [
                    {
                        "game_key": "riot:league_of_legends.live",
                        "title": "LOL",
                        "platform": "riot",
                        "external_id": "league_of_legends.live",
                        "companion_apps": [{"name": "MetaTFT", "path": "C:/m.exe", "args": "", "auto_close": True}],
                    }
                ],
            ),
            _fake_resp(200, []),  # sessions
            _fake_resp(200, []),  # launchers
            _fake_resp(200, []),  # devices (prune check)
        ]
        mock_post.return_value = _fake_resp(201, {})

        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_t")
        ok, msg, stats = client.sync_library(self.db, app_version="0.3.1", force=True)
        self.assertTrue(ok, msg)
        self.assertEqual(stats["deleted_cloud"], 3)
        self.assertEqual(self.db.get_setting("cloud_tombstones"), {"games": [], "folders": [], "launchers": []})

        del_urls = [c.args[0] for c in mock_delete.call_args_list]
        self.assertTrue(any("user_games?user_id=eq.uid-31&game_key=eq.steam%3A999" in u for u in del_urls))
        self.assertTrue(any("user_folders?user_id=eq.uid-31&name=eq.RPG%20%26%20FPS" in u for u in del_urls))
        self.assertTrue(any("user_launchers?user_id=eq.uid-31&launcher_key=eq.store%3Agog" in u for u in del_urls))

        reloaded_g = self.db.get_game(local_g.id)
        self.assertEqual(len(reloaded_g.companion_apps), 1)
        self.assertEqual(reloaded_g.companion_apps[0]["name"], "MetaTFT")

        # Delete avatar & delete cloud save
        av_file = self.tdp / "av.jpg"
        av_file.write_bytes(b"IMG")
        self.db.set_setting("account_avatar_path", "uid-31/avatar.jpg")
        self.db.set_setting("account_avatar_local", str(av_file))
        ok_av, _ = client.delete_avatar(self.db)
        self.assertTrue(ok_av)
        self.assertFalse(av_file.exists())
        self.assertEqual(self.db.get_setting("account_avatar_path"), "")

        ok_sv, _ = client.delete_game_save_zip(self.db, reloaded_g)
        self.assertTrue(ok_sv)

    def test_ui_footprint_delete_avatar_and_delete_save_controls(self):
        g = self.db.add_game(Game(title="GTA V", platform="steam", external_id="271590", executable_path="C:/g.exe"))
        self._seed_session()
        self.db.set_setting("account_avatar_path", "uid-31/avatar.jpg")

        ad = AccountDialog(self.db)
        ad.show()
        self.assertIn("KB Cloud", ad._lib_counts_lbl.text())
        self.assertTrue(ad._btn_delete_avatar.isVisible())
        ad.close()

        ex = GameExtrasDialog(self.db, g)
        ex.show()
        self.assertTrue(ex._btn_cloud_del.isEnabled())
        self.assertIn("5 MB", ex._cloud_save_status.text())
        ex.close()


if __name__ == "__main__":
    unittest.main()
