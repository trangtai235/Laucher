import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["NEXUS_NO_AUTO_FETCH"] = "1"
os.environ["NEXUS_NO_HOTKEY"] = "1"
os.environ["NEXUS_NO_GAMEPAD"] = "1"

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPixmapCache
from PyQt5.QtWidgets import QApplication

from nexus.achievements import evaluate_achievements, render_wrapped_card_png
from nexus.companion_apps import (
    companion_dedup_key,
    discover_installed_companions,
    is_overwolf_subapp_args,
    resolve_companion_file,
    suggest_companions_for_game,
)
from nexus.database import GameDatabase
from nexus.deals_radar import parse_epic_free_games_payload
from nexus.game_mode import trim_process_memory
from nexus.hotkey import GlobalHotkeyManager
from nexus.launcher import _launch_companion_apps
from nexus.models import (
    DiscoveredGame,
    DiscoveredLauncher,
    FilterState,
    Game,
    GameFolder,
    GameLauncherApp,
    PlaySession,
    SystemStats,
)
from nexus.pixmap_cache import PixmapCache
from nexus.social_sync import FriendProfile, SocialSyncClient
from nexus.storage_manager import (
    clean_cache_targets,
    find_stale_games,
    get_disk_partitions_usage,
    scan_reclaimable_caches,
)
from nexus.supabase_sync import SupabaseSession, SupabaseSyncClient
from nexus.telemetry import SessionTelemetrySampler
from nexus.ui.dialogs.big_picture import BigPictureWindow
from nexus.ui.dialogs.friend_profile_dialog import FriendProfileDialog
from nexus.ui.dialogs.random_dialog import RandomPickerDialog
from nexus.ui.dialogs.settings_dialog import SettingsDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.widgets.detail_panel import DetailPanel
from nexus.ui.widgets.friends_chat_view import FriendsChatView
from nexus.ui.widgets.media_view import MediaView
from nexus.ui.widgets.storage_view import StorageView

_APP = QApplication.instance() or QApplication([])


def _fake_resp(status: int, json_data=None, content: bytes = b""):
    r = MagicMock()
    r.status_code = status
    if json_data is not None:
        import json

        r.text = json.dumps(json_data)
        r.json.return_value = json_data
    else:
        r.text = ""
        r.json.return_value = None
    r.content = content
    return r


class _FakeSessionDB(GameDatabase):
    def __init__(self, path: Path):
        super().__init__(path)
        self._sess = SupabaseSession(
            user_id="user-1",
            email="u@test.com",
            access_token="tok-123",
            refresh_token="ref-123",
            expires_at=9999999999,
        )


class TestV050UltraSlimAndCore(unittest.TestCase):
    def test_cold_imports_exclude_heavy_modules(self):
        code = (
            "import sys, os; os.environ['QT_QPA_PLATFORM']='offscreen'; "
            "import nexus.ui.main_window; "
            "bad = [m for m in ('PIL', 'requests', 'urllib3', 'PyQt5.QtNetwork') if m in sys.modules]; "
            "print(','.join(bad))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=str(Path(__file__).resolve().parent.parent),
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "", f"Unexpected eager imports: {proc.stdout.strip()}")

    def test_models_use_slots(self):
        for cls in (
            Game,
            DiscoveredGame,
            PlaySession,
            GameFolder,
            FilterState,
            SystemStats,
            GameLauncherApp,
            DiscoveredLauncher,
        ):
            self.assertTrue(hasattr(cls, "__slots__"), f"{cls.__name__} missing slots=True")

    def test_pixmap_cache_qimagereader_and_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "cov.jpg"
            qimg = QImage(300, 450, QImage.Format_RGB888)
            qimg.fill(Qt.cyan)
            self.assertTrue(qimg.save(str(img_path), "JPG", 90))
            cache = PixmapCache(max_bytes=4 * 1024 * 1024)
            cache.configure(low_ram=True)
            self.assertLessEqual(QPixmapCache.cacheLimit(), 1024)
            pm = cache.get_sync(str(img_path), 160, 240)
            self.assertIsNotNone(pm)
            self.assertEqual(cache.stats()["bytes"], pm.width() * pm.height() * 3)
            trim_process_memory()


class TestV050CompanionApps(unittest.TestCase):
    def test_overwolf_subapp_detection_and_dedup(self):
        a = {"path": r"C:\Overwolf\OverwolfLauncher.exe", "args": "-launchapp meta123"}
        b = {"path": r"C:\Overwolf\OverwolfLauncher.exe", "args": "-launchapp blitz999"}
        self.assertTrue(is_overwolf_subapp_args(a["args"]))
        self.assertFalse(is_overwolf_subapp_args(""))
        self.assertNotEqual(companion_dedup_key(a), companion_dedup_key(b))

    def test_resolve_and_suggest_metatft_for_tft(self):
        with tempfile.TemporaryDirectory() as tmp:
            ow_exe = Path(tmp) / "OverwolfLauncher.exe"
            ow_exe.write_bytes(b"MZ")
            lnk = Path(tmp) / "MetaTFT.lnk"
            lnk.write_bytes(b"LNK")

            fake_lnk_map = {
                str(lnk): {
                    "target": str(ow_exe),
                    "arguments": "-launchapp metatft-id",
                    "working_dir": tmp,
                }
            }
            with patch("nexus.companion_apps.resolve_lnk_batch", return_value=fake_lnk_map):
                ent = resolve_companion_file(str(lnk))
                self.assertIsNotNone(ent)
                self.assertEqual(ent["path"], str(ow_exe))
                self.assertEqual(ent["args"], "-launchapp metatft-id")

                found = discover_installed_companions(existing_launchers=[], extra_dirs=[Path(tmp)])
                self.assertTrue(any(d["name"] == "MetaTFT" for d in found))

                tft = Game(id=5, title="Đấu Trường Chân Lý", external_id="teamfighttactics.live")
                sug = suggest_companions_for_game(tft, found)
                self.assertTrue(any(d["name"] == "MetaTFT" for d in sug))

                tft_attached = Game(
                    id=5,
                    title="Đấu Trường Chân Lý",
                    external_id="teamfighttactics.live",
                    companion_apps=[ent],
                )
                sug_after = suggest_companions_for_game(tft_attached, found)
                self.assertFalse(any(d["name"] == "MetaTFT" for d in sug_after))

    def test_launcher_does_not_skip_overwolf_subapp(self):
        with tempfile.TemporaryDirectory() as tmp:
            ow_exe = Path(tmp) / "OverwolfLauncher.exe"
            ow_exe.write_bytes(b"MZ")
            apps = [
                {"name": "MetaTFT", "path": str(ow_exe), "args": "-launchapp metatft-id", "auto_close": False}
            ]
            with patch("nexus.launcher._is_exe_running", return_value=True), patch(
                "nexus.launcher.subprocess.Popen"
            ) as mock_popen:
                mock_popen.return_value = MagicMock(pid=9999)
                spawned = _launch_companion_apps(apps)
                mock_popen.assert_called_once()
                args_called = mock_popen.call_args[0][0]
                self.assertIn("-launchapp", args_called)
                self.assertEqual(spawned, [(9999, False)])


class TestV050BackendModules(unittest.TestCase):
    def test_telemetry_sampler_and_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GameDatabase(Path(tmp) / "t.db")
            try:
                g = db.add_game(Game(title="Valorant", platform="riot"))
                db.record_play_session(g.id, "2026-12-30T10:00:00", "2026-12-30T10:15:00", 900)
                sampler = SessionTelemetrySampler(sample_interval_s=2.0)
                self.assertTrue(sampler.maybe_sample(now_mono=10.0))
                summary = sampler.finalize()
                self.assertGreaterEqual(summary["samples"], 1)
                db.record_session_telemetry(
                    g.id,
                    "2026-12-30T10:00:00",
                    900,
                    avg_cpu=summary["avg_cpu"],
                    peak_cpu=summary["peak_cpu"],
                    peak_ram_pct=summary["peak_ram_pct"],
                    battery_start=summary["battery_start"],
                    battery_end=summary["battery_end"],
                    battery_drain=summary["battery_drain"],
                )
                rows = db.get_game_telemetry_summary(limit=5)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["title"], "Valorant")
                avgs = db.get_average_session_seconds_by_game()
                self.assertEqual(avgs.get(g.id), 900)
            finally:
                db.close()

    def test_achievements_and_wrapped_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GameDatabase(Path(tmp) / "a.db")
            try:
                for i in range(6):
                    db.add_game(
                        Game(
                            title=f"Game {i}",
                            total_playtime_seconds=7200 if i < 2 else 0,
                            play_count=2 if i < 2 else 0,
                            completion_status="completed" if i == 0 else "none",
                            rating=5 if i < 3 else 0,
                        )
                    )
                games = db.list_games(include_hidden=False)
                sessions = [{"started_at": "2026-12-30T01:30:00", "duration_seconds": 1800}]
                achs = evaluate_achievements(games, sessions, friends_count=2)
                keys = {a["key"] for a in achs if a["unlocked"]}
                self.assertTrue(
                    {"first_play", "collector_5", "finisher_1", "night_owl", "social_1", "critic_3"}.issubset(keys)
                )
                out_png = Path(tmp) / "wrapped.png"
                render_wrapped_card_png(db, out_png, friends_count=2)
                self.assertTrue(out_png.is_file())
                qimg = QImage(str(out_png))
                self.assertEqual(qimg.width(), 900)
                self.assertEqual(qimg.height(), 520)
            finally:
                db.close()

    def test_storage_manager_orphan_scan_and_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GameDatabase(Path(tmp) / "s.db")
            covers = Path(tmp) / "covers"
            covers.mkdir()
            kept = covers / "kept.png"
            orphan = covers / "orphan.png"
            kept.write_bytes(b"123456")
            orphan.write_bytes(b"abcdefghi")
            old_iso = (datetime.now() - timedelta(days=90)).isoformat()
            try:
                db.add_game(
                    Game(title="OldGame", cover_path=str(kept), last_played_at=old_iso, install_size_bytes=5000)
                )
                self.assertTrue(len(get_disk_partitions_usage()) >= 1)
                stale = find_stale_games(db.list_games(), days=60)
                self.assertEqual(len(stale), 1)
                with patch("nexus.storage_manager.COVERS_DIR", covers), patch(
                    "nexus.storage_manager.HEROES_DIR", Path(tmp) / "empty_h"
                ), patch("nexus.storage_manager.ICONS_DIR", Path(tmp) / "empty_i"), patch.dict(
                    os.environ, {"LOCALAPPDATA": ""}, clear=False
                ):
                    targets = scan_reclaimable_caches(db)
                    self.assertEqual(len(targets), 1)
                    self.assertEqual(targets[0]["count"], 1)
                    deleted, freed = clean_cache_targets(targets)
                    self.assertEqual(deleted, 1)
                    self.assertEqual(freed, 9)
                    self.assertTrue(kept.is_file())
                    self.assertFalse(orphan.exists())
            finally:
                db.close()

    def test_epic_free_games_parser(self):
        payload = {
            "data": {
                "Catalog": {
                    "searchStore": {
                        "elements": [
                            {
                                "title": "Free Hit",
                                "productSlug": "free-hit",
                                "promotions": {
                                    "promotionalOffers": [
                                        {
                                            "promotionalOffers": [
                                                {
                                                    "discountSetting": {"discountPercentage": 0},
                                                    "endDate": "2027-01-01T16:00:00Z",
                                                }
                                            ]
                                        }
                                    ]
                                },
                            },
                            {
                                "title": "Paid Game",
                                "productSlug": "paid-game",
                                "promotions": {
                                    "promotionalOffers": [
                                        {"promotionalOffers": [{"discountSetting": {"discountPercentage": 50}}]}
                                    ]
                                },
                            },
                        ]
                    }
                }
            }
        }
        items = parse_epic_free_games_payload(payload)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Free Hit")
        self.assertIn("store.epicgames.com/en-US/p/free-hit", items[0]["url"])


class TestV050SocialSquadsAndImages(unittest.TestCase):
    def _make_client(self, db):
        sb = SupabaseSyncClient()
        sb.ensure_valid_session = MagicMock(return_value=(True, "", db._sess))
        return SocialSyncClient(supabase_client=sb), sb

    def test_prepare_chat_image_and_send(self):
        from nexus.social_sync import prepare_chat_image_bytes

        with tempfile.TemporaryDirectory() as tmp:
            big = Path(tmp) / "shot.png"
            qimg = QImage(1600, 900, QImage.Format_RGB888)
            qimg.fill(Qt.darkBlue)
            qimg.save(str(big), "PNG")
            jpg = prepare_chat_image_bytes(big)
            self.assertGreater(len(jpg), 100)
            self.assertLessEqual(len(jpg), 95 * 1024)

            db = _FakeSessionDB(Path(tmp) / "soc.db")
            try:
                client, sb = self._make_client(db)
                sb._http_call = MagicMock(
                    side_effect=[
                        _fake_resp(200, {}),
                        _fake_resp(
                            201,
                            [
                                {
                                    "id": 77,
                                    "sender_id": "user-1",
                                    "recipient_id": "peer-2",
                                    "body": "[Ảnh chụp]",
                                    "msg_type": "image",
                                    "meta": {"image_path": "user-1/chat/1.jpg"},
                                    "created_at": "2026-12-30T10:00:00Z",
                                }
                            ],
                        ),
                    ]
                )
                ok, _, dm = client.send_image_message(db, "peer-2", big)
                self.assertTrue(ok)
                self.assertEqual(dm.msg_type, "image")
            finally:
                db.close()

    def test_squads_crud(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = _FakeSessionDB(Path(tmp) / "sq.db")
            try:
                client, sb = self._make_client(db)
                sb._http_call = MagicMock(
                    side_effect=[
                        _fake_resp(201, [{"id": 11, "name": "Hội TFT", "invite_code": "SQ-ABC123"}]),
                        _fake_resp(201, {}),
                        _fake_resp(200, [{"id": 11, "name": "Hội TFT", "invite_code": "SQ-ABC123", "owner_id": "user-1"}]),
                        _fake_resp(201, {}),
                        _fake_resp(200, [{"squad_id": 11}]),
                        _fake_resp(200, [{"id": 11, "name": "Hội TFT", "invite_code": "SQ-ABC123", "owner_id": "user-1"}]),
                        _fake_resp(200, [{"id": 9, "squad_id": 11, "sender_id": "u2", "body": "Vào phòng!", "created_at": "2026-12-30T12:00:00Z"}]),
                        _fake_resp(200, [{"user_id": "u2", "display_name": "Nam"}]),
                        _fake_resp(201, [{"id": 10, "squad_id": 11, "sender_id": "user-1", "body": "Ok!", "created_at": "2026-12-30T12:01:00Z"}]),
                        _fake_resp(204, None),
                    ]
                )
                ok, _, sq = client.create_squad(db, "Hội TFT")
                self.assertTrue(ok)
                self.assertEqual(sq.invite_code, "SQ-ABC123")
                ok2, _, sq2 = client.join_squad_by_code(db, "SQ-ABC123")
                self.assertTrue(ok2)
                self.assertEqual(sq2.id, 11)
                ok3, _, lst = client.list_my_squads(db)
                self.assertTrue(ok3)
                self.assertEqual(len(lst), 1)
                ok4, _, msgs = client.fetch_squad_messages(db, 11)
                self.assertTrue(ok4)
                self.assertEqual(msgs[0].sender_name, "Nam")
                ok5, _, sm = client.send_squad_message(db, 11, "Ok!")
                self.assertTrue(ok5)
                self.assertEqual(sm.body, "Ok!")
                ok6, _ = client.leave_squad(db, 11)
                self.assertTrue(ok6)
            finally:
                db.close()


class TestV050UISmoke(unittest.TestCase):
    def test_mainwindow_lazy_views_and_hibernate(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GameDatabase(Path(tmp) / "mw.db")
            db.add_game(Game(title="Đấu Trường Chân Lý", platform="riot"))
            win = MainWindow(db)
            try:
                self.assertIsNone(win._list_view)
                self.assertIsNone(win._stats_view)
                self.assertIsNone(win._friends_view)
                self.assertIsNone(win._media_view)
                self.assertIsNone(win._storage_view)

                # Lazy creation
                _ = win.list_view
                self.assertIsNotNone(win._list_view)

                win._on_sidebar_filter("collection", "media")
                self.assertEqual(win._stack.currentIndex(), 6)
                self.assertIsNotNone(win._media_view)

                win._on_sidebar_filter("collection", "storage")
                self.assertEqual(win._stack.currentIndex(), 7)
                self.assertIsNotNone(win._storage_view)

                # Switch back to all and hibernate -> unloads secondary lazy views
                win._on_sidebar_filter("collection", "all")
                win.hibernate_memory()
                self.assertIsNone(win._list_view)
                self.assertIsNone(win._media_view)
                self.assertIsNone(win._storage_view)
            finally:
                win._cleanup_resources()

    def test_new_widgets_and_dialogs_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GameDatabase(Path(tmp) / "ui.db")
            try:
                g = db.add_game(
                    Game(
                        title="Đấu Trường Chân Lý",
                        platform="riot",
                        companion_apps=[{"name": "MetaTFT", "path": "C:/ow.exe", "args": "-launchapp x"}],
                    )
                )
                dp = DetailPanel()
                dp.set_game(g)
                self.assertTrue(hasattr(dp, "companion_add_requested"))
                self.assertTrue(hasattr(dp, "companion_removed"))

                bp = BigPictureWindow([g], online_friends_count=2)
                bp.close()

                peer = FriendProfile(
                    friendship_id=1,
                    user_id="p1",
                    friend_code="Minh#1234",
                    display_name="Minh",
                    effective_status="online",
                    top_games=[{"title": "Đấu Trường Chân Lý", "hours": 42.5}],
                    badges=["first_play", "collector_5"],
                )
                fpd = FriendProfileDialog(peer, [g])
                fpd.close()

                sv = StorageView(db)
                mv = MediaView(db)
                fv = FriendsChatView(db)
                fv._switch_left_tab("squads")
                self.assertEqual(fv._left_tab, "squads")

                rp = RandomPickerDialog(
                    [g],
                    avg_session_by_game={g.id: 900},
                    online_friend_games={"Đấu Trường Chân Lý"},
                )
                self.assertIsNotNone(rp)

                sd = SettingsDialog(db)
                self.assertTrue(hasattr(sd, "chk_free_radar"))
                self.assertTrue(hasattr(sd, "chk_play_hibernate"))
                self.assertTrue(hasattr(sd, "ss_hotkey_combo"))

                hk = GlobalHotkeyManager()
                ok, _ = hk.register_screenshot("none")
                self.assertTrue(ok)
                hk.cleanup()
                sv.close()
                mv.close()
                fv.close()
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
