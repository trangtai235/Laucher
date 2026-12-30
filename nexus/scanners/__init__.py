from typing import Callable, Optional

from ..database import GameDatabase
from ..models import DiscoveredGame
from .custom_folder import scan_custom_folders
from .ea_battlenet import scan_battlenet, scan_ea
from .epic import scan_epic
from .gog import scan_gog
from .hoyoplay import scan_hoyoplay
from .riot import scan_riot
from .shortcuts import scan_shortcuts
from .steam import scan_steam
from .ubisoft import scan_ubisoft
from .xbox import scan_xbox

SCANNER_LABELS = {
    "steam": "Steam",
    "epic": "Epic Games",
    "riot": "Riot Games",
    "hoyoplay": "HoYoPlay",
    "xbox": "Xbox / MS Store",
    "gog": "GOG Galaxy",
    "ubisoft": "Ubisoft Connect",
    "ea": "EA App",
    "battlenet": "Battle.net",
    "shortcuts": "Lối tắt Desktop / Start Menu",
    "custom": "Thư mục game tự chọn",
}


class ScannerManager:
    def __init__(self, db: Optional[GameDatabase] = None):
        self.db = db

    def scan_all(
        self,
        sources: Optional[list[str]] = None,
        custom_folders: Optional[list[str]] = None,
        include_common_folders: bool = True,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> list[DiscoveredGame]:
        if sources is None:
            sources = list(SCANNER_LABELS.keys())

        if custom_folders is None and self.db is not None:
            custom_folders = self.db.get_scan_folders()
        custom_folders = custom_folders or []

        dispatch = {
            "steam": scan_steam,
            "epic": scan_epic,
            "riot": scan_riot,
            "hoyoplay": scan_hoyoplay,
            "xbox": scan_xbox,
            "gog": scan_gog,
            "ubisoft": scan_ubisoft,
            "ea": scan_ea,
            "battlenet": scan_battlenet,
            "shortcuts": scan_shortcuts,
            "custom": lambda: scan_custom_folders(custom_folders, include_common=include_common_folders),
        }

        total = max(1, len(sources))
        raw_results: list[DiscoveredGame] = []

        for idx, src in enumerate(sources):
            label = SCANNER_LABELS.get(src, src)
            pct = int((idx / total) * 90)
            if progress_cb:
                progress_cb(pct, f"Đang quét {label}...")
            fn = dispatch.get(src)
            if not fn:
                continue
            try:
                items = fn()
                raw_results.extend(items)
            except Exception:
                continue

        if progress_cb:
            progress_cb(94, "Đang lọc trùng lặp...")

        deduped = self._deduplicate(raw_results)

        if progress_cb:
            progress_cb(100, f"Hoàn tất! Tìm thấy {len(deduped)} trò chơi.")

        return deduped

    def _deduplicate(self, items: list[DiscoveredGame]) -> list[DiscoveredGame]:
        # Prefer authoritative platform entries over generic shortcuts/pc folder guesses
        priority = {
            "steam": 100,
            "epic": 95,
            "riot": 95,
            "hoyoplay": 92,
            "gog": 90,
            "ubisoft": 90,
            "ea": 88,
            "battlenet": 88,
            "xbox": 88,
            "pc": 50,
        }
        items_sorted = sorted(items, key=lambda g: priority.get(g.platform, 40), reverse=True)

        result: list[DiscoveredGame] = []
        seen_ext: set[str] = set()
        seen_exe: set[str] = set()
        seen_inst: set[str] = set()

        for g in items_sorted:
            ext_key = f"{g.platform}:{g.external_id}".lower() if g.external_id else ""
            exe_key = f"{g.executable_path.strip().replace('/', chr(92)).lower()}|{g.launch_args.strip().lower()}"
            inst_key = g.install_dir.strip().replace("/", "\\").rstrip("\\").lower()

            if ext_key and ext_key in seen_ext:
                continue
            if exe_key and exe_key in seen_exe:
                continue
            if inst_key and len(inst_key) > 6 and inst_key in seen_inst:
                continue

            if ext_key:
                seen_ext.add(ext_key)
            if exe_key:
                seen_exe.add(exe_key)
            if inst_key and len(inst_key) > 6:
                seen_inst.add(inst_key)

            if self.db is not None:
                dup = self.db.find_duplicate(
                    platform=g.platform,
                    external_id=g.external_id,
                    executable_path=g.executable_path,
                    install_dir=g.install_dir,
                    launch_args=g.launch_args,
                )
                g.already_exists = dup is not None

            result.append(g)

        return sorted(result, key=lambda g: (g.already_exists, g.title.lower()))
