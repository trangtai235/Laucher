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

from nexus.config import SUPABASE_DEFAULT_PUBLISHABLE_KEY, SUPABASE_DEFAULT_URL
from nexus.database import GameDatabase
from nexus.supabase_sync import (
    SUPABASE_SCHEMA_SQL,
    SUPABASE_TABLES,
    SupabaseSession,
    SupabaseSyncClient,
    load_session_from_db,
    normalize_supabase_url,
    save_session_to_db,
)
from nexus.ui.dialogs.settings_dialog import SettingsDialog


def _fake_resp(status: int, json_data=None, text: str = ""):
    r = MagicMock()
    r.status_code = status
    r.text = text or ("" if json_data is None else str(json_data))
    r.json.return_value = json_data if json_data is not None else {}
    return r


class TestV011Supabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tdp = Path(self._tmp.name)
        self.db = GameDatabase(self.tdp / "sb.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_schema_sql_follows_rls_and_security_best_practices(self):
        sql_file = Path(__file__).resolve().parent.parent / "supabase" / "schema.sql"
        self.assertTrue(sql_file.is_file())
        file_sql = sql_file.read_text(encoding="utf-8")
        self.assertEqual(file_sql.strip(), SUPABASE_SCHEMA_SQL.strip())

        low = file_sql.lower()
        for tbl in SUPABASE_TABLES:
            self.assertIn(f"create table if not exists public.{tbl}", low)
            self.assertIn(f"alter table public.{tbl} enable row level security", low)
            self.assertIn(f"alter table public.{tbl} force row level security", low)
        self.assertIn("to authenticated", low)
        self.assertIn("(select auth.uid()) = id", low)
        self.assertIn("(select auth.uid()) = user_id", low)
        self.assertIn("with check", low)
        self.assertIn("security invoker", low)
        self.assertIn("set search_path = ''", low)
        self.assertIn("revoke all on table public.profiles, public.user_folders, public.user_games, public.user_play_sessions, public.user_launchers, public.user_devices, public.game_artwork_catalog from anon, public", low)
        self.assertIn("grant select, insert, update, delete on table public.profiles, public.user_folders, public.user_games, public.user_play_sessions, public.user_launchers, public.user_devices, public.game_artwork_catalog to authenticated", low)
        self.assertIn("('nexus-media', 'nexus-media', false", low)
        self.assertIn("('nexus-saves', 'nexus-saves', false", low)
        self.assertIn("(storage.foldername(name))[1] = (select auth.uid()::text)", low)
        self.assertNotIn("auth.role()", low)
        self.assertNotIn("security definer", low)

    def test_export_payload_strips_sensitive_supabase_secrets(self):
        self.db.set_setting("supabase_url", "https://demo.supabase.co")
        self.db.set_setting("supabase_key", "sb_publishable_secret_test")
        self.db.set_setting("supabase_access_token", "jwt-access-123")
        self.db.set_setting("supabase_refresh_token", "refresh-456")
        self.db.set_setting("supabase_expires_at", 9999999999)
        self.db.set_setting("theme_name", "obsidian_gold")

        payload = self.db.export_payload_dict()
        settings = payload["settings"]
        self.assertEqual(settings["theme_name"], "obsidian_gold")
        self.assertNotIn("supabase_url", settings)
        self.assertNotIn("supabase_key", settings)
        self.assertNotIn("supabase_access_token", settings)
        self.assertNotIn("supabase_refresh_token", settings)
        self.assertNotIn("supabase_expires_at", settings)

    def test_default_config_and_secret_key_guard(self):
        default_client = SupabaseSyncClient()
        self.assertEqual(default_client.url, normalize_supabase_url(SUPABASE_DEFAULT_URL))
        self.assertEqual(default_client.publishable_key, SUPABASE_DEFAULT_PUBLISHABLE_KEY)
        self.assertFalse(default_client.publishable_key.startswith("sb_secret_"))

        bad_client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_secret_should_be_blocked")
        ok, msg, _ = bad_client.test_connection()
        self.assertFalse(ok)
        self.assertIn("Publishable Key", msg)

    @patch("nexus.supabase_sync.requests.get")
    def test_connection_tables_missing_vs_ready(self, mock_get):
        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        mock_get.side_effect = [
            _fake_resp(200, {"external": {"email": True}}),
            _fake_resp(404, {"code": "PGRST205"}, text='{"code":"PGRST205"}'),
        ]
        ok, _, info = client.test_connection()
        self.assertFalse(ok)
        self.assertFalse(info["tables_ready"])

        mock_get.side_effect = [
            _fake_resp(200, {"external": {"email": True}}),
            _fake_resp(401, {"message": "JWT required"}),
        ]
        ok2, _, info2 = client.test_connection()
        self.assertTrue(ok2)
        self.assertTrue(info2["tables_ready"])

    @patch("nexus.supabase_sync.requests.post")
    def test_auth_signup_signin_and_refresh(self, mock_post):
        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        # Email confirm required
        mock_post.return_value = _fake_resp(200, {"id": "u1", "email": "a@b.com"})
        ok, msg, sess = client.sign_up("a@b.com", "123456", display_name="GamerA")
        self.assertTrue(ok)
        self.assertIsNone(sess)
        self.assertIn("xác nhận", msg.lower())

        # Sign in returns tokens
        mock_post.return_value = _fake_resp(
            200,
            {
                "access_token": "tok_a",
                "refresh_token": "ref_a",
                "expires_in": 3600,
                "user": {"id": "uid-1", "email": "gamer@test.com"},
            },
        )
        ok2, _, sess2 = client.sign_in("gamer@test.com", "123456")
        self.assertTrue(ok2)
        self.assertEqual(sess2.user_id, "uid-1")
        save_session_to_db(self.db, sess2)
        loaded = load_session_from_db(self.db)
        self.assertEqual(loaded.email, "gamer@test.com")

        # Expired token auto-refreshes
        save_session_to_db(
            self.db,
            SupabaseSession(
                access_token="old_tok",
                refresh_token="ref_a",
                expires_at=int(time.time()) - 10,
                user_id="uid-1",
                email="gamer@test.com",
            ),
        )
        mock_post.return_value = _fake_resp(
            200,
            {
                "access_token": "new_tok",
                "refresh_token": "ref_b",
                "expires_in": 3600,
                "user": {"id": "uid-1", "email": "gamer@test.com"},
            },
        )
        ok3, _, refreshed = client.ensure_valid_session(self.db)
        self.assertTrue(ok3)
        self.assertEqual(refreshed.access_token, "new_tok")
        self.assertEqual(load_session_from_db(self.db).refresh_token, "ref_b")

    def test_settings_dialog_removed_dev_supabase_inputs(self):
        dlg = SettingsDialog(self.db, initial_tab=2)
        dlg.show()
        self.assertFalse(hasattr(dlg, "sb_url_edit"))
        self.assertFalse(hasattr(dlg, "sb_key_edit"))
        self.assertFalse(hasattr(dlg, "sb_email_edit"))
        self.assertTrue(hasattr(dlg, "_btn_manage_account"))
        dlg.close()


if __name__ == "__main__":
    unittest.main()
