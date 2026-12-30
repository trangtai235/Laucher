import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEventLoop, QTimer
from PyQt5.QtWidgets import QApplication

from nexus.database import GameDatabase
from nexus.launcher import GameLauncher
from nexus.models import Game


class TestLauncher(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def test_launch_and_track_short_process(self):
        with tempfile.TemporaryDirectory() as td:
            db = GameDatabase(Path(td) / "launcher.db")
            launcher = GameLauncher(db)
            g = db.add_game(
                Game(
                    title="Test Subprocess",
                    platform="pc",
                    launch_type="exe",
                    executable_path=sys.executable,
                    launch_args='-c "import time; time.sleep(0.4)"',
                    working_dir=td,
                    install_dir="",  # do not track unrelated python processes
                )
            )
            started_events = []
            stopped_events = []
            launcher.game_started.connect(lambda gid, t: started_events.append((gid, t)))
            launcher.game_stopped.connect(lambda gid, d: stopped_events.append((gid, d)))

            ok = launcher.launch_game(g)
            self.assertTrue(ok)
            self.assertTrue(launcher.is_running(g.id))

            loop = QEventLoop()
            launcher.game_stopped.connect(lambda *_: loop.quit())
            QTimer.singleShot(14000, loop.quit)
            loop.exec_()

            self.assertEqual(len(started_events), 1)
            self.assertEqual(len(stopped_events), 1)
            self.assertFalse(launcher.is_running(g.id))
            updated = db.get_game(g.id)
            self.assertEqual(updated.play_count, 1)
            self.assertIsNotNone(updated.last_played_at)
            db.close()

    def test_launch_missing_exe_emits_failure(self):
        with tempfile.TemporaryDirectory() as td:
            db = GameDatabase(Path(td) / "launcher2.db")
            launcher = GameLauncher(db)
            g = db.add_game(
                Game(
                    title="Ghost Game",
                    platform="pc",
                    launch_type="exe",
                    executable_path=str(Path(td) / "does_not_exist.exe"),
                )
            )
            errors = []
            launcher.launch_failed.connect(lambda gid, msg: errors.append((gid, msg)))
            ok = launcher.launch_game(g)
            self.assertFalse(ok)
            self.assertEqual(len(errors), 1)
            db.close()


if __name__ == "__main__":
    unittest.main()
