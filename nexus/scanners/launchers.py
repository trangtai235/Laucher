import json
import os
import winreg
from pathlib import Path
from typing import Optional

from ..database import GameDatabase
from ..models import DiscoveredLauncher


def _read_reg_value(hive, subkey: str, value_name: str) -> str:
    try:
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return str(val).strip().strip('"')
    except OSError:
        return ""


def _find_roblox_exe() -> Optional[Path]:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    versions = local_app / "Roblox" / "Versions"
    if not versions.is_dir():
        return None
    try:
        for child in sorted(versions.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            for exe_name in ("RobloxPlayerLauncher.exe", "RobloxPlayerBeta.exe"):
                cand = child / exe_name
                if cand.is_file():
                    return cand
    except OSError:
        pass
    return None


def scan_launchers_from_paths(candidates: list[dict], db: Optional[GameDatabase] = None) -> list[DiscoveredLauncher]:
    """Build DiscoveredLauncher entries from candidate descriptors (easy to unit-test)."""
    discovered: list[DiscoveredLauncher] = []
    seen_keys: set[str] = set()
    for c in candidates:
        name = (c.get("name") or "").strip()
        ltype = c.get("launch_type", "exe")
        exe = (c.get("executable_path") or "").strip()
        args = (c.get("launch_args") or "").strip()
        if not name or not exe:
            continue
        if ltype == "exe" and not Path(exe).is_file():
            continue
        key = f"{exe.lower()}|{args.lower()}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        wdir = c.get("working_dir") or (str(Path(exe).parent) if ltype == "exe" else "")
        icon_src = c.get("icon_path") or (exe if ltype == "exe" else "")
        item = DiscoveredLauncher(
            name=name,
            category=c.get("category", "store"),
            launch_type=ltype,
            executable_path=exe,
            launch_args=args,
            working_dir=wdir,
            icon_path=icon_src,
            accent_color=c.get("accent_color", "#38BDF8"),
            is_pinned=bool(c.get("is_pinned", True)),
        )
        if db is not None:
            item.already_exists = db.find_duplicate_launcher(exe, args, name) is not None
        discovered.append(item)
    return discovered


def _find_first_file(paths: list[str]) -> str:
    for p in paths:
        if p and Path(p).is_file():
            return str(Path(p))
    return ""


def _find_discord() -> tuple[str, str, str]:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    discord_root = local_app / "Discord"
    update_exe = discord_root / "Update.exe"
    icon_exe = ""
    if discord_root.is_dir():
        try:
            apps = sorted(
                (p for p in discord_root.iterdir() if p.is_dir() and p.name.startswith("app-")),
                reverse=True,
            )
            for app_dir in apps:
                dexe = app_dir / "Discord.exe"
                if dexe.is_file():
                    icon_exe = str(dexe)
                    break
        except OSError:
            pass
    if update_exe.is_file() and icon_exe:
        return str(update_exe), "--processStart Discord.exe", icon_exe
    if icon_exe:
        return icon_exe, "", icon_exe
    return "", "", ""


def _find_riot_client() -> str:
    prog_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    installs = prog_data / "Riot Games" / "RiotClientInstalls.json"
    if installs.is_file():
        try:
            data = json.loads(installs.read_text(encoding="utf-8", errors="replace"))
            for key in ("rc_live", "rc_default", "rc_esports", "rc_beta"):
                val = data.get(key)
                if val and Path(val).is_file():
                    return str(val)
        except Exception:
            pass
    return _find_first_file(
        [
            r"C:\Riot Games\Riot Client\RiotClientServices.exe",
            r"D:\Riot Games\Riot Client\RiotClientServices.exe",
            r"E:\Riot Games\Riot Client\RiotClientServices.exe",
        ]
    )


def _find_xbox_app_uwp() -> tuple[str, str]:
    """Detect Xbox PC App UWP package if installed."""
    try:
        import subprocess

        ps = (
            "$ErrorActionPreference='SilentlyContinue'; "
            "$a = Get-StartApps | Where-Object { $_.AppID -like 'Microsoft.GamingApp*' } | Select-Object -First 1; "
            "if ($a) { Write-Output $a.AppID }"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6.0,
            creationflags=creationflags,
        )
        appid = (proc.stdout or "").strip()
        if appid and "Microsoft.GamingApp" in appid:
            return f"shell:AppsFolder\\{appid}", ""
    except Exception:
        pass
    return "", ""


def scan_installed_launchers(db: Optional[GameDatabase] = None) -> list[DiscoveredLauncher]:
    pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    local_app = os.environ.get("LOCALAPPDATA", "")

    candidates: list[dict] = []

    # Steam
    steam_reg = _read_reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")
    steam_exe = _find_first_file(
        [
            str(Path(steam_reg) / "steam.exe") if steam_reg else "",
            rf"{pf86}\Steam\steam.exe",
            rf"{pf}\Steam\steam.exe",
        ]
    )
    if steam_exe:
        candidates.append(
            {"name": "Steam", "category": "store", "executable_path": steam_exe, "accent_color": "#38BDF8", "is_pinned": True}
        )

    # Epic Games Launcher
    epic_exe = _find_first_file(
        [
            rf"{pf86}\Epic Games\Launcher\Portal\Binaries\Win32\EpicGamesLauncher.exe",
            rf"{pf86}\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
            rf"{pf}\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
        ]
    )
    if epic_exe:
        candidates.append(
            {"name": "Epic Games", "category": "store", "executable_path": epic_exe, "accent_color": "#E2E8F0", "is_pinned": True}
        )

    # Riot Client
    riot_exe = _find_riot_client()
    if riot_exe:
        candidates.append(
            {"name": "Riot Client", "category": "client", "executable_path": riot_exe, "accent_color": "#F43F5E", "is_pinned": True}
        )

    # HoYoPlay
    hoyo_exe = _find_first_file(
        [
            rf"{pf}\HoYoPlay\launcher.exe",
            r"C:\HoYoPlay\launcher.exe",
            r"D:\HoYoPlay\launcher.exe",
            r"E:\HoYoPlay\launcher.exe",
        ]
    )
    if hoyo_exe:
        candidates.append(
            {"name": "HoYoPlay", "category": "client", "executable_path": hoyo_exe, "accent_color": "#A78BFA", "is_pinned": True}
        )

    # GOG Galaxy
    gog_reg = _read_reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\GalaxyClient\paths", "client")
    gog_exe = _find_first_file(
        [
            str(Path(gog_reg) / "GalaxyClient.exe") if gog_reg else "",
            rf"{pf86}\GOG Galaxy\GalaxyClient.exe",
            rf"{pf}\GOG Galaxy\GalaxyClient.exe",
        ]
    )
    if gog_exe:
        candidates.append(
            {"name": "GOG Galaxy", "category": "store", "executable_path": gog_exe, "accent_color": "#C084FC", "is_pinned": True}
        )

    # Ubisoft Connect
    ubi_reg = _read_reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Ubisoft\Launcher", "InstallDir")
    ubi_exe = _find_first_file(
        [
            str(Path(ubi_reg) / "UbisoftConnect.exe") if ubi_reg else "",
            rf"{pf86}\Ubisoft\Ubisoft Game Launcher\UbisoftConnect.exe",
        ]
    )
    if ubi_exe:
        candidates.append(
            {"name": "Ubisoft Connect", "category": "store", "executable_path": ubi_exe, "accent_color": "#60A5FA", "is_pinned": True}
        )

    # EA App
    ea_exe = _find_first_file(
        [
            rf"{pf}\Electronic Arts\EA Desktop\EA Desktop\EALauncher.exe",
            rf"{pf}\Electronic Arts\EA Desktop\EA Desktop\EADesktop.exe",
        ]
    )
    if ea_exe:
        candidates.append(
            {"name": "EA App", "category": "store", "executable_path": ea_exe, "accent_color": "#FB923C", "is_pinned": True}
        )

    # Battle.net
    bnet_exe = _find_first_file(
        [
            rf"{pf86}\Battle.net\Battle.net Launcher.exe",
            rf"{pf}\Battle.net\Battle.net Launcher.exe",
        ]
    )
    if bnet_exe:
        candidates.append(
            {"name": "Battle.net", "category": "store", "executable_path": bnet_exe, "accent_color": "#0EA5E9", "is_pinned": True}
        )

    # Xbox App (UWP)
    xbox_uri, _ = _find_xbox_app_uwp()
    if xbox_uri:
        candidates.append(
            {"name": "Xbox", "category": "store", "launch_type": "uwp", "executable_path": xbox_uri, "accent_color": "#22C55E", "is_pinned": True}
        )

    # Other popular Clients / Stores
    extra_specs = [
        ("Minecraft Launcher", "client", "#22C55E", True, [rf"{pf86}\Minecraft Launcher\MinecraftLauncher.exe", rf"{pf}\Minecraft Launcher\Minecraft.exe"]),
        ("Garena", "client", "#EF4444", True, [rf"{pf86}\Garena\Garena\Garena.exe", r"C:\Garena\Garena\Garena.exe", r"D:\Garena\Garena\Garena.exe"]),
        ("Wuthering Waves", "client", "#38BDF8", False, [r"C:\Wuthering Waves\launcher.exe", r"D:\Wuthering Waves\launcher.exe", r"E:\Wuthering Waves\launcher.exe"]),
        ("Itch.io", "store", "#FB7185", False, [str(Path(local_app) / "itch" / "itch.exe") if local_app else ""]),
        ("Playnite", "store", "#8B5CF6", False, [str(Path(local_app) / "Playnite" / "Playnite.DesktopApp.exe") if local_app else ""]),
        # Emulators
        ("BlueStacks", "emulator", "#38BDF8", False, [rf"{pf}\BlueStacks_nxt\HD-Player.exe", rf"{pf}\BlueStacks\HD-Player.exe"]),
        ("LDPlayer", "emulator", "#F59E0B", False, [r"C:\LDPlayer\LDPlayer9\dnplayer.exe", r"D:\LDPlayer\LDPlayer9\dnplayer.exe", r"C:\LDPlayer\LDPlayer4.0\dnplayer.exe"]),
        ("NoxPlayer", "emulator", "#60A5FA", False, [rf"{pf86}\Nox\bin\Nox.exe", r"C:\Nox\bin\Nox.exe"]),
        ("RetroArch", "emulator", "#E2E8F0", False, [r"C:\RetroArch-Win64\retroarch.exe", rf"{pf}\RetroArch\retroarch.exe"]),
        ("PCSX2", "emulator", "#38BDF8", False, [rf"{pf}\PCSX2\pcsx2-qt.exe", r"C:\PCSX2\pcsx2-qt.exe", r"D:\PCSX2\pcsx2-qt.exe"]),
        ("PPSSPP", "emulator", "#A78BFA", False, [rf"{pf}\PPSSPP\PPSSPPWindows64.exe", r"C:\PPSSPP\PPSSPPWindows64.exe"]),
        ("Dolphin", "emulator", "#60A5FA", False, [rf"{pf}\Dolphin-x64\Dolphin.exe", r"C:\Dolphin\Dolphin.exe"]),
        ("RPCS3", "emulator", "#818CF8", False, [r"C:\RPCS3\rpcs3.exe", r"D:\RPCS3\rpcs3.exe"]),
        # Gaming Utilities
        ("NVIDIA App", "utility", "#22C55E", False, [rf"{pf}\NVIDIA Corporation\NVIDIA App\CEF\NVIDIA App.exe", rf"{pf}\NVIDIA Corporation\NVIDIA GeForce Experience\NVIDIA GeForce Experience.exe"]),
    ]
    for name, cat, color, pinned, paths in extra_specs:
        found = _find_first_file(paths)
        if found:
            candidates.append(
                {"name": name, "category": cat, "executable_path": found, "accent_color": color, "is_pinned": pinned}
            )

    # Roblox
    rblx = _find_roblox_exe()
    if rblx:
        candidates.append(
            {"name": "Roblox", "category": "client", "executable_path": str(rblx), "accent_color": "#E2E8F0", "is_pinned": True}
        )

    # Discord
    d_exe, d_args, d_icon = _find_discord()
    if d_exe:
        candidates.append(
            {
                "name": "Discord",
                "category": "utility",
                "executable_path": d_exe,
                "launch_args": d_args,
                "icon_path": d_icon,
                "accent_color": "#818CF8",
                "is_pinned": True,
            }
        )

    return scan_launchers_from_paths(candidates, db=db)
