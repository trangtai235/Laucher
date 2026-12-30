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

from nexus.database import GameDatabase
from nexus.models import Game, GameFolder
from nexus.supabase_sync import (
    SupabaseSession,
    SupabaseSyncClient,
    _normalize_iso_sec,
    _to_pg_timestamptz,
    compute_game_key,
    save_session_to_db,
    translate_auth_error,
)
from nexus.ui.dialogs.account_dialog import AccountDialog
from nexus.ui.dialogs.settings_dialog import SettingsDialog
from nexus.ui.widgets.sidebar import Sidebar


def _fake_resp(status: int, json_data=None, text: str = ""):
    r = MagicMock()
    r.status_code = status
    r.text = text or ("" if json_data is None else str(json_data))
    r.json.return_value = json_data if json_data is not None else {}
    return r


class TestV020Accounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tdp = Path(self._tmp.name)
        self.db = GameDatabase(self.tdp / "v020.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def _seed_session(self, uid: str = "uid-100", email: str = "player@nexus.vn") -> None:
        save_session_to_db(
            self.db,
            SupabaseSession(
                access_token="tok_valid",
                refresh_token="ref_valid",
                expires_at=int(time.time()) + 3600,
                user_id=uid,
                email=email,
            ),
        )

    def test_game_key_and_timestamp_helpers(self):
        g_ext = Game(title="GTA V", platform="Steam", external_id="271590", executable_path="steam://rungameid/271590")
        self.assertEqual(compute_game_key(g_ext), "steam:271590")

        g_title = Game(title="Đấu Trường Chân Lý!", platform="PC", executable_path="C:/tft.exe")
        self.assertTrue(compute_game_key(g_title).startswith("pc:"))
        self.assertNotIn("!", compute_game_key(g_title))

        self.assertIsNone(_to_pg_timestamptz(""))
        self.assertIsNone(_to_pg_timestamptz("   "))
        self.assertEqual(_to_pg_timestamptz("2026-12-30T20:15:00"), "2026-12-30T20:15:00")
        self.assertEqual(_normalize_iso_sec("2026-12-30T20:15:00+00:00"), "2026-12-30T20:15:00")
        self.assertEqual(_normalize_iso_sec("2026-12-30T20:15:00Z"), "2026-12-30T20:15:00")

    def test_translate_auth_error_vietnamese(self):
        self.assertIn("không chính xác", translate_auth_error("Invalid login credentials"))
        self.assertIn("xác nhận", translate_auth_error("Email not confirmed"))
        self.assertIn("đã có tài khoản", translate_auth_error("User already registered"))
        self.assertIn("6 ký tự", translate_auth_error("Password should be at least 6 characters"))
        self.assertIn("không hợp lệ", translate_auth_error("Unable to validate email address: invalid format"))
        self.assertIn("quá nhanh", translate_auth_error("email rate limit exceeded"))
        self.assertIn("khác mật khẩu", translate_auth_error("New password should be different from the old password."))

    def test_import_play_session_deduplicates_without_double_counting(self):
        g = self.db.add_game(
            Game(
                title="VALORANT",
                platform="riot",
                external_id="valorant.live",
                executable_path="C:/riot.exe",
                play_count=2,
                total_playtime_seconds=3600,
            )
        )
        added1 = self.db.import_play_session_if_missing(g.id, "2026-12-30T20:15:00+00:00", "2026-12-30T20:45:00+00:00", 1800)
        added2 = self.db.import_play_session_if_missing(g.id, "2026-12-30T20:15:00", "2026-12-30T20:45:00", 1800)
        self.assertTrue(added1)
        self.assertFalse(added2)
        self.assertEqual(len(self.db.list_all_play_sessions()), 1)
        # Aggregate playtime is synced via max(), never double-incremented here
        reloaded = self.db.get_game(g.id)
        self.assertEqual(reloaded.total_playtime_seconds, 3600)
        self.assertEqual(reloaded.play_count, 2)

    @patch("nexus.supabase_sync.requests.post")
    @patch("nexus.supabase_sync.requests.put")
    def test_signup_reset_change_password_and_profile(self, mock_put, mock_post):
        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        # Immediate signup session upserts initial profile row
        mock_post.side_effect = [
            _fake_resp(
                200,
                {
                    "access_token": "tok_new",
                    "refresh_token": "ref_new",
                    "expires_in": 3600,
                    "user": {"id": "uid-new", "email": "new@nexus.vn"},
                },
            ),
            _fake_resp(201, {}),
        ]
        ok, msg, sess = client.sign_up("new@nexus.vn", "secret123", display_name="TaiGamer")
        self.assertTrue(ok)
        self.assertEqual(sess.user_id, "uid-new")
        self.assertIn("TaiGamer", msg)
        self.assertEqual(mock_post.call_count, 2)
        self.assertEqual(mock_post.call_args_list[0].kwargs["json"]["data"]["display_name"], "TaiGamer")
        self.assertIn("/rest/v1/profiles", mock_post.call_args_list[1].args[0])

        # Password reset
        mock_post.side_effect = None
        mock_post.return_value = _fake_resp(200, {})
        ok_r, msg_r = client.send_password_reset("new@nexus.vn")
        self.assertTrue(ok_r)
        self.assertIn("đặt lại mật khẩu", msg_r)

        # Change password & update profile
        self._seed_session()
        mock_put.return_value = _fake_resp(200, {"id": "uid-100"})
        ok_cp, _ = client.change_password(self.db, "newpass456")
        self.assertTrue(ok_cp)
        self.assertEqual(mock_put.call_args.kwargs["headers"]["Authorization"], "Bearer tok_valid")

        mock_post.return_value = _fake_resp(201, {})
        ok_up, _, prof = client.update_profile(self.db, "ProGamer", "#EC4899", "Love RPG")
        self.assertTrue(ok_up)
        self.assertEqual(prof.display_name, "ProGamer")
        self.assertEqual(self.db.get_setting("account_avatar_color"), "#EC4899")

    @patch("nexus.supabase_sync.requests.post")
    @patch("nexus.supabase_sync.requests.get")
    def test_sync_library_two_way_merge(self, mock_get, mock_post):
        self._seed_session()
        local_gta = self.db.add_game(
            Game(
                title="Grand Theft Auto V",
                platform="steam",
                external_id="271590",
                executable_path=r"D:\Games\GTA5.exe",
                cover_path=r"D:\covers\gta.jpg",
                tags=["Action"],
                play_count=3,
                total_playtime_seconds=5000,
                last_played_at="2026-12-28T10:00:00",
            )
        )
        f_local = self.db.add_folder(GameFolder(name="Favorites Pack", color="#F59E0B"))
        self.db.set_folder_games(f_local.id, [local_gta.id])
        self.db.record_play_session(local_gta.id, "2026-12-28T09:00:00", "2026-12-28T10:00:00", 3600)

        cloud_profile = [{"display_name": "CloudTai", "avatar_color": "#10B981", "bio": "From laptop B"}]
        cloud_folders = [{"name": "FPS Cloud", "color": "#F43F5E", "description": "Shooters", "sort_order": 1}]
        cloud_games = [
            {
                "game_key": "steam:271590",
                "title": "Grand Theft Auto V",
                "platform": "steam",
                "external_id": "271590",
                "executable_path": r"C:\OtherLaptop\GTA5.exe",
                "tags": ["Open World", "action"],
                "folders": ["FPS Cloud"],
                "notes": "Beat story mode",
                "rating": 5,
                "is_favorite": True,
                "is_pinned": True,
                "play_count": 7,
                "total_playtime_seconds": 12000,
                "last_played_at": "2026-12-30T19:00:00+00:00",
            },
            {
                "game_key": "riot:valorant.live",
                "title": "VALORANT",
                "platform": "riot",
                "external_id": "valorant.live",
                "executable_path": r"C:\Riot\RiotClientServices.exe",
                "tags": ["FPS"],
                "folders": ["FPS Cloud"],
                "play_count": 4,
                "total_playtime_seconds": 7200,
                "last_played_at": "2026-12-29T21:00:00+00:00",
            },
        ]
        cloud_sessions = [
            {
                "game_key": "steam:271590",
                "started_at": "2026-12-28T09:00:00+00:00",  # duplicate of local
                "ended_at": "2026-12-28T10:00:00+00:00",
                "duration_seconds": 3600,
            },
            {
                "game_key": "riot:valorant.live",
                "started_at": "2026-12-29T20:00:00+00:00",  # new from cloud
                "ended_at": "2026-12-29T21:00:00+00:00",
                "duration_seconds": 3600,
            },
        ]

        mock_get.side_effect = [
            _fake_resp(200, cloud_profile),
            _fake_resp(200, cloud_folders),
            _fake_resp(200, cloud_games),
            _fake_resp(200, cloud_sessions),
            _fake_resp(200, []),  # launchers
            _fake_resp(200, []),  # devices (prune)
        ]
        mock_post.return_value = _fake_resp(201, {})

        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        ok, msg, stats = client.sync_library(self.db, app_version="0.3.0")
        self.assertTrue(ok, msg)
        self.assertEqual(stats["pulled_folders"], 1)
        self.assertEqual(stats["pulled_games"], 1)
        self.assertEqual(stats["merged_games"], 1)
        self.assertEqual(stats["pulled_sessions"], 1)
        self.assertEqual(stats["pushed_games"], 2)

        # Verify local merge preserved local executable_path/cover_path and used max playtime
        gta = self.db.get_game(local_gta.id)
        self.assertEqual(gta.executable_path, r"D:\Games\GTA5.exe")
        self.assertEqual(gta.cover_path, r"D:\covers\gta.jpg")
        self.assertEqual(gta.total_playtime_seconds, 12000)
        self.assertEqual(gta.play_count, 7)
        self.assertTrue(gta.is_favorite)
        self.assertTrue(gta.is_pinned)
        self.assertEqual(gta.rating, 5)
        self.assertEqual(gta.notes, "Beat story mode")
        self.assertIn("Open World", gta.tags)
        self.assertEqual(self.db.get_setting("account_display_name"), "CloudTai")
        self.assertEqual(len(self.db.list_all_play_sessions()), 2)

        # Verify upsert endpoints & bearer token
        posted_urls = [c.args[0] for c in mock_post.call_args_list]
        self.assertTrue(any("user_folders?on_conflict=user_id,name" in u for u in posted_urls))
        self.assertTrue(any("user_games?on_conflict=user_id,game_key" in u for u in posted_urls))
        self.assertTrue(any("user_play_sessions?on_conflict=user_id,game_key,started_at" in u for u in posted_urls))
        self.assertTrue(any("user_devices?on_conflict=user_id,device_id" in u for u in posted_urls))
        self.assertTrue(any("profiles?on_conflict=id" in u for u in posted_urls))
        for c in mock_post.call_args_list:
            self.assertEqual(c.kwargs["headers"]["Authorization"], "Bearer tok_valid")

    def test_account_dialog_signed_out_and_signed_in_ui(self):
        dlg = AccountDialog(self.db, initial_mode="login")
        dlg.show()
        self.assertEqual(dlg._stack.currentIndex(), 0)
        self.assertFalse(dlg._reg_name_wrap.isVisible())
        dlg._set_auth_mode("register")
        self.assertTrue(dlg._reg_name_wrap.isVisible())
        self.assertTrue(dlg._reg_pw2_wrap.isVisible())

        # Validation error on empty email
        dlg._edit_email.setText("bad-email")
        dlg._edit_password.setText("123456")
        dlg._submit_auth()
        self.assertTrue(dlg._auth_status_lbl.isVisible())
        self.assertIn("email", dlg._auth_status_lbl.text().lower())
        dlg.close()

        # Signed-in Profile mode
        self._seed_session(email="tai@nexus.vn")
        self.db.set_setting("account_display_name", "TaiVN")
        self.db.set_setting("account_avatar_color", "#A78BFA")
        self.db.set_setting("supabase_last_sync", "2026-12-30T21:00:00")
        dlg2 = AccountDialog(self.db)
        dlg2.show()
        self.assertEqual(dlg2._stack.currentIndex(), 1)
        self.assertEqual(dlg2._prof_name_lbl.text(), "TaiVN")
        self.assertEqual(dlg2._avatar_circle.text(), "T")
        dlg2._pick_avatar_color("#10B981")
        self.assertEqual(dlg2._selected_color, "#10B981")
        self.assertTrue(dlg2._chk_auto_sync.isChecked())
        dlg2.close()

    def test_sidebar_account_card_and_settings_summary(self):
        sb = Sidebar()
        sb.update_account_ui(signed_in=False)
        self.assertEqual(sb._account_card._name_lbl.text(), "Đăng nhập Nexus")
        sb.update_account_ui(
            signed_in=True,
            display_name="TaiPro",
            email="tai@nexus.vn",
            avatar_color="#F43F5E",
            status_text="● Đã đồng bộ • Vừa xong",
        )
        self.assertEqual(sb._account_card._name_lbl.text(), "TaiPro")
        self.assertIsNotNone(sb._account_card._avatar_lbl.pixmap())
        self.assertFalse(sb._account_card._avatar_lbl.pixmap().isNull())

        dlg = SettingsDialog(self.db, initial_tab=2)
        dlg.show()
        self.assertFalse(hasattr(dlg, "sb_url_edit"))
        self.assertFalse(hasattr(dlg, "sb_key_edit"))
        emitted = []
        dlg.account_requested.connect(lambda: emitted.append(True))
        dlg._btn_manage_account.click()
        self.assertEqual(emitted, [True])
        dlg.close()


if __name__ == "__main__":
    unittest.main()
