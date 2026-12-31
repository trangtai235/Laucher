import configparser
import json
import os
import re
import subprocess
import sys
import unicodedata
import winreg
from datetime import datetime
from pathlib import Path
from typing import Optional

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "NexusGameLauncher"

_CLEAN_BRACKETS_RE = re.compile(
    r"\s*[\[\(][^\]\)]*(?:fitgirl|dodi|repack|codex|skidrow|plaza|flt|rune|tenoke|gog|portable|multi\d*|v\d+[\.\d]*|build\s*\d+|patch|dlc|crack|x64|x86|64-?bit|32-?bit|win64)[^\]\)]*[\]\)]",
    re.IGNORECASE,
)
_CLEAN_VERSION_RE = re.compile(r"\b(?:v\d+(?:\.\d+)+|build\s+\d+|x64|x86|win64|shipping)\b", re.IGNORECASE)
_CLEAN_SPACE_RE = re.compile(r"\s+")


def normalize_search_text(text: str) -> str:
    if not text:
        return ""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", replaced)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return _CLEAN_SPACE_RE.sub(" ", stripped.lower()).strip()


def clean_game_title(raw: str) -> str:
    if not raw:
        return ""
    text = raw.strip()
    if text.lower().endswith((".exe", ".lnk", ".url")):
        text = text[:-4]
    text = _CLEAN_BRACKETS_RE.sub(" ", text)
    text = re.sub(r"[-_]?Win(?:64|32)[-_]Shipping$", "", text, flags=re.IGNORECASE)
    text = _CLEAN_VERSION_RE.sub(" ", text)
    text = text.replace("_", " ").replace(".", " ")
    text = re.sub(r"[\[\]\(\)]+$", "", text)
    text = re.sub(r"^[\s\-:]+|[\s\-:]+$", "", text)
    text = _CLEAN_SPACE_RE.sub(" ", text).strip()
    return text or raw.strip()


def format_playtime(seconds: int) -> str:
    if seconds <= 0:
        return "Chưa chơi"
    if seconds < 60:
        return "< 1 phút"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} phút"
    hours = minutes // 60
    rem_min = minutes % 60
    if rem_min == 0:
        return f"{hours} giờ"
    return f"{hours}g {rem_min}p"


def format_elapsed_clock(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hrs = seconds // 3600
    mins = (seconds % 3600) // 60
    secs = seconds % 60
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def format_relative_time(iso_str: Optional[str]) -> str:
    if not iso_str:
        return "Chưa chơi"
    try:
        dt = datetime.fromisoformat(iso_str)
    except ValueError:
        return "Chưa chơi"
    now = datetime.now()
    delta = now - dt
    secs = int(delta.total_seconds())
    if secs < 0:
        return "Vừa xong"
    if secs < 60:
        return "Vừa xong"
    if secs < 3600:
        return f"{secs // 60} phút trước"
    if secs < 86400:
        return f"{secs // 3600} giờ trước"
    days = delta.days
    if days == 1:
        return "Hôm qua"
    if days < 30:
        return f"{days} ngày trước"
    return dt.strftime("%d/%m/%Y")


def parse_url_shortcut(url_path: Path) -> Optional[dict]:
    try:
        raw = url_path.read_text(encoding="utf-8", errors="replace")
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(raw)
        if "InternetShortcut" not in parser:
            return None
        section = parser["InternetShortcut"]
        url = section.get("URL", "").strip()
        if not url:
            return None
        icon_file = section.get("IconFile", "").strip().strip('"')
        return {"url": url, "icon_file": icon_file}
    except Exception:
        return None


def _ps_single_quote(value: str) -> str:
    return value.replace("'", "''")


def resolve_lnk_batch(lnk_paths: list[Path], timeout: float = 12.0) -> dict[str, dict]:
    if not lnk_paths:
        return {}
    result: dict[str, dict] = {}
    unique_paths = []
    seen = set()
    for p in lnk_paths:
        s = str(p)
        if s not in seen and p.exists():
            seen.add(s)
            unique_paths.append(s)
    if not unique_paths:
        return {}

    paths_json = json.dumps(unique_paths, ensure_ascii=False)
    ps_script = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$shell = New-Object -ComObject WScript.Shell; "
        f"$paths = '{_ps_single_quote(paths_json)}' | ConvertFrom-Json; "
        "$out = @(); "
        "foreach ($p in $paths) { "
        "  try { "
        "    $sc = $shell.CreateShortcut($p); "
        "    $out += [PSCustomObject]@{ "
        "      path = $p; "
        "      target = $sc.TargetPath; "
        "      arguments = $sc.Arguments; "
        "      working_dir = $sc.WorkingDirectory; "
        "      icon_location = $sc.IconLocation; "
        "      description = $sc.Description "
        "    } "
        "  } catch {} "
        "}; "
        "$out | ConvertTo-Json -Compress -Depth 3"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
        )
        stdout = (proc.stdout or "").strip()
        if not stdout:
            return {}
        data = json.loads(stdout)
        if isinstance(data, dict):
            data = [data]
        for item in data:
            p = item.get("path")
            if p:
                result[p] = {
                    "target": (item.get("target") or "").strip(),
                    "arguments": (item.get("arguments") or "").strip(),
                    "working_dir": (item.get("working_dir") or "").strip(),
                    "icon_location": (item.get("icon_location") or "").strip(),
                    "description": (item.get("description") or "").strip(),
                }
    except Exception:
        return result
    return result


def ensure_app_icons(assets_dir: Path) -> tuple[Path, Path]:
    assets_dir.mkdir(parents=True, exist_ok=True)
    png_path = assets_dir / "app_icon.png"
    ico_path = assets_dir / "app_icon.ico"

    if png_path.exists() and ico_path.exists():
        return png_path, ico_path

    from PIL import Image, ImageDraw

    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded squircle dark gradient background
    for y in range(size):
        t = y / (size - 1)
        r = int(12 + (30 - 12) * t)
        g = int(18 + (27 - 18) * t)
        b = int(38 + (75 - 38) * t)
        draw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([18, 18, size - 18, size - 18], radius=112, fill=255)
    bg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bg.paste(img, (0, 0), mask)
    img = bg
    draw = ImageDraw.Draw(img)

    # Subtle glowing outer rim
    draw.rounded_rectangle([24, 24, size - 24, size - 24], radius=106, outline=(56, 189, 248, 220), width=10)
    draw.rounded_rectangle([38, 38, size - 38, size - 38], radius=94, outline=(99, 102, 241, 130), width=5)

    # Soft inner radial halo
    halo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hdraw = ImageDraw.Draw(halo)
    hdraw.ellipse([96, 96, size - 96, size - 96], fill=(56, 189, 248, 42))
    hdraw.ellipse([140, 140, size - 140, size - 140], fill=(99, 102, 241, 48))
    img = Image.alpha_composite(img, halo)
    draw = ImageDraw.Draw(img)

    # Stylized nexus diamond + play emblem
    diamond_outer = [(256, 108), (404, 256), (256, 404), (108, 256)]
    draw.polygon(diamond_outer, fill=(20, 30, 56, 235), outline=(56, 189, 248, 255))
    for i in range(4):
        p1 = diamond_outer[i]
        p2 = diamond_outer[(i + 1) % 4]
        draw.line([p1, p2], fill=(56, 189, 248, 255), width=12)

    # Play triangle centered inside diamond
    play_tri = [(216, 188), (216, 324), (334, 256)]
    draw.polygon(play_tri, fill=(16, 185, 129, 255))

    # Crisp corner accent nodes
    for cx, cy in [(256, 108), (404, 256), (256, 404), (108, 256)]:
        draw.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], fill=(241, 245, 249, 255))
        draw.ellipse([cx - 7, cy - 7, cx + 7, cy + 7], fill=(56, 189, 248, 255))

    img_256 = img.resize((256, 256), Image.Resampling.LANCZOS)
    img_256.save(png_path, format="PNG")
    img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return png_path, ico_path


def get_pythonw_path() -> Path:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        return pythonw
    return exe


def create_desktop_shortcut(app_root: Path, icon_path: Path) -> tuple[bool, str]:
    is_frozen = bool(getattr(sys, "frozen", False))
    if is_frozen:
        exe_path = Path(sys.executable).resolve()
        target_path = str(exe_path)
        arguments = ""
        work_dir = str(exe_path.parent)
    else:
        main_py = app_root / "main.py"
        pythonw = get_pythonw_path()
        target_path = str(pythonw)
        arguments = f'"{_ps_single_quote(str(main_py))}"'
        work_dir = str(app_root)

    ps_script = (
        "$ErrorActionPreference='Stop'; "
        "$desktop = [Environment]::GetFolderPath('Desktop'); "
        "$lnkPath = Join-Path $desktop 'Nexus Game Launcher.lnk'; "
        "$shell = New-Object -ComObject WScript.Shell; "
        "$sc = $shell.CreateShortcut($lnkPath); "
        f"$sc.TargetPath = '{_ps_single_quote(target_path)}'; "
        f"$sc.Arguments = '{arguments}'; "
        f"$sc.WorkingDirectory = '{_ps_single_quote(work_dir)}'; "
        f"$sc.IconLocation = '{_ps_single_quote(str(icon_path))},0'; "
        "$sc.Description = 'Nexus Game Launcher - Quản lý trò chơi trên laptop'; "
        "$sc.Save(); "
        "Write-Output $lnkPath"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=creationflags,
        )
        if proc.returncode == 0:
            path_out = (proc.stdout or "").strip() or "Desktop\\Nexus Game Launcher.lnk"
            return True, path_out
        return False, (proc.stderr or proc.stdout or "Không thể tạo lối tắt.").strip()
    except Exception as exc:
        return False, str(exc)


def is_windows_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_windows_startup(enabled: bool, app_root: Path) -> tuple[bool, str]:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    exe_path = Path(sys.executable).resolve()
                    cmd = f'"{exe_path}" --minimized'
                else:
                    pythonw = get_pythonw_path()
                    main_py = app_root / "main.py"
                    cmd = f'"{pythonw}" "{main_py}" --minimized'
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, "Đã bật tự khởi động cùng Windows."
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
                return True, "Đã tắt tự khởi động cùng Windows."
    except OSError as exc:
        return False, str(exc)


def open_folder_in_explorer(path_str: str) -> bool:
    if not path_str:
        return False
    target = Path(path_str)
    if target.is_file():
        try:
            subprocess.Popen(["explorer.exe", "/select,", str(target)])
            return True
        except Exception:
            target = target.parent
    if target.is_dir():
        try:
            os.startfile(str(target))
            return True
        except Exception:
            return False
    return False


_GENERIC_DISK_ROOTS = {
    "windows",
    "system32",
    "program files",
    "program files (x86)",
    "programdata",
    "users",
    "desktop",
    "downloads",
    "documents",
    "steamapps",
    "common",
    "epic games",
}


def format_disk_size(num_bytes: int) -> str:
    n = int(num_bytes or 0)
    if n <= 0:
        return ""
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    mb = n / (1024 * 1024)
    if mb < 1024:
        return f"{mb:.0f} MB"
    return f"{mb / 1024:.1f} GB"


def _is_safe_game_dir(path_str: str) -> bool:
    if not path_str:
        return False
    try:
        p = Path(path_str).resolve()
        if not p.is_dir():
            return False
        parts = [pt.lower() for pt in p.parts if pt not in ("\\", "/")]
        if len(parts) <= 1:
            return False
        if p.name.lower() in _GENERIC_DISK_ROOTS:
            return False
        home = Path.home().resolve()
        if p in (home, home / "Desktop", home / "Downloads", home / "Documents"):
            return False
        return True
    except Exception:
        return False


def compute_dir_size_bytes(path_str: str, cancel_check=None, max_files: int = 80000) -> int:
    """Safely measure a game install folder size using iterative os.scandir()."""
    if not _is_safe_game_dir(path_str):
        return 0
    total = 0
    seen_files = 0
    stack = [str(Path(path_str).resolve())]
    while stack:
        if cancel_check is not None and cancel_check():
            return 0
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if cancel_check is not None and cancel_check():
                        return 0
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                            seen_files += 1
                            if seen_files >= max_files:
                                return total
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def get_fixed_drives_usage() -> list[dict]:
    """Return sorted disk space usage for mounted fixed drives (zero subprocesses)."""
    import psutil

    drives: list[dict] = []
    seen: set[str] = set()
    try:
        parts = psutil.disk_partitions(all=False)
    except Exception:
        parts = []
    for part in parts:
        opts = (part.opts or "").lower()
        if "cdrom" in opts or not part.fstype:
            continue
        mp = str(part.mountpoint)
        key = mp.upper()
        if key in seen:
            continue
        seen.add(key)
        try:
            u = psutil.disk_usage(mp)
            if u.total <= 0:
                continue
            drives.append(
                {
                    "drive": mp.rstrip("\\/") + "\\",
                    "used_gb": round(u.used / (1024 ** 3), 1),
                    "total_gb": round(u.total / (1024 ** 3), 1),
                    "free_gb": round(u.free / (1024 ** 3), 1),
                    "percent": float(u.percent),
                }
            )
        except Exception:
            continue
    drives.sort(key=lambda d: d["drive"])
    return drives
