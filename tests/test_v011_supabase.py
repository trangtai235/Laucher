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
    SUPABASE_SCHEMA_SQL,
    SupabaseSession,
    SupabaseSyncClient,
    extract_project_ref,
    get_sql_editor_url,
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
        self.assertIn("enable row level security", low)
        self.assertIn("force row level security", low)
        self.assertIn("to authenticated", low)
        self.assertIn("(select auth.uid()) = user_id", low)
        self.assertIn("with check", low)
        self.assertIn("security invoker", low)
        self.assertIn("set search_path = ''", low)
        self.assertIn("revoke all on table public.nexus_user_libraries from anon, public", low)
        self.assertIn("grant select, insert, update, delete on table public.nexus_user_libraries to authenticated", low)
        self.assertNotIn("auth.role()", low)

    def test_export_payload_strips_sensitive_supabase_secrets(self):
        self.db.set_setting("supabase_key", "sb_publishable_secret_test")
        self.db.set_setting("supabase_access_token", "jwt-access-123")
        self.db.set_setting("supabase_refresh_token", "refresh-456")
        self.db.set_setting("supabase_expires_at", 9999999999)
        self.db.set_setting("theme_name", "obsidian_gold")

        payload = self.db.export_payload_dict()
        settings = payload["settings"]
        self.assertEqual(settings["theme_name"], "obsidian_gold")
        self.assertNotIn("supabase_key", settings)
        self.assertNotIn("supabase_access_token", settings)
        self.assertNotIn("supabase_refresh_token", settings)
        self.assertNotIn("supabase_expires_at", settings)

    def test_url_helpers_and_secret_key_guard(self):
        self.assertEqual(normalize_supabase_url("demo.supabase.co/"), "https://demo.supabase.co")
        self.assertEqual(extract_project_ref("https://abcd1234.supabase.co"), "abcd1234")
        self.assertEqual(
            get_sql_editor_url("https://abcd1234.supabase.co"),
            "https://supabase.com/dashboard/project/abcd1234/sql/new",
        )
        bad_client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_secret_should_be_blocked")
        ok, msg, _ = bad_client.test_connection()
        self.assertFalse(ok)
        self.assertIn("Publishable Key", msg)

    @patch("nexus.supabase_sync.requests.get")
    def test_connection_table_missing_vs_ready(self, mock_get):
        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        mock_get.side_effect = [
            _fake_resp(200, {"external": {"email": True}}),
            _fake_resp(404, {"code": "PGRST205"}, text='{"code":"PGRST205"}'),
        ]
        ok, msg, info = client.test_connection()
        self.assertTrue(ok)
        self.assertFalse(info["table_ready"])
        self.assertIn("nexus_user_libraries", msg)

        mock_get.side_effect = [
            _fake_resp(200, {"external": {"email": True}}),
            _fake_resp(401, {"message": "JWT required"}),
        ]
        ok2, _, info2 = client.test_connection()
        self.assertTrue(ok2)
        self.assertTrue(info2["table_ready"])

    @patch("nexus.supabase_sync.requests.post")
    def test_auth_signup_signin_and_refresh(self, mock_post):
        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        # Email confirm required
        mock_post.return_value = _fake_resp(200, {"id": "u1", "email": "a@b.com"})
        ok, msg, sess = client.sign_up("a@b.com", "123456")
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

    @patch("nexus.supabase_sync.requests.get")
    @patch("nexus.supabase_sync.requests.post")
    def test_push_upsert_and_pull_roundtrip(self, mock_post, mock_get):
        g = self.db.add_game(Game(title="Cyber Game", platform="steam", executable_path="C:/g.exe"))
        f = self.db.add_folder(GameFolder(name="RPG Pack", color="#A78BFA"))
        self.db.set_folder_games(f.id, [g.id])
        save_session_to_db(
            self.db,
            SupabaseSession(
                access_token="tok_ok",
                refresh_token="ref_ok",
                expires_at=int(time.time()) + 3600,
                user_id="uid-42",
                email="u@test.com",
            ),
        )

        client = SupabaseSyncClient("https://abcd1234.supabase.co", "sb_publishable_test")
        mock_post.return_value = _fake_resp(201, {})
        ok_push, msg_push = client.push_library(self.db, app_version="0.1.1")
        self.assertTrue(ok_push)
        self.assertIn("1 game", msg_push)
        sent_kwargs = mock_post.call_args.kwargs
        self.assertEqual(sent_kwargs["headers"]["Authorization"], "Bearer tok_ok")
        self.assertIn("resolution=merge-duplicates", sent_kwargs["headers"]["Prefer"])
        sent_payload = sent_kwargs["json"]["payload"]

        # Pull into a brand-new empty DB
        db2 = GameDatabase(self.tdp / "fresh.db")
        try:
            save_session_to_db(
                db2,
                SupabaseSession(
                    access_token="tok_ok",
                    refresh_token="ref_ok",
                    expires_at=int(time.time()) + 3600,
                    user_id="uid-42",
                    email="u@test.com",
                ),
            )
            mock_get.return_value = _fake_resp(200, [{"payload": sent_payload, "games_count": 1}])
            ok_pull, msg_pull = client.pull_library(db2)
            self.assertTrue(ok_pull)
            self.assertIn("1 game mới", msg_pull)
            self.assertEqual(len(db2.list_games()), 1)
            self.assertEqual(db2.list_folders()[0].name, "RPG Pack")
        finally:
            db2.close()

    def test_settings_dialog_supabase_card_smoke(self):
        dlg = SettingsDialog(self.db, initial_tab=2)
        dlg.show()
        dlg.sb_url_edit.setText("https://demo.supabase.co")
        dlg.sb_key_edit.setText("sb_publishable_demo")
        dlg._copy_supabase_sql()
        self.assertIn("SQL", dlg._sb_status_lbl.text())
        self.assertFalse(dlg._btn_sb_push.isEnabled())
        dlg.close()


if __name__ == "__main__":
    unittest.main()
