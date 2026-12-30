import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from nexus.utils import (
    clean_game_title,
    ensure_app_icons,
    format_elapsed_clock,
    format_playtime,
    format_relative_time,
    normalize_search_text,
    parse_url_shortcut,
)


class TestUtils(unittest.TestCase):
    def test_normalize_vietnamese(self):
        self.assertEqual(normalize_search_text("Liên Minh Huyền Thoại"), "lien minh huyen thoai")
        self.assertEqual(normalize_search_text("Đấu Trường  Chân Lý"), "dau truong chan ly")
        self.assertIn("lien minh", normalize_search_text("Liên Minh Huyền Thoại"))

    def test_clean_game_title(self):
        self.assertEqual(clean_game_title("Cyberpunk_2077 [FitGirl Repack] (v2.12)"), "Cyberpunk 2077")
        self.assertEqual(clean_game_title("HollowKnight-Win64-Shipping.exe"), "HollowKnight")
        self.assertEqual(clean_game_title("Stardew.Valley.v1.6.8 [GOG]"), "Stardew Valley")

    def test_format_playtime(self):
        self.assertEqual(format_playtime(0), "Chưa chơi")
        self.assertEqual(format_playtime(45), "< 1 phút")
        self.assertEqual(format_playtime(1500), "25 phút")
        self.assertEqual(format_playtime(7200), "2 giờ")
        self.assertEqual(format_playtime(45000), "12g 30p")

    def test_format_elapsed_clock(self):
        self.assertEqual(format_elapsed_clock(65), "01:05")
        self.assertEqual(format_elapsed_clock(3661), "01:01:01")

    def test_format_relative_time(self):
        self.assertEqual(format_relative_time(None), "Chưa chơi")
        self.assertEqual(format_relative_time(datetime.now().isoformat(timespec="seconds")), "Vừa xong")
        yesterday = (datetime.now() - timedelta(days=1, hours=2)).isoformat(timespec="seconds")
        self.assertEqual(format_relative_time(yesterday), "Hôm qua")

    def test_parse_url_shortcut(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cs2.url"
            p.write_text("[InternetShortcut]\nURL=steam://rungameid/730\nIconFile=C:\\icon.ico\n", encoding="utf-8")
            parsed = parse_url_shortcut(p)
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed["url"], "steam://rungameid/730")
            self.assertEqual(parsed["icon_file"], "C:\\icon.ico")

    def test_ensure_app_icons(self):
        with tempfile.TemporaryDirectory() as td:
            png, ico = ensure_app_icons(Path(td))
            self.assertTrue(png.is_file())
            self.assertTrue(ico.is_file())
            self.assertGreater(png.stat().st_size, 1000)
            self.assertGreater(ico.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
