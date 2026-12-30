import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["NEXUS_NO_AUTO_FETCH"] = "1"

OUT_DIR = Path(
    os.environ.get("NEXUS_SCREENSHOT_DIR", str(Path(tempfile.gettempdir()) / "nexus_screenshots"))
)
OUT_DIR.mkdir(parents=True, exist_ok=True)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

tmp_data = tempfile.TemporaryDirectory()
os.environ["NEXUS_DATA_DIR"] = tmp_data.name

from PIL import Image, ImageDraw
from PyQt5.QtGui import QFontDatabase, QIcon
from PyQt5.QtWidgets import QApplication

from nexus.config import ASSETS_DIR, COVERS_DIR, ensure_directories
from nexus.database import GameDatabase
from nexus.models import Game, GameLauncherApp
from nexus.ui.main_window import MainWindow
from nexus.ui.theme import get_stylesheet
from nexus.utils import ensure_app_icons


def make_bright_cover(path: Path) -> str:
    """Simulate a bright busy box art cover (like GTA V) to verify bottom scrim contrast."""
    w, h = 400, 600
    img = Image.new("RGB", (w, h), (235, 220, 190))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, w // 2, h // 2], fill=(245, 195, 80))
    draw.rectangle([w // 2, 0, w, h // 2], fill=(210, 80, 60))
    draw.rectangle([0, h // 2, w // 2, h], fill=(240, 240, 240))
    draw.rectangle([w // 2, h // 2, w, h], fill=(100, 170, 220))
    img.save(path, format="JPEG", quality=92)
    return str(path)


def pump(app: QApplication, ticks: int = 14) -> None:
    for _ in range(ticks):
        app.processEvents()


def main():
    ensure_directories()
    _, ico = ensure_app_icons(ASSETS_DIR)
    app = QApplication(sys.argv)
    for fn in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "seguisym.ttf", "arial.ttf"):
        fp = Path(r"C:\Windows\Fonts") / fn
        if fp.is_file():
            QFontDatabase.addApplicationFont(str(fp))
    app.setStyleSheet(get_stylesheet("cyber_nebula"))
    app_icon = QIcon(str(ico))

    db = GameDatabase(Path(tmp_data.name) / "demo_v21.db")
    for dl in [
        GameLauncherApp(name="Steam", category="store", executable_path=r"C:\Steam\steam.exe", accent_color="#38BDF8", is_pinned=True, launch_count=24),
        GameLauncherApp(name="Riot Client", category="client", executable_path=r"D:\Riot\RiotClientServices.exe", accent_color="#F43F5E", is_pinned=True, launch_count=41),
        GameLauncherApp(name="Epic Games", category="store", executable_path=r"C:\Epic\Epic.exe", accent_color="#E2E8F0", is_pinned=True, launch_count=12),
        GameLauncherApp(name="Discord", category="utility", executable_path=r"C:\Discord\Discord.exe", accent_color="#818CF8", is_pinned=True, launch_count=52),
    ]:
        db.add_launcher(dl)

    bright_gta = make_bright_cover(COVERS_DIR / "gta_bright.jpg")
    fake_fist_icon = ""

    real_titles = [
        Game(title="Grand Theft Auto V Legacy", platform="steam", external_id="271590", launch_type="uri", executable_path="steam://rungameid/271590", cover_path=bright_gta),
        Game(title="Liên Minh Huyền Thoại", platform="riot", external_id="league_of_legends.live", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe", icon_path=fake_fist_icon),
        Game(title="Liên Minh Huyền Thoại (PBE)", platform="riot", external_id="league_of_legends.pbe", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe", icon_path=fake_fist_icon),
        Game(title="Teamfighttactics", platform="riot", external_id="teamfighttactics.live", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe", icon_path=fake_fist_icon),
        Game(title="Teamfighttactics (PBE)", platform="riot", external_id="teamfighttactics.pbe", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe", icon_path=fake_fist_icon),
        Game(title="VALORANT", platform="riot", external_id="valorant.live", launch_type="exe", executable_path=r"D:\Riot Games\Riot Client\RiotClientServices.exe", icon_path=fake_fist_icon),
    ]
    for g in real_titles:
        db.add_game(g)

    win = MainWindow(db, app_icon=app_icon)
    win.resize(1360, 820)
    win.show()
    pump(app, 18)
    win.grab().save(str(OUT_DIR / "ui_v21_real_titles_medium.png"))

    win._on_card_size_changed("small")
    pump(app, 14)
    win.grab().save(str(OUT_DIR / "ui_v21_real_titles_small.png"))

    win.monitor.stop()
    win.close()
    db.close()
    tmp_data.cleanup()
    print("Rendered v2.1 screenshots to:", OUT_DIR)


if __name__ == "__main__":
    main()
