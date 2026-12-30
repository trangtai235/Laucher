import tempfile
import unittest
from pathlib import Path

from nexus.database import GameDatabase
from nexus.models import Game


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.db_path = Path(self._td.name) / "test.db"
        self.db = GameDatabase(self.db_path)

    def tearDown(self):
        self.db.close()
        self._td.cleanup()

    def test_crud_and_sessions(self):
        g = Game(
            title="Liên Minh Huyền Thoại",
            platform="riot",
            external_id="league_of_legends.live",
            launch_type="exe",
            executable_path=r"C:\Riot Games\Riot Client\RiotClientServices.exe",
            launch_args="--launch-product=league_of_legends --launch-patchline=live",
            tags=["MOBA", "Co-op"],
            is_favorite=True,
            rating=5,
        )
        saved = self.db.add_game(g)
        self.assertIsNotNone(saved.id)

        fetched = self.db.get_game(saved.id)
        self.assertEqual(fetched.title, "Liên Minh Huyền Thoại")
        self.assertTrue(fetched.is_favorite)
        self.assertEqual(fetched.rating, 5)
        self.assertEqual(set(fetched.tags), {"MOBA", "Co-op"})

        self.db.record_play_session(saved.id, "2026-12-30T10:00:00", "2026-12-30T11:30:00", 5400)
        fetched2 = self.db.get_game(saved.id)
        self.assertEqual(fetched2.play_count, 1)
        self.assertEqual(fetched2.total_playtime_seconds, 5400)
        self.assertEqual(len(self.db.get_recent_sessions(saved.id)), 1)

        fetched2.notes = "Main support"
        self.db.update_game(fetched2)
        self.assertEqual(self.db.get_game(saved.id).notes, "Main support")

        # Duplicate checks
        self.assertIsNotNone(
            self.db.find_duplicate("riot", "league_of_legends.live", r"C:\other.exe")
        )
        self.assertIsNotNone(
            self.db.find_duplicate(
                "pc",
                "",
                r"c:\riot games\riot client\riotclientservices.exe",
                launch_args="--launch-product=league_of_legends --launch-patchline=live",
            )
        )
        # Different launch args on RiotClientServices must NOT collide
        self.assertIsNone(
            self.db.find_duplicate(
                "riot",
                "valorant.live",
                r"C:\Riot Games\Riot Client\RiotClientServices.exe",
                launch_args="--launch-product=valorant --launch-patchline=live",
            )
        )

        # Export & import
        backup = Path(self._td.name) / "backup.json"
        self.assertEqual(self.db.export_to_json(backup), 1)
        imported, skipped = self.db.import_from_json(backup)
        self.assertEqual(imported, 0)
        self.assertEqual(skipped, 1)

        self.db.delete_game(saved.id)
        self.assertIsNone(self.db.get_game(saved.id))
        imported2, skipped2 = self.db.import_from_json(backup)
        self.assertEqual(imported2, 1)
        self.assertEqual(skipped2, 0)

    def test_settings_and_scan_folders(self):
        self.db.set_setting("view_mode", "list")
        self.assertEqual(self.db.get_setting("view_mode"), "list")
        self.db.add_scan_folder(r"D:\Games")
        self.db.add_scan_folder(r"D:\Games")
        self.assertEqual(len(self.db.get_scan_folders()), 1)
        self.db.remove_scan_folder(r"D:\Games")
        self.assertEqual(len(self.db.get_scan_folders()), 0)


if __name__ == "__main__":
    unittest.main()
