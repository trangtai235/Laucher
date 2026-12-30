import winreg
from pathlib import Path

from ..models import DiscoveredGame

HOYO_TITLES = [
    ("genshin", "Genshin Impact", ["Genshin Impact Game\\GenshinImpact.exe", "GenshinImpact.exe"]),
    ("hsr", "Honkai: Star Rail", ["Games\\Star Rail Game\\StarRail.exe", "Star Rail\\Game\\StarRail.exe", "StarRail.exe"]),
    ("zzz", "Zenless Zone Zero", ["Games\\ZenlessZoneZero Game\\ZenlessZoneZero.exe", "ZenlessZoneZero.exe"]),
    ("hi3", "Honkai Impact 3rd", ["Games\\Honkai Impact 3rd glb\\BH3.exe", "BH3.exe"]),
]

COMMON_ROOTS = [
    Path(r"C:\Program Files\HoYoPlay"),
    Path(r"D:\HoYoPlay"),
    Path(r"E:\HoYoPlay"),
    Path(r"C:\Program Files\Genshin Impact"),
    Path(r"D:\Games"),
    Path(r"E:\Games"),
]


def _registry_roots() -> list[Path]:
    roots: list[Path] = []
    for subkey in (r"Software\Cognosphere\HYP", r"Software\miHoYo", r"Software\Cognosphere"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
                i = 0
                while True:
                    try:
                        val_name, val, _ = winreg.EnumValue(key, i)
                        i += 1
                        if isinstance(val, str) and (":\\" in val or ":/" in val):
                            p = Path(val)
                            if p.is_dir():
                                roots.append(p)
                    except OSError:
                        break
                j = 0
                while True:
                    try:
                        child = winreg.EnumKey(key, j)
                        j += 1
                        with winreg.OpenKey(key, child, 0, winreg.KEY_READ) as ckey:
                            for vname in ("InstallPath", "InstallLocation", "GameInstallPath"):
                                try:
                                    val, _ = winreg.QueryValueEx(ckey, vname)
                                    if val and Path(str(val)).is_dir():
                                        roots.append(Path(str(val)))
                                except OSError:
                                    pass
                    except OSError:
                        break
        except OSError:
            continue
    return roots


def scan_hoyoplay() -> list[DiscoveredGame]:
    discovered: list[DiscoveredGame] = []
    try:
        roots = _registry_roots() + [r for r in COMMON_ROOTS if r.is_dir()]
        seen_ext: set[str] = set()
        seen_roots: set[str] = set()
        for root in roots:
            norm = str(root).lower().rstrip("\\/")
            if norm in seen_roots:
                continue
            seen_roots.add(norm)
            for ext_id, title, rel_paths in HOYO_TITLES:
                if ext_id in seen_ext:
                    continue
                for rel in rel_paths:
                    exe = root / rel
                    if exe.is_file():
                        seen_ext.add(ext_id)
                        discovered.append(
                            DiscoveredGame(
                                title=title,
                                platform="hoyoplay",
                                external_id=ext_id,
                                launch_type="exe",
                                executable_path=str(exe),
                                working_dir=str(exe.parent),
                                install_dir=str(exe.parent),
                            )
                        )
                        break
    except Exception:
        return []
    return discovered
