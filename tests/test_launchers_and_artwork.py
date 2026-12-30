import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt5.QtWidgets import QApplication

from nexus.artwork_fetcher import normalize_artwork_query
from nexus.database import GameDatabase
from nexus.icon_extractor import find_local_folder_art, is_valid_image_file, load_safe_pixmap
from nexus.models import GameLauncherApp
from nexus.scanners.launchers import scan_installed_launchers, scan_launchers_from_paths
from nexus.ui.theme import THEMES, get_stylesheet


class TestLaunchersAndArtwork(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def test_launcher_crud_dedup_and_backup_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            db = GameDatabase(Path(td) / "test.db")
            app = db.add_launcher(
                GameLauncherApp(
                    name="Steam",
                    category="store",
                    launch_type="exe",
                    executable_path=r"C:\Program Files (x86)\Steam\steam.exe",
                    accent_color="#38BDF8",
                    is_pinned=True,
                )
            )
            self.assertIsNotNone(app.id)
            self.assertEqual(len(db.list_launchers()), 1)
            self.assertEqual(len(db.list_launchers(pinned_only=True)), 1)

            db.record_launcher_open(app.id)
            fetched = db.get_launcher(app.id)
            self.assertEqual(fetched.launch_count, 1)
            self.assertIsNotNone(fetched.last_launched_at)

            # Duplicate check
            self.assertIsNotNone(
                db.find_duplicate_launcher(r"c:/program files (x86)/steam/steam.exe")
            )
            self.assertIsNone(
                db.find_duplicate_launcher(r"C:\Other\other.exe")
            )

            # Export / Import roundtrip
            backup = Path(td) / "backup.json"
            db.export_to_json(backup)
            db.delete_launcher(app.id)
            self.assertEqual(len(db.list_launchers()), 0)
            db.import_from_json(backup)
            restored = db.list_launchers()
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0].name, "Steam")
            self.assertEqual(restored[0].launch_count, 1)
            db.close()

    def test_scan_launchers_from_paths_and_live_smoke(self):
        with tempfile.TemporaryDirectory() as td:
            fake_exe = Path(td) / "FakeLauncher.exe"
            fake_exe.write_bytes(b"MZ" + b"\x00" * 512)
            found = scan_launchers_from_paths(
                [
                    {"name": "FakeStore", "category": "store", "executable_path": str(fake_exe), "accent_color": "#38BDF8"},
                    {"name": "MissingApp", "category": "store", "executable_path": str(Path(td) / "missing.exe")},
                    {"name": "FakeDuplicate", "category": "store", "executable_path": str(fake_exe)},
                ]
            )
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].name, "FakeStore")

        # Live machine smoke check must never raise
        live = scan_installed_launchers(db=None)
        self.assertIsInstance(live, list)

    def test_load_safe_pixmap_and_validation(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Valid PNG
            png = td_path / "ok.png"
            Image.new("RGBA", (64, 64), (56, 189, 248, 255)).save(png, "PNG")
            self.assertTrue(is_valid_image_file(str(png)))
            self.assertIsNotNone(load_safe_pixmap(str(png)))

            # Valid WebP
            webp = td_path / "ok.webp"
            Image.new("RGB", (80, 120), (16, 185, 129)).save(webp, "WEBP")
            self.assertTrue(is_valid_image_file(str(webp)))
            self.assertIsNotNone(load_safe_pixmap(str(webp)))

            # Valid ICO
            ico = td_path / "ok.ico"
            Image.new("RGBA", (64, 64), (245, 158, 11, 255)).save(ico, "ICO", sizes=[(32, 32), (64, 64)])
            self.assertTrue(is_valid_image_file(str(ico)))
            self.assertIsNotNone(load_safe_pixmap(str(ico)))

            # Corrupt bytes / 0-byte / missing
            corrupt = td_path / "bad.jpg"
            corrupt.write_bytes(b"<html>404 Not Found</html>" * 20)
            self.assertFalse(is_valid_image_file(str(corrupt)))
            self.assertIsNone(load_safe_pixmap(str(corrupt)))

            empty = td_path / "empty.png"
            empty.write_bytes(b"")
            self.assertFalse(is_valid_image_file(str(empty)))
            self.assertIsNone(load_safe_pixmap(str(empty)))

            self.assertIsNone(load_safe_pixmap(str(td_path / "nope.jpg")))

    def test_find_local_folder_art_and_uwp_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td) / "MyGame"
            gdir.mkdir()
            Image.new("RGB", (200, 300), (120, 40, 200)).save(gdir / "cover.jpg", "JPEG")
            Image.new("RGB", (400, 180), (40, 120, 200)).save(gdir / "hero.png", "PNG")
            cov, hero = find_local_folder_art(str(gdir))
            self.assertIsNotNone(cov)
            self.assertTrue(cov.endswith("cover.jpg"))
            self.assertIsNotNone(hero)
            self.assertTrue(hero.endswith("hero.png"))

            # UWP AppxManifest.xml with .scale-200 sibling
            uwp_dir = Path(td) / "UwpGame"
            assets = uwp_dir / "Assets"
            assets.mkdir(parents=True)
            Image.new("RGBA", (300, 300), (34, 197, 94, 255)).save(assets / "Square310x310Logo.scale-200.png", "PNG")
            (uwp_dir / "AppxManifest.xml").write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10">
  <Applications>
    <Application Id="App">
      <uap:VisualElements DisplayName="Demo" Square310x310Logo="Assets\\Square310x310Logo.png" />
    </Application>
  </Applications>
</Package>""",
                encoding="utf-8",
            )
            ucov, _ = find_local_folder_art(str(uwp_dir))
            self.assertIsNotNone(ucov)
            self.assertIn("Square310x310Logo.scale-200.png", ucov)

    def test_vietnamese_artwork_aliases(self):
        self.assertEqual(normalize_artwork_query("Liên Minh Huyền Thoại"), "League of Legends")
        self.assertEqual(normalize_artwork_query("Liên Minh Huyền Thoại (PBE)"), "League of Legends")
        self.assertEqual(normalize_artwork_query("Đấu Trường Chân Lý"), "Teamfight Tactics")
        self.assertEqual(normalize_artwork_query("Teamfighttactics (PBE)"), "Teamfight Tactics")
        self.assertEqual(normalize_artwork_query("Grand Theft Auto V Legacy"), "Grand Theft Auto V")
        self.assertEqual(normalize_artwork_query("GTA 5 [FitGirl Repack]"), "Grand Theft Auto V")
        self.assertEqual(normalize_artwork_query("hsr"), "Honkai: Star Rail")

    def test_wrap_two_lines_no_overflow(self):
        from PyQt5.QtGui import QFontMetrics
        from nexus.ui.widgets.game_card import _make_px_font, _wrap_two_lines

        fm = QFontMetrics(_make_px_font(13, bold=True))
        max_w = 132
        titles = [
            "Grand Theft Auto V Legacy",
            "Liên Minh Huyền Thoại",
            "Liên Minh Huyền Thoại (PBE)",
            "Đấu Trường Chân Lý (PBE)",
            "Teamfighttactics",
            "Black Myth: Wukong Digital Deluxe Edition Collector's Cut",
        ]
        for t in titles:
            lines = _wrap_two_lines(t, fm, max_w)
            self.assertGreaterEqual(len(lines), 1)
            self.assertLessEqual(len(lines), 2)
            for line in lines:
                self.assertLessEqual(fm.horizontalAdvance(line), max_w + 1, f"Overflow on '{line}' for '{t}'")

    def test_all_five_themes_generate_valid_qss(self):
        self.assertEqual(len(THEMES), 5)
        for tkey in THEMES:
            qss = get_stylesheet(tkey)
            self.assertIn("QMainWindow", qss)
            self.assertIn("#LauncherDock", qss)
            self.assertNotIn("{p[", qss)


if __name__ == "__main__":
    unittest.main()
