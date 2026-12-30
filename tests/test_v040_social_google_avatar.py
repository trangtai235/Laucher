import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import requests
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")
os.environ.setdefault("NEXUS_NO_GAMEPAD", "1")

from PyQt5.QtWidgets import QApplication

from nexus.config import AVATAR_FRAMES, AVATAR_PRESETS, DEFAULT_SETTINGS
from nexus.database import GameDatabase
from nexus.models import Game
from nexus.social_sync import (
    MAX_MESSAGE_LENGTH,
    FriendProfile,
    FriendRequest,
    SocialSnapshot,
    SocialSyncClient,
    compute_adaptive_poll_interval_ms,
    compute_effective_status,
    is_presence_heartbeat_allowed,
)
from nexus.supabase_sync import (
    SupabaseSession,
    SupabaseSyncClient,
    _OAuthCallbackServer,
    build_google_oauth_url,
    generate_pkce_pair,
    prepare_avatar_jpeg_bytes_ex,
    save_session_to_db,
    translate_auth_error,
)
from nexus.ui.avatar_utils import draw_google_g_icon, render_avatar_pixmap
from nexus.ui.dialogs.account_dialog import AccountDialog
from nexus.ui.dialogs.avatar_dialog import AvatarCustomizerDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.widgets.detail_panel import DetailPanel
from nexus.ui.widgets.friends_chat_view import FriendsChatView
from nexus.ui.widgets.sidebar import Sidebar


def _fake_resp(status: int, json_data=None, content: bytes = b"", text: str = ""):
    r = MagicMock()
    r.status_code = status
    r.content = content
    r.text = text or ("" if json_data is None else str(json_data))
    r.json.return_value = json_data if json_data is not None else {}
    return r


class TestV040SocialGoogleAvatar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tdp = Path(self._tmp.name)
        self.db = GameDatabase(self.tdp / "v040.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def _seed_session(self, uid: str = "uid-40", email: str = "g@nexus.vn", provider: str = "google") -> None:
        save_session_to_db(
            self.db,
            SupabaseSession(
                access_token="tok_40",
                refresh_token="ref_40",
                expires_at=int(time.time()) + 3600,
                user_id=uid,
                email=email,
                auth_provider=provider,
                google_avatar_url="https://lh3.googleusercontent.com/demo.png" if provider == "google" else "",
            ),
        )

    def test_pkce_google_oauth_url_and_error_translations(self):
        verifier, challenge = generate_pkce_pair()
        self.assertGreaterEqual(len(verifier), 43)
        self.assertNotIn("=", challenge)
        self.assertNotEqual(verifier, challenge)

        url = build_google_oauth_url("https://demo.supabase.co", "http://127.0.0.1:54391/auth/callback", challenge)
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        self.assertEqual(parsed.path, "/auth/v1/authorize")
        self.assertEqual(qs["provider"], ["google"])
        self.assertEqual(qs["code_challenge_method"], ["s256"])
        self.assertEqual(qs["code_challenge"], [challenge])
        self.assertEqual(qs["redirect_to"], ["http://127.0.0.1:54391/auth/callback"])

        self.assertIn("chưa được bật", translate_auth_error("Unsupported provider: provider is not enabled"))
        self.assertIn("từ chối", translate_auth_error("access_denied"))
        self.assertIn("hết hạn", translate_auth_error("invalid_grant"))

    def test_oauth_loopback_callback_server_and_cancel(self):
        srv = _OAuthCallbackServer(preferred_port=0)

        def _hit():
            time.sleep(0.08)
            requests.get(f"http://127.0.0.1:{srv.port}/auth/callback?code=abc-pkce-123", timeout=2.0)

        t = threading.Thread(target=_hit, daemon=True)
        t.start()
        ok, code, err = srv.wait_for_callback(timeout_sec=3.0)
        t.join(timeout=2.0)
        self.assertTrue(ok, err)
        self.assertEqual(code, "abc-pkce-123")

        # Cancel flow returns promptly
        srv2 = _OAuthCallbackServer(preferred_port=0)
        cancel_evt = threading.Event()
        cancel_evt.set()
        ok2, code2, err2 = srv2.wait_for_callback(timeout_sec=5.0, cancel_check=cancel_evt.is_set)
        self.assertFalse(ok2)
        self.assertEqual(code2, "")
        self.assertIn("hủy", err2.lower())

    @patch("nexus.supabase_sync.requests.post")
    def test_exchange_pkce_code_parses_google_metadata(self, mock_post):
        mock_post.return_value = _fake_resp(
            200,
            {
                "access_token": "gtok",
                "refresh_token": "gref",
                "expires_in": 3600,
                "user": {
                    "id": "uid-google",
                    "email": "gamer@gmail.com",
                    "app_metadata": {"provider": "google"},
                    "user_metadata": {
                        "full_name": "Tai Nguyen",
                        "avatar_url": "https://lh3.googleusercontent.com/pic.jpg",
                    },
                },
            },
        )
        client = SupabaseSyncClient("https://demo.supabase.co", "sb_publishable_test")
        ok, msg, sess = client.exchange_pkce_code("code123", "ver123")
        self.assertTrue(ok, msg)
        self.assertEqual(sess.auth_provider, "google")
        self.assertEqual(sess.google_name, "Tai Nguyen")
        self.assertEqual(sess.google_avatar_url, "https://lh3.googleusercontent.com/pic.jpg")
        self.assertIn("grant_type=pkce", mock_post.call_args.args[0])
        self.assertEqual(mock_post.call_args.kwargs["json"]["auth_code"], "code123")

    def test_avatar_crop_zoom_rotate_renderer_and_customizer_dialog(self):
        src = self.tdp / "wide.png"
        Image.new("RGB", (640, 360), (20, 180, 240)).save(src, "PNG")
        b1 = prepare_avatar_jpeg_bytes_ex(src, size=160, zoom=1.0, offset_x=0.0, offset_y=0.0, rotation=0)
        b2 = prepare_avatar_jpeg_bytes_ex(src, size=160, zoom=2.2, offset_x=0.5, offset_y=-0.3, rotation=90)
        self.assertGreater(len(b1), 300)
        self.assertLess(len(b1), 30 * 1024)
        self.assertGreater(len(b2), 300)
        self.assertLess(len(b2), 30 * 1024)

        self.assertEqual(len(AVATAR_FRAMES), 7)
        self.assertGreaterEqual(len(AVATAR_PRESETS), 10)

        pm = render_avatar_pixmap(
            48, display_name="Tai", avatar_color="#F43F5E", avatar_frame="rainbow_prism", avatar_preset="crown", presence_dot="online"
        )
        self.assertFalse(pm.isNull())
        self.assertEqual(pm.width(), 48)
        self.assertFalse(draw_google_g_icon(18).isNull())

        dlg = AvatarCustomizerDialog(
            "Tai",
            avatar_color="#38BDF8",
            avatar_frame="cyber_gradient",
            avatar_preset="controller",
            current_photo_path=str(src),
            has_remote_photo=True,
            google_avatar_url="https://lh3.googleusercontent.com/pic.jpg",
        )
        dlg.show()
        self.assertTrue(dlg._btn_use_google.isVisible())
        self.assertTrue(dlg._btn_delete_photo.isVisible())
        dlg._pick_frame("gold_pro")
        dlg._pick_preset("flame")
        dlg._on_apply()
        self.assertEqual(dlg.result_frame, "gold_pro")
        self.assertEqual(dlg.result_preset, "flame")
        self.assertEqual(dlg.result_mode, "preset")
        dlg.close()

    @patch("nexus.supabase_sync.requests.post")
    @patch("nexus.supabase_sync.requests.get")
    def test_cross_device_lww_profile_sync(self, mock_get, mock_post):
        self._seed_session()
        self.db.set_setting("account_display_name", "OldLocal")
        self.db.set_setting("account_profile_updated_at", "2026-12-20T10:00:00")
        self.db.set_setting("account_avatar_path", "uid-40/avatar.jpg")
        av_local = self.tdp / "old_av.jpg"
        av_local.write_bytes(b"OLD")
        self.db.set_setting("account_avatar_local", str(av_local))

        # Newer cloud profile overwrites local (including frame, preset, presence, cleared avatar!)
        cloud_newer = [
            {
                "display_name": "NewCloud",
                "friend_code": "NewCloud#4821",
                "avatar_color": "#10B981",
                "avatar_path": "",
                "avatar_frame": "gold_pro",
                "avatar_preset": "crown",
                "bio": "Synced across PCs",
                "presence_mode": "invisible",
                "custom_status": "Hidden mode",
                "show_playing_game": False,
                "theme_name": "neon_tokyo",
                "custom_theme_colors": {},
                "preferences": {"card_size": "large"},
                "profile_updated_at": "2026-12-30T15:00:00+00:00",
            }
        ]
        mock_get.return_value = _fake_resp(200, cloud_newer)
        client = SupabaseSyncClient("https://demo.supabase.co", "sb_publishable_test")
        ok, msg, prof = client.fetch_profile(self.db)
        self.assertTrue(ok, msg)
        self.assertEqual(prof.display_name, "NewCloud")
        self.assertEqual(prof.friend_code, "NewCloud#4821")
        self.assertEqual(prof.avatar_frame, "gold_pro")
        self.assertEqual(prof.avatar_preset, "crown")
        self.assertEqual(prof.presence_mode, "invisible")
        self.assertFalse(prof.show_playing_game)
        self.assertFalse(av_local.exists())
        self.assertEqual(self.db.get_setting("theme_name"), "neon_tokyo")
        self.assertEqual(self.db.get_setting("card_size"), "large")

        # Older cloud profile does NOT overwrite newer local profile
        self.db.set_setting("account_display_name", "LocalIsNewer")
        self.db.set_setting("account_profile_updated_at", "2026-12-31T10:00:00")
        ok2, _, prof2 = client.fetch_profile(self.db)
        self.assertTrue(ok2)
        self.assertEqual(prof2.display_name, "LocalIsNewer")

    @patch("nexus.supabase_sync.requests.patch")
    def test_invisible_mode_sends_zero_heartbeats_and_ttl_expires(self, mock_patch):
        self._seed_session()
        self.db.set_setting("account_presence_mode", "invisible")
        self.assertFalse(is_presence_heartbeat_allowed("invisible"))
        self.assertTrue(is_presence_heartbeat_allowed("online"))

        sc = SocialSyncClient(SupabaseSyncClient("https://demo.supabase.co", "sb_publishable_test"))
        self.assertTrue(sc.send_heartbeat(self.db, current_game="VALORANT", gamer_level=4))
        self.assertTrue(sc.mark_offline(self.db))
        self.assertEqual(mock_patch.call_count, 0)

        # Online heartbeat sends PATCH cleanly
        self.db.set_setting("account_presence_mode", "online")
        self.db.set_setting("account_show_playing_game", True)
        mock_patch.return_value = _fake_resp(204)
        self.assertTrue(sc.send_heartbeat(self.db, current_game="VALORANT", gamer_level=4))
        self.assertEqual(mock_patch.call_count, 2)
        self.assertEqual(mock_patch.call_args_list[0].kwargs["json"]["current_game"], "VALORANT")

        # TTL expiration prevents ghost-online
        now = datetime.now(timezone.utc)
        fresh_ts = (now - timedelta(seconds=20)).isoformat()
        stale_ts = (now - timedelta(seconds=120)).isoformat()
        self.assertEqual(compute_effective_status("online", fresh_ts, now_ts=now.timestamp()), "online")
        self.assertEqual(compute_effective_status("online", stale_ts, now_ts=now.timestamp()), "offline")
        self.assertEqual(compute_effective_status("offline", fresh_ts, now_ts=now.timestamp()), "offline")

        # Adaptive polling cadence
        self.assertEqual(compute_adaptive_poll_interval_ms(chat_active=True, window_visible=True), 3000)
        self.assertEqual(compute_adaptive_poll_interval_ms(chat_active=False, window_visible=True), 25000)
        self.assertEqual(compute_adaptive_poll_interval_ms(chat_active=False, window_visible=False), 60000)
        self.assertEqual(compute_adaptive_poll_interval_ms(chat_active=False, window_visible=False, low_ram_mode=True), 0)

    @patch("nexus.supabase_sync.requests.delete")
    @patch("nexus.supabase_sync.requests.patch")
    @patch("nexus.supabase_sync.requests.post")
    @patch("nexus.supabase_sync.requests.get")
    def test_friends_and_chat_keyset_api(self, mock_get, mock_post, mock_patch, mock_delete):
        self._seed_session(uid="uid-me")
        sc = SocialSyncClient(SupabaseSyncClient("https://demo.supabase.co", "sb_publishable_test"))

        # Self friend request blocked
        mock_get.return_value = _fake_resp(200, [{"user_id": "uid-me", "display_name": "Me", "friend_code": "Me#1000"}])
        ok_self, msg_self = sc.send_friend_request(self.db, "Me#1000")
        self.assertFalse(ok_self)
        self.assertIn("chính mình", msg_self)

        # Friend request to peer succeeds
        mock_get.return_value = _fake_resp(200, [{"user_id": "uid-peer", "display_name": "Ban", "friend_code": "Ban#2000"}])
        mock_post.return_value = _fake_resp(201)
        ok_fr, _ = sc.send_friend_request(self.db, "Ban#2000")
        self.assertTrue(ok_fr)

        # Accept & remove
        mock_patch.return_value = _fake_resp(204)
        self.assertTrue(sc.respond_friend_request(self.db, 7, accept=True)[0])
        mock_delete.return_value = _fake_resp(204)
        self.assertTrue(sc.respond_friend_request(self.db, 7, accept=False)[0])

        # Message length cap
        ok_long, msg_long, _ = sc.send_message(self.db, "uid-peer", "x" * (MAX_MESSAGE_LENGTH + 1))
        self.assertFalse(ok_long)
        self.assertIn("500", msg_long)

        # Send message & keyset fetch
        mock_post.return_value = _fake_resp(
            201,
            [{"id": 11, "sender_id": "uid-me", "recipient_id": "uid-peer", "body": "Duo?", "msg_type": "text", "meta": {}, "created_at": "2026-12-30T18:00:00Z"}],
        )
        ok_sm, _, dm = sc.send_message(self.db, "uid-peer", "Duo?")
        self.assertTrue(ok_sm)
        self.assertEqual(dm.id, 11)

        mock_get.return_value = _fake_resp(
            200,
            [
                {"id": 11, "sender_id": "uid-me", "recipient_id": "uid-peer", "body": "Duo?", "msg_type": "text", "meta": {}, "created_at": "2026-12-30T18:00:00Z"},
                {"id": 10, "sender_id": "uid-peer", "recipient_id": "uid-me", "body": "Hi", "msg_type": "text", "meta": {}, "created_at": "2026-12-30T17:59:00Z"},
            ],
        )
        ok_fc, _, msgs = sc.fetch_conversation(self.db, "uid-peer", limit=50, before_id=12)
        self.assertTrue(ok_fc)
        self.assertEqual([m.id for m in msgs], [10, 11])
        self.assertIn("id=lt.12", mock_get.call_args.args[0])

        # Recall message
        self.assertTrue(sc.recall_message(self.db, 11)[0])

    def test_ui_google_button_friends_view_missing_exe_and_busy_mute(self):
        # Settings key exists & legacy keys remain removed
        self.assertIn("social_notifications_enabled", DEFAULT_SETTINGS)
        self.assertIn("account_friend_code", DEFAULT_SETTINGS)
        self.assertNotIn("supabase_url", DEFAULT_SETTINGS)

        # Signed-out AccountDialog shows Google button
        ad_out = AccountDialog(self.db)
        ad_out.show()
        self.assertTrue(ad_out._btn_google.isVisible())
        self.assertIn("Google", ad_out._btn_google.text())
        ad_out.close()

        # Signed-in Google AccountDialog shows Friend Code + "Đặt mật khẩu bổ sung"
        self._seed_session(provider="google")
        self.db.set_setting("account_friend_code", "TaiGamer#4821")
        self.db.set_setting("account_display_name", "TaiGamer")
        ad_in = AccountDialog(self.db)
        ad_in.show()
        self.assertIn("TaiGamer#4821", ad_in._friend_code_lbl.text())
        self.assertEqual(ad_in._btn_change_pw.text(), "Đặt mật khẩu bổ sung")
        ad_in.close()

        # Sidebar badge alert
        sb = Sidebar()
        sb.set_social_badge(3)
        self.assertEqual(sb._btn_friends._count_lbl.text(), "3")

        # DetailPanel missing exe warning
        dp = DetailPanel()
        missing_g = Game(id=1, title="Other PC Game", launch_type="exe", executable_path=str(self.tdp / "nope.exe"))
        dp.set_game(missing_g)
        self.assertFalse(dp._missing_box.isHidden())
        dp.close()

        # FriendsChatView renders snapshot
        fv = FriendsChatView(self.db)
        snap = SocialSnapshot(
            friends=[
                FriendProfile(friendship_id=1, user_id="u2", friend_code="An#9999", display_name="AnVN", effective_status="online", current_game="VALORANT", unread_count=2),
            ],
            incoming_requests=[
                FriendRequest(friendship_id=2, user_id="u3", friend_code="Minh#1234", display_name="Minh", direction="incoming"),
            ],
            total_unread=2,
            total_badge=3,
        )
        fv.apply_snapshot(snap)
        self.assertEqual(fv._btn_tab_friends.text(), "Bạn bè (1)")
        self.assertEqual(fv._btn_tab_requests.text(), "Lời mời (1)")
        fv.close()

        # Busy mode suppresses social tray notifications
        win = MainWindow(self.db)
        self.db.set_setting("account_presence_mode", "online")
        self.db.set_setting("social_notifications_enabled", True)
        self.assertTrue(win._should_notify_social("u2"))
        self.db.set_setting("account_presence_mode", "busy")
        self.assertFalse(win._should_notify_social("u2"))
        self.db.set_setting("account_presence_mode", "online")
        self.db.set_setting("social_notifications_enabled", False)
        self.assertFalse(win._should_notify_social("u2"))
        win._force_quit = True
        win._cleanup_resources()


if __name__ == "__main__":
    unittest.main()
