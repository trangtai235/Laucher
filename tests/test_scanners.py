import json
import tempfile
import unittest
from pathlib import Path

from nexus.scanners import ScannerManager
from nexus.scanners.custom_folder import pick_best_executable, scan_folder
from nexus.scanners.epic import scan_epic_from_dir
from nexus.scanners.riot import scan_riot_from_dir
from nexus.scanners.steam import parse_vdf, scan_steam_from_root


def _touch_sized(path: Path, size_kb: int = 500) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MZ" + b"\x00" * (size_kb * 1024))


class TestScanners(unittest.TestCase):
    def test_steam_vdf_and_both_librarycache_layouts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "Steam"
            sa = root / "steamapps"
            (sa / "common" / "Cyberpunk 2077").mkdir(parents=True)
            (sa / "common" / "Hades").mkdir(parents=True)
            (sa / "libraryfolders.vdf").write_text(
                f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{str(root).replace(chr(92), chr(92)*2)}"\n\t}}\n}}\n',
                encoding="utf-8",
            )
            # Legacy flat cache for 1091500
            cache = root / "appcache" / "librarycache"
            cache.mkdir(parents=True)
            (cache / "1091500_library_600x900.jpg").write_bytes(b"JPG")
            (cache / "1091500_library_hero.jpg").write_bytes(b"JPG")

            # New 2025 per-appid subfolder cache for 1145360
            sub = cache / "1145360" / "abc123"
            sub.mkdir(parents=True)
            (sub / "library_600x900.jpg").write_bytes(b"JPG")
            (sub / "library_hero.jpg").write_bytes(b"JPG")

            (sa / "appmanifest_1091500.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"1091500"\n\t"name"\t\t"Cyberpunk 2077"\n\t"installdir"\t\t"Cyberpunk 2077"\n}\n',
                encoding="utf-8",
            )
            (sa / "appmanifest_1145360.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"1145360"\n\t"name"\t\t"Hades"\n\t"installdir"\t\t"Hades"\n}\n',
                encoding="utf-8",
            )
            # Redistributable & Spacewar (480) must be skipped
            (sa / "appmanifest_228980.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"228980"\n\t"name"\t\t"Steamworks Common Redistributables"\n\t"installdir"\t\t"Steamworks Shared"\n}\n',
                encoding="utf-8",
            )
            (sa / "appmanifest_480.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"480"\n\t"name"\t\t"Spacewar"\n\t"installdir"\t\t"Spacewar"\n}\n',
                encoding="utf-8",
            )

            parsed = parse_vdf((sa / "appmanifest_1091500.acf").read_text(encoding="utf-8"))
            self.assertEqual(parsed["AppState"]["appid"], "1091500")

            games = scan_steam_from_root(root)
            self.assertEqual(len(games), 2)
            by_id = {g.external_id: g for g in games}
            self.assertTrue(by_id["1091500"].cover_path.endswith("1091500_library_600x900.jpg"))
            self.assertTrue(by_id["1145360"].cover_path.endswith("library_600x900.jpg"))
            self.assertTrue(by_id["1145360"].hero_path.endswith("library_hero.jpg"))

    def test_epic_manifest_scanner(self):
        with tempfile.TemporaryDirectory() as td:
            manifests = Path(td) / "Manifests"
            manifests.mkdir()
            inst = Path(td) / "AlanWake2"
            _touch_sized(inst / "AlanWake2.exe", 600)

            (manifests / "aw2.item").write_text(
                json.dumps(
                    {
                        "AppName": "AW2",
                        "MainGameAppName": "AW2",
                        "DisplayName": "Alan Wake 2",
                        "InstallLocation": str(inst),
                        "LaunchExecutable": "AlanWake2.exe",
                        "bIsIncompleteInstall": False,
                    }
                ),
                encoding="utf-8",
            )
            # DLC entry must be skipped
            (manifests / "dlc.item").write_text(
                json.dumps(
                    {
                        "AppName": "AW2_DLC",
                        "MainGameAppName": "AW2",
                        "DisplayName": "AW2 DLC",
                        "InstallLocation": str(inst),
                        "bIsIncompleteInstall": False,
                    }
                ),
                encoding="utf-8",
            )
            games = scan_epic_from_dir(manifests)
            self.assertEqual(len(games), 1)
            self.assertEqual(games[0].title, "Alan Wake 2")
            self.assertIn("com.epicgames.launcher://apps/AW2", games[0].executable_path)

    def test_riot_yaml_scanner(self):
        with tempfile.TemporaryDirectory() as td:
            riot_root = Path(td) / "Riot Games"
            val_dir = Path(td) / "VALORANT"
            val_exe = val_dir / "ShooterGame" / "Binaries" / "Win64" / "VALORANT-Win64-Shipping.exe"
            _touch_sized(val_exe, 400)
            tft_dir = Path(td) / "TFT"
            tft_dir.mkdir()
            lol_pbe_dir = Path(td) / "League of Legends (PBE)"
            lol_pbe_exe = lol_pbe_dir / "LeagueClient.exe"
            _touch_sized(lol_pbe_exe, 400)

            meta_v = riot_root / "Metadata" / "valorant.live"
            meta_v.mkdir(parents=True)
            (meta_v / "valorant.live.product_settings.yaml").write_text(
                f"product_install_full_path: {val_dir.as_posix()}\n", encoding="utf-8"
            )
            meta_t = riot_root / "Metadata" / "teamfighttactics.pbe"
            meta_t.mkdir(parents=True)
            (meta_t / "teamfighttactics.pbe.product_settings.yaml").write_text(
                f"product_install_full_path: {tft_dir.as_posix()}\n", encoding="utf-8"
            )
            meta_l = riot_root / "Metadata" / "league_of_legends.pbe"
            meta_l.mkdir(parents=True)
            (meta_l / "league_of_legends.pbe.product_settings.yaml").write_text(
                f"product_install_full_path: {lol_pbe_dir.as_posix()}\n", encoding="utf-8"
            )
            games = scan_riot_from_dir(riot_root)
            by_id = {g.external_id: g for g in games}
            self.assertEqual(len(by_id), 3)
            self.assertEqual(by_id["valorant.live"].title, "VALORANT")
            self.assertTrue(by_id["valorant.live"].icon_path.endswith("VALORANT-Win64-Shipping.exe"))
            self.assertEqual(by_id["teamfighttactics.pbe"].title, "Đấu Trường Chân Lý (PBE)")
            self.assertEqual(by_id["league_of_legends.pbe"].title, "Liên Minh Huyền Thoại (PBE)")
            self.assertTrue(by_id["league_of_legends.pbe"].icon_path.endswith("LeagueClient.exe"))

    def test_custom_folder_smart_exe_picking(self):
        with tempfile.TemporaryDirectory() as td:
            games_root = Path(td) / "Games"
            gdir = games_root / "Hollow Knight [FitGirl Repack]"
            _touch_sized(gdir / "unins000.exe", 900)
            _touch_sized(gdir / "UnityCrashHandler64.exe", 1200)
            _touch_sized(gdir / "_CommonRedist" / "vcredist_x64.exe", 15000)
            _touch_sized(gdir / "hollow_knight.exe", 650)

            best = pick_best_executable(gdir)
            self.assertIsNotNone(best)
            self.assertEqual(best.name, "hollow_knight.exe")

            found = scan_folder(games_root)
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].title, "Hollow Knight")

    def test_live_scanner_manager_smoke(self):
        # Must not crash on the real machine regardless of which launchers are installed
        mgr = ScannerManager(db=None)
        results = mgr.scan_all(sources=["steam", "epic", "riot", "hoyoplay", "gog", "ubisoft", "ea", "battlenet"])
        self.assertIsInstance(results, list)


if __name__ == "__main__":
    unittest.main()
