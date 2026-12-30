import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import requests

from . import APP_VERSION, GITHUB_REPO

_VERSION_NUM_RE = re.compile(r"\d+")


@dataclass
class ReleaseInfo:
    version: str
    tag_name: str
    name: str
    body: str
    html_url: str
    published_at: str = ""
    installer_url: str = ""
    installer_name: str = ""
    installer_size: int = 0
    portable_url: str = ""
    portable_name: str = ""
    portable_size: int = 0
    sha256sums_url: str = ""


def parse_version(version_str: str) -> tuple[int, ...]:
    if not version_str:
        return (0,)
    # Drop pre-release suffix like "-beta" before extracting numeric tuple
    core = version_str.strip().lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    nums = [int(x) for x in _VERSION_NUM_RE.findall(core)]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    lv = list(parse_version(latest))
    cv = list(parse_version(current))
    max_len = max(len(lv), len(cv))
    lv.extend([0] * (max_len - len(lv)))
    cv.extend([0] * (max_len - len(cv)))
    return tuple(lv) > tuple(cv)


def select_release_assets(assets: list[dict]) -> dict:
    out = {
        "installer_url": "",
        "installer_name": "",
        "installer_size": 0,
        "portable_url": "",
        "portable_name": "",
        "portable_size": 0,
        "sha256sums_url": "",
    }
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        url = str(asset.get("browser_download_url") or "").strip()
        size = int(asset.get("size") or 0)
        low = name.lower()
        if not name or not url:
            continue
        if low.endswith(".exe") and ("setup" in low or "installer" in low or not out["installer_url"]):
            out["installer_url"] = url
            out["installer_name"] = name
            out["installer_size"] = size
        elif low.endswith(".zip") and ("portable" in low or not out["portable_url"]):
            out["portable_url"] = url
            out["portable_name"] = name
            out["portable_size"] = size
        elif low == "sha256sums.txt" or "sha256" in low:
            out["sha256sums_url"] = url
    return out


def check_latest_release(repo: str = GITHUB_REPO, timeout: float = 8.0) -> Optional[ReleaseInfo]:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"NexusGameLauncher/{APP_VERSION}",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    data = resp.json()
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None
    picked = select_release_assets(data.get("assets") or [])
    return ReleaseInfo(
        version=tag.lstrip("vV"),
        tag_name=tag,
        name=str(data.get("name") or tag).strip(),
        body=str(data.get("body") or "").strip(),
        html_url=str(data.get("html_url") or f"https://github.com/{repo}/releases").strip(),
        published_at=str(data.get("published_at") or "").strip(),
        **picked,
    )


def parse_sha256sums(text: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest = parts[0].strip().lower()
        filename = parts[-1].strip().lstrip("*").replace("\\", "/").split("/")[-1].lower()
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            mapping[filename] = digest
    return mapping


def fetch_sha256sums(url: str, timeout: float = 8.0) -> dict[str, str]:
    if not url:
        return {}
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": f"NexusGameLauncher/{APP_VERSION}"})
        if resp.status_code == 200:
            return parse_sha256sums(resp.text)
    except Exception:
        pass
    return {}


def verify_file_sha256(file_path: Path, expected_hex: str) -> bool:
    if not file_path.is_file() or not expected_hex:
        return False
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower() == expected_hex.strip().lower()


def download_release_file(
    url: str,
    dest_path: Path,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    timeout: float = 20.0,
) -> Path:
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".dl_", suffix=dest_path.suffix, dir=str(dest_path.parent))
    downloaded = 0
    try:
        with os.fdopen(fd, "wb") as out_f:
            with requests.get(
                url,
                stream=True,
                timeout=timeout,
                headers={"User-Agent": f"NexusGameLauncher/{APP_VERSION}"},
            ) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or 0)
                for chunk in resp.iter_content(chunk_size=65536):
                    if cancel_check and cancel_check():
                        raise RuntimeError("Đã hủy tải xuống.")
                    if not chunk:
                        continue
                    out_f.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        progress_cb(downloaded, total)
        os.replace(tmp_name, dest_path)
        return dest_path
    except Exception:
        try:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
        except OSError:
            pass
        raise


def apply_installer_update(installer_path: Path) -> bool:
    if not installer_path.is_file():
        return False
    try:
        subprocess.Popen(
            [str(installer_path), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
            cwd=str(installer_path.parent),
        )
        return True
    except Exception:
        return False


def apply_portable_update(zip_path: Path, app_dir: Path, current_pid: int) -> bool:
    if not zip_path.is_file() or not app_dir.is_dir():
        return False
    try:
        stage_dir = Path(tempfile.mkdtemp(prefix="nexus_upd_"))
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(stage_dir)

        # If archive wraps files inside a single top folder, unwrap it cleanly
        entries = list(stage_dir.iterdir())
        src_root = entries[0] if (len(entries) == 1 and entries[0].is_dir()) else stage_dir

        # Remove data/ and portable.flag from staged payload so user data is never touched
        staged_data = src_root / "data"
        if staged_data.exists():
            shutil.rmtree(staged_data, ignore_errors=True)
        staged_flag = src_root / "portable.flag"
        if staged_flag.is_file():
            staged_flag.unlink()

        exe_name = "NexusGameLauncher.exe"
        bat_path = Path(tempfile.gettempdir()) / f"nexus_portable_update_{current_pid}.bat"
        bat_content = (
            "@echo off\r\n"
            ":waitloop\r\n"
            f'tasklist /FI "PID eq {current_pid}" | findstr /R /C:"\\<{current_pid}\\>" >nul\r\n'
            "if not errorlevel 1 (\r\n"
            "  timeout /t 1 /nobreak >nul\r\n"
            "  goto waitloop\r\n"
            ")\r\n"
            f'xcopy "{src_root}\\*" "{app_dir}\\" /E /Y /I /Q >nul\r\n'
            f'if exist "{app_dir}\\{exe_name}" start "" "{app_dir}\\{exe_name}"\r\n'
            f'rmdir /S /Q "{stage_dir}" >nul 2>&1\r\n'
            'del "%~f0" >nul 2>&1\r\n'
        )
        bat_path.write_text(bat_content, encoding="utf-8")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["cmd.exe", "/c", str(bat_path)], creationflags=creationflags)
        return True
    except Exception:
        return False


def is_git_checkout(repo_dir: Path) -> bool:
    return (Path(repo_dir) / ".git").is_dir()


def git_pull_update(repo_dir: Path, timeout: float = 30.0) -> tuple[bool, str]:
    if not is_git_checkout(repo_dir):
        return False, "Thư mục hiện tại không phải bản git repository."
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["git", "pull", "--ff-only", "origin", "main"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if proc.returncode == 0:
            if "already up to date" in out.lower():
                return True, "Mã nguồn đã ở phiên bản mới nhất trên GitHub."
            return True, f"Đã cập nhật mã nguồn thành công!\n{out}"
        return False, f"Không thể tự động pull:\n{out}"
    except Exception as exc:
        return False, f"Lỗi khi chạy git pull: {exc}"
