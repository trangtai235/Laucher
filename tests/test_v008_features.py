import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXUS_NO_AUTO_FETCH", "1")
os.environ.setdefault("NEXUS_NO_HOTKEY", "1")
os.environ.setdefault("NEXUS_NO_GAMEPAD", "1")

from PIL import Image
from PyQt5.QtWidgets import QApplication

from nexus.artwork_fetcher import is_relevant_artwork_match, should_auto_fetch_title
from nexus.database import GameDatabase
from nexus.discord_rpc import build_activity_payload, decode_ipc_frame, encode_ipc_frame
from nexus.game_mode import GameModeController, parse_exe_name_list
from nexus.gamepad import (
    XINPUT_GAMEPAD_A,
    XINPUT_GAMEPAD_B,
    XINPUT_GAMEPAD_DPAD_RIGHT,
    XINPUT_GAMEPAD_LEFT_SHOULDER,
    XINPUT_GAMEPAD_Y,
    decode_xinput_buttons,
)
from nexus.models import Game
from nexus.save_backup import backup_game_save, list_game_save_backups, restore_game_save
from nexus.ui.dialogs.artwork_dialog import ArtworkDialog
from nexus.ui.dialogs.media_saves_dialog import GameExtrasDialog
from nexus.ui.dialogs.theme_dialog import ThemeCustomizerDialog
from nexus.ui.main_window import MainWindow
from nexus.ui.widgets.continue_banner import ContinuePlayingBanner
from nexus.ui.widgets.virtual_game_grid import VirtualGameGridView


class TestV008Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = GameDatabase(Path(self._tmp.name) / "v008.db")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_artwork_accuracy_and_icon_reset_button(self):
        self.assertFalse(should_auto_fetch_title("GOVN RobRun Setup"))
        self.assertFalse(should_auto_fetch_title("Rockstar Games Launcher"))
        self.assertFalse(should_auto_fetch_title("Spacewar"))
        self.assertTrue(should_auto_fetch_title("Grand Theft Auto V Legacy"))
        self.assertTrue(should_auto_fetch_title("Liên Minh Huyền Thoại"))

        self.assertTrue(is_relevant_artwork_match("Grand Theft Auto V", "Grand Theft Auto V"))
        self.assertTrue(is_relevant_artwork_match("Teamfight Tactics", "Teamfight Tactics"))
        self.assertFalse(is_relevant_artwork_match("Rockstar Games Launcher", "PlayStation"))
        self.assertFalse(is_relevant_artwork_match("GOVN RobRun", "FiveM"))

        dlg = ArtworkDialog(initial_query="", has_exe_icon=True)
        dlg._choose_exe_icon()
        self.assertTrue(dlg.use_exe_icon)
        dlg.close()

    def test_save_backup_rotate_cloud_mirror_and_zipslip_guard(self):
        root = Path(self._tmp.name)
        save_dir = root / "saves"
        save_dir.mkdir()
        (save_dir / "slot1.dat").write_bytes(b"PROGRESS_V1")
        bak_root = root / "backups"
        cloud_dir = root / "cloud"
        cloud_dir.mkdir()

        g = self.db.add_game(
            Game(title="GTA V", executable_path=r"C:\gta5.exe", save_dir=str(save_dir))
        )
        # Create 6 backups -> retains only 5
        last_zip = None
        for i in range(6):
            (save_dir / "slot1.dat").write_bytes(f"PROGRESS_{i}".encode())
            ok, msg, zp = backup_game_save(g, backups_root=bak_root, max_backups=5, cloud_sync_dir=cloud_dir)
            self.assertTrue(ok, msg)
            last_zip = zp

        listed = list_game_save_backups(g.id, backups_root=bak_root)
        self.assertEqual(len(listed), 5)
        self.assertTrue((cloud_dir / "NexusGameLauncher" / "save_backups" / f"game_{g.id}").is_dir())

        # Restore into fresh dir
        restore_dir = root / "restored"
        ok_r, _ = restore_game_save(last_zip, restore_dir)
        self.assertTrue(ok_r)
        self.assertEqual((restore_dir / "slot1.dat").read_bytes(), b"PROGRESS_5")

        # Zip-slip malicious archive must be blocked
        evil_zip = root / "evil.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zf.writestr("../escape.txt", "evil")
        ok_bad, msg_bad = restore_game_save(evil_zip, restore_dir)
        self.assertFalse(ok_bad)
        self.assertIn("chặn", msg_bad.lower())
        self.assertFalse((root / "escape.txt").exists())

    def test_gamepad_decode_and_grid_navigation(self):
        st = decode_xinput_buttons(
            XINPUT_GAMEPAD_DPAD_RIGHT | XINPUT_GAMEPAD_A | XINPUT_GAMEPAD_B | XINPUT_GAMEPAD_Y | XINPUT_GAMEPAD_LEFT_SHOULDER,
            0,
            -20000,
        )
        self.assertEqual(st["dx"], 1)
        self.assertEqual(st["dy"], 1)
        self.assertTrue(st["a"] and st["b"] and st["y"] and st["lb"])
        self.assertFalse(st["rb"])

        # Within deadzone -> 0
        dz = decode_xinput_buttons(0, 5000, -5000)
        self.assertEqual((dz["dx"], dz["dy"]), (0, 0))

        g1 = self.db.add_game(Game(title="G1", executable_path=r"C:\1.exe"))
        g2 = self.db.add_game(Game(title="G2", executable_path=r"C:\2.exe"))
        grid = VirtualGameGridView()
        grid.resize(800, 500)
        grid.set_games([g1, g2])
        self.assertEqual(grid.move_selection_by(1, 0), g1.id)
        self.assertEqual(grid.move_selection_by(1, 0), g2.id)
        grid.close()

    def test_discord_rpc_framing_and_payload(self):
        payload = build_activity_payload("FiveM", 1700000000, pid=4242)
        self.assertEqual(payload["args"]["pid"], 4242)
        self.assertIn("FiveM", payload["args"]["activity"]["details"])
        frame = encode_ipc_frame(1, payload)
        op, decoded = decode_ipc_frame(frame)
        self.assertEqual(op, 1)
        self.assertEqual(decoded["args"]["activity"]["state"], "Nexus Game Launcher")

    def test_background_app_throttler_and_restore(self):
        self.assertEqual(parse_exe_name_list("chrome, Edge.exe; firefox.exe"), ["chrome.exe", "edge.exe", "firefox.exe"])
        fake_proc = MagicMock()
        fake_proc.info = {"pid": 77777, "name": "chrome.exe"}
        fake_proc.nice.return_value = 32  # NORMAL_PRIORITY_CLASS
        ctrl = GameModeController()
        with patch("nexus.game_mode.psutil.process_iter", return_value=[fake_proc]), patch(
            "nexus.game_mode.psutil.Process", return_value=fake_proc
        ):
            n = ctrl.throttle_background_apps(["chrome.exe"])
            self.assertEqual(n, 1)
            r = ctrl.restore_throttled_apps()
            self.assertEqual(r, 1)

    def test_ui_components_and_smart_filters_offline(self):
        root = Path(self._tmp.name)
        wp = root / "wp.png"
        Image.new("RGB", (640, 360), (60, 20, 120)).save(wp, "PNG")
        shots = root / "shots"
        shots.mkdir()
        Image.new("RGB", (320, 180), (20, 150, 200)).save(shots / "s1.png", "PNG")

        g1 = self.db.add_game(
            Game(title="GTA V", executable_path=r"C:\g1.exe", rating=5, completion_status="playing", screenshots_dir=str(shots))
        )
        g2 = self.db.add_game(
            Game(title="Other", executable_path=r"C:\g2.exe", rating=2, completion_status="completed")
        )

        # Continue Banner
        cb = ContinuePlayingBanner()
        cb.set_game(g1, is_recent=True)
        self.assertEqual(cb._title_lbl.text(), "GTA V")
        cb.close()

        # GameExtrasDialog
        ex = GameExtrasDialog(self.db, g1)
        ex.close()

        # ThemeCustomizerDialog wallpaper results
        td = ThemeCustomizerDialog(initial_wallpaper=str(wp), initial_dim=65, initial_blur=6)
        td._on_save()
        self.assertEqual(td.result_wallpaper_path, str(wp))
        self.assertEqual(td.result_wallpaper_dim, 65)
        self.assertEqual(td.result_wallpaper_blur, 6)
        td.close()

        # MainWindow wallpaper + smart filters + fullscreen toggle
        self.db.set_setting("wallpaper_path", str(wp))
        win = MainWindow(self.db)
        try:
            win._refresh_wallpaper()
            win._on_smart_filter_clicked("top_rated")
            self.assertEqual([g.id for g in win._filtered_games], [g1.id])
            win._on_smart_filter_clicked("completed")
            self.assertEqual([g.id for g in win._filtered_games], [g2.id])
            win._on_smart_filter_clicked("unassigned")
            self.assertEqual(len(win._filtered_games), 2)
            win._on_smart_filter_clicked("all")
            self.assertEqual(len(win._filtered_games), 2)
        finally:
            win._force_quit = True
            win._cleanup_resources()


if __name__ == "__main__":
    unittest.main()
