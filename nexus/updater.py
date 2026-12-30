import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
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
    zipball_url: str = ""


@dataclass
class GitUpdateInfo:
    is_git: bool = False
    branch: str = "main"
    local_sha: str = ""
    remote_sha: str = ""
    behind_count: int = 0
    commits: list[str] = field(default_factory=list)
    dirty: bool = False
    error: str = ""


@dataclass
class UpdateCheckResult:
    current_version: str = APP_VERSION
    release: Optional[ReleaseInfo] = None
    has_release_update: bool = False
    git_info: Optional[GitUpdateInfo] = None
    error: str = ""
    checked_at: str = ""

    @property
    def has_update(self) -> bool:
        return bool(self.has_release_update or (self.git_info and self.git_info.behind_count > 0))

    @property
    def badge_label(self) -> str:
        if self.has_release_update and self.release:
            return f"v{self.release.version}"
        if self.git_info and self.git_info.behind_count > 0:
            return f"+{self.git_info.behind_count} mới"
        return f"v{self.current_version}"


def get_install_mode(app_root: Path, is_frozen: bool, is_portable: bool) -> str:
    if is_frozen:
        return "portable" if is_portable else "installer"
    if is_git_checkout(app_root):
        return "git"
    return "source"


def get_install_mode_label(mode: str) -> str:
    return {
        "installer": "Bản cài đặt Windows",
        "portable": "Bản Portable",
        "git": "Mã nguồn (Git)",
        "source": "Mã nguồn",
    }.get(mode, "Mã nguồn")


def _format_network_error(exc: Exception) -> str:
    if isinstance(exc, requests.exceptions.Timeout):
        return "Kết nối GitHub bị quá thời gian chờ. Vui lòng thử lại."
    if isinstance(exc, requests.exceptions.HTTPError):
        resp = getattr(exc, "response", None)
        status = getattr(resp, "status_code", None)
        if status == 403:
            return "GitHub tạm giới hạn lượt kiểm tra (Rate limit). Vui lòng thử lại sau ít phút."
        if status == 404:
            return "Không tìm thấy repository hoặc bản phát hành trên GitHub."
        return f"Lỗi phản hồi từ GitHub (HTTP {status or '?'})."
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "Không thể kết nối GitHub. Vui lòng kiểm tra Internet / DNS."
    msg = str(exc).strip()
    if "getaddrinfo" in msg.lower() or "could not resolve" in msg.lower():
        return "Không thể phân giải địa chỉ GitHub. Vui lòng kiểm tra kết nối mạng."
    return msg or "Lỗi không xác định khi kiểm tra cập nhật."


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


def _parse_release_payload(data: dict, repo: str) -> Optional[ReleaseInfo]:
    if not isinstance(data, dict):
        return None
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None
    picked = select_release_assets(data.get("assets") or [])
    zipball_url = str(data.get("zipball_url") or "").strip()
    if not zipball_url:
        zipball_url = f"https://github.com/{repo}/archive/refs/tags/{tag}.zip"
    return ReleaseInfo(
        version=tag.lstrip("vV"),
        tag_name=tag,
        name=str(data.get("name") or tag).strip(),
        body=str(data.get("body") or "").strip(),
        html_url=str(data.get("html_url") or f"https://github.com/{repo}/releases").strip(),
        published_at=str(data.get("published_at") or "").strip(),
        zipball_url=zipball_url,
        **picked,
    )


def check_latest_release(repo: str = GITHUB_REPO, timeout: float = 8.0) -> Optional[ReleaseInfo]:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"NexusGameLauncher/{APP_VERSION}",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code == 404:
        fallback_url = f"https://api.github.com/repos/{repo}/releases?per_page=5"
        fb_resp = requests.get(fallback_url, headers=headers, timeout=timeout)
        if fb_resp.status_code == 404:
            return None
        fb_resp.raise_for_status()
        items = fb_resp.json()
        if not isinstance(items, list):
            return None
        for item in items:
            if isinstance(item, dict) and not item.get("draft"):
                parsed = _parse_release_payload(item, repo)
                if parsed is not None:
                    return parsed
        return None
    resp.raise_for_status()
    return _parse_release_payload(resp.json(), repo)


def fetch_release_history(
    repo: str = GITHUB_REPO,
    limit: int = 8,
    timeout: float = 8.0,
) -> list[ReleaseInfo]:
    url = f"https://api.github.com/repos/{repo}/releases?per_page={int(max(1, min(20, limit)))}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"NexusGameLauncher/{APP_VERSION}",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code == 404:
        return []
    resp.raise_for_status()
    items = resp.json()
    if not isinstance(items, list):
        return []
    history: list[ReleaseInfo] = []
    for item in items:
        if isinstance(item, dict) and not item.get("draft"):
            parsed = _parse_release_payload(item, repo)
            if parsed is not None:
                history.append(parsed)
    return history


def _run_git(repo_dir: Path, args: list[str], timeout: float = 12.0) -> subprocess.CompletedProcess:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=creationflags,
    )


def check_git_updates(repo_dir: Path, branch: str = "", timeout: float = 12.0) -> GitUpdateInfo:
    repo_dir = Path(repo_dir)
    if not is_git_checkout(repo_dir):
        return GitUpdateInfo(is_git=False)

    info = GitUpdateInfo(is_git=True, branch=branch or "main")
    try:
        if not branch:
            br_proc = _run_git(repo_dir, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=min(timeout, 6.0))
            br_out = (br_proc.stdout or "").strip()
            if br_proc.returncode == 0 and br_out and br_out != "HEAD":
                info.branch = br_out
            else:
                info.branch = "main"

        fetch_proc = _run_git(repo_dir, ["fetch", "--quiet", "origin", info.branch], timeout=timeout)
        if fetch_proc.returncode != 0:
            err_txt = ((fetch_proc.stderr or "") + " " + (fetch_proc.stdout or "")).strip()
            info.error = _format_network_error(RuntimeError(err_txt or "Không thể fetch từ origin."))
            return info

        local_proc = _run_git(repo_dir, ["rev-parse", "--short", "HEAD"], timeout=5.0)
        if local_proc.returncode == 0:
            info.local_sha = (local_proc.stdout or "").strip()

        remote_ref = f"origin/{info.branch}"
        remote_proc = _run_git(repo_dir, ["rev-parse", "--short", remote_ref], timeout=5.0)
        if remote_proc.returncode == 0:
            info.remote_sha = (remote_proc.stdout or "").strip()

        rev_proc = _run_git(repo_dir, ["rev-list", "--count", f"HEAD..{remote_ref}"], timeout=5.0)
        if rev_proc.returncode == 0:
            raw_cnt = (rev_proc.stdout or "").strip()
            info.behind_count = int(raw_cnt) if raw_cnt.isdigit() else 0

        if info.behind_count > 0:
            log_proc = _run_git(
                repo_dir,
                ["log", "--pretty=format:%h %s", "-n", "20", f"HEAD..{remote_ref}"],
                timeout=6.0,
            )
            if log_proc.returncode == 0:
                info.commits = [ln.strip() for ln in (log_proc.stdout or "").splitlines() if ln.strip()]

        st_proc = _run_git(repo_dir, ["status", "--porcelain", "--untracked-files=no"], timeout=5.0)
        if st_proc.returncode == 0:
            info.dirty = bool((st_proc.stdout or "").strip())
        return info
    except subprocess.TimeoutExpired:
        info.error = "Kiểm tra Git bị quá thời gian chờ."
        return info
    except FileNotFoundError:
        info.error = "Không tìm thấy lệnh git trên máy."
        return info
    except Exception as exc:
        info.error = _format_network_error(exc)
        return info


def check_for_updates(
    app_root: Path,
    is_frozen: bool,
    repo: str = GITHUB_REPO,
    timeout: float = 8.0,
) -> UpdateCheckResult:
    checked_at = datetime.now().strftime("%H:%M:%S %d/%m/%Y")
    release: Optional[ReleaseInfo] = None
    rel_err = ""
    try:
        release = check_latest_release(repo=repo, timeout=timeout)
    except Exception as exc:
        rel_err = _format_network_error(exc)

    has_release_update = bool(release and is_newer_version(release.version, APP_VERSION))

    git_info: Optional[GitUpdateInfo] = None
    if not is_frozen and is_git_checkout(app_root):
        git_info = check_git_updates(app_root, timeout=max(timeout, 10.0))

    err = ""
    if is_frozen:
        err = rel_err
    elif rel_err and (git_info is None or bool(git_info.error)):
        err = rel_err or (git_info.error if git_info else "")

    return UpdateCheckResult(
        current_version=APP_VERSION,
        release=release,
        has_release_update=has_release_update,
        git_info=git_info,
        error=err,
        checked_at=checked_at,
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


def _is_in_temp_dir(path: Path) -> bool:
    try:
        resolved = path.resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        resolved.relative_to(temp_root)
        return True
    except Exception:
        return False


def _bat_wait_block(current_pid: int) -> str:
    return (
        "@echo off\r\n"
        ":waitloop\r\n"
        f'tasklist /FI "PID eq {current_pid}" | findstr /R /C:"\\<{current_pid}\\>" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  ping -n 2 127.0.0.1 >nul\r\n"
        "  goto waitloop\r\n"
        ")\r\n"
        "ping -n 2 127.0.0.1 >nul\r\n"
    )


def build_relaunch_command(
    app_root: Path,
    is_frozen: bool,
    executable: str,
    current_pid: Optional[int] = None,
) -> list[str]:
    if is_frozen:
        cmd = [str(executable)]
    else:
        exe_path = Path(executable)
        chosen = exe_path
        if exe_path.name.lower() == "python.exe":
            pythonw = exe_path.with_name("pythonw.exe")
            if pythonw.is_file():
                chosen = pythonw
        cmd = [str(chosen), str(Path(app_root) / "main.py")]
    if current_pid is not None:
        cmd.extend(["--wait-pid", str(current_pid)])
    return cmd


def relaunch_app(app_root: Path, current_pid: Optional[int] = None) -> bool:
    try:
        from .config import IS_FROZEN

        cmd = build_relaunch_command(app_root, IS_FROZEN, sys.executable, current_pid=current_pid)
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if not IS_FROZEN and Path(cmd[0]).name.lower() != "pythonw.exe":
            flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            cmd,
            cwd=str(app_root),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
        return True
    except Exception:
        return False


def apply_installer_update(
    installer_path: Path,
    current_pid: Optional[int] = None,
    relaunch_exe: Optional[Path] = None,
) -> bool:
    installer_path = Path(installer_path)
    if not installer_path.is_file():
        return False
    if current_pid is None:
        try:
            subprocess.Popen(
                [str(installer_path), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                cwd=str(installer_path.parent),
            )
            return True
        except Exception:
            return False

    try:
        fallback_exe = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Nexus Game Launcher" / "NexusGameLauncher.exe"
        target_exe = Path(relaunch_exe) if relaunch_exe else fallback_exe
        cleanup_line = f'del /F /Q "{installer_path}" >nul 2>&1\r\n' if _is_in_temp_dir(installer_path) else ""
        launch_block = (
            f'if exist "{target_exe}" (\r\n'
            f'  start "" "{target_exe}"\r\n'
            f') else if exist "{fallback_exe}" (\r\n'
            f'  start "" "{fallback_exe}"\r\n'
            ")\r\n"
        )
        bat_path = Path(tempfile.gettempdir()) / f"nexus_installer_update_{current_pid}.bat"
        bat_content = (
            _bat_wait_block(current_pid)
            + f'start "" /wait "{installer_path}" /SILENT /NORESTART /CLOSEAPPLICATIONS /SUPPRESSMSGBOXES\r\n'
            + launch_block
            + cleanup_line
            + 'del "%~f0" >nul 2>&1\r\n'
        )
        bat_path.write_text(bat_content, encoding="utf-8")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["cmd.exe", "/c", str(bat_path)], creationflags=creationflags)
        return True
    except Exception:
        return False


def apply_portable_update(zip_path: Path, app_dir: Path, current_pid: int) -> bool:
    zip_path = Path(zip_path)
    app_dir = Path(app_dir)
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
        cleanup_zip = f'del /F /Q "{zip_path}" >nul 2>&1\r\n' if _is_in_temp_dir(zip_path) else ""
        bat_path = Path(tempfile.gettempdir()) / f"nexus_portable_update_{current_pid}.bat"
        bat_content = (
            _bat_wait_block(current_pid)
            + f'xcopy "{src_root}\\*" "{app_dir}\\" /E /Y /I /Q >nul\r\n'
            + f'if exist "{app_dir}\\{exe_name}" start "" "{app_dir}\\{exe_name}"\r\n'
            + cleanup_zip
            + f'rmdir /S /Q "{stage_dir}" >nul 2>&1\r\n'
            + 'del "%~f0" >nul 2>&1\r\n'
        )
        bat_path.write_text(bat_content, encoding="utf-8")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["cmd.exe", "/c", str(bat_path)], creationflags=creationflags)
        return True
    except Exception:
        return False


def apply_source_zip_update(zip_path: Path, app_dir: Path, current_pid: int) -> bool:
    zip_path = Path(zip_path)
    app_dir = Path(app_dir)
    if not zip_path.is_file() or not app_dir.is_dir():
        return False
    try:
        stage_dir = Path(tempfile.mkdtemp(prefix="nexus_src_upd_"))
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(stage_dir)

        entries = list(stage_dir.iterdir())
        src_root = entries[0] if (len(entries) == 1 and entries[0].is_dir()) else stage_dir

        # Never overwrite user data or local git metadata
        for protected in ("data", ".git"):
            target = src_root / protected
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            elif target.is_file():
                target.unlink()

        relaunch_cmd = build_relaunch_command(app_dir, is_frozen=False, executable=sys.executable, current_pid=None)
        quoted_args = " ".join(f'"{part}"' for part in relaunch_cmd)
        cleanup_zip = f'del /F /Q "{zip_path}" >nul 2>&1\r\n' if _is_in_temp_dir(zip_path) else ""
        bat_path = Path(tempfile.gettempdir()) / f"nexus_source_update_{current_pid}.bat"
        bat_content = (
            _bat_wait_block(current_pid)
            + f'xcopy "{src_root}\\*" "{app_dir}\\" /E /Y /I /Q >nul\r\n'
            + f'start "" {quoted_args}\r\n'
            + cleanup_zip
            + f'rmdir /S /Q "{stage_dir}" >nul 2>&1\r\n'
            + 'del "%~f0" >nul 2>&1\r\n'
        )
        bat_path.write_text(bat_content, encoding="utf-8")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["cmd.exe", "/c", str(bat_path)], creationflags=creationflags)
        return True
    except Exception:
        return False


def is_git_checkout(repo_dir: Path) -> bool:
    return (Path(repo_dir) / ".git").is_dir()


def git_pull_update(repo_dir: Path, branch: str = "", timeout: float = 30.0) -> tuple[bool, str]:
    repo_dir = Path(repo_dir)
    if not is_git_checkout(repo_dir):
        return False, "Thư mục hiện tại không phải bản git repository."
    try:
        target_branch = branch.strip()
        if not target_branch:
            br_proc = _run_git(repo_dir, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=6.0)
            br_out = (br_proc.stdout or "").strip()
            target_branch = br_out if (br_proc.returncode == 0 and br_out and br_out != "HEAD") else "main"

        proc = _run_git(repo_dir, ["pull", "--ff-only", "origin", target_branch], timeout=timeout)
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        low = out.lower()
        if proc.returncode == 0:
            if "already up to date" in low:
                return True, "Mã nguồn đã ở phiên bản mới nhất trên GitHub."
            return True, f"Đã cập nhật mã nguồn thành công!\n{out}"
        if "local changes" in low or "would be overwritten" in low:
            return False, "Có thay đổi cục bộ chưa commit đang chặn cập nhật. Hãy commit hoặc stash trước khi cập nhật.\n" + out
        if "not possible to fast-forward" in low:
            return False, "Nhánh hiện tại đã tách khỏi origin/" + target_branch + ", không thể tự động fast-forward.\n" + out
        return False, f"Không thể tự động pull:\n{out}"
    except Exception as exc:
        return False, f"Lỗi khi chạy git pull: {exc}"
