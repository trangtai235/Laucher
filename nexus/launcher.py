import os
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import psutil
from PyQt5.QtCore import QObject, QTimer, pyqtSignal

from .companion_apps import is_overwolf_subapp_args
from .database import GameDatabase
from .models import Game
from .telemetry import SessionTelemetrySampler

_GENERIC_DIR_NAMES = {
    "windows",
    "system32",
    "program files",
    "program files (x86)",
    "desktop",
    "downloads",
    "documents",
    "users",
    "steamapps",
    "common",
    "programdata",
}


def _is_specific_install_dir(path_str: str) -> bool:
    if not path_str:
        return False
    try:
        p = Path(path_str).resolve()
        parts = [pt.lower() for pt in p.parts if pt not in ("\\", "/")]
        if len(parts) <= 1:  # e.g., C:\
            return False
        if p.name.lower() in _GENERIC_DIR_NAMES:
            return False
        home = Path.home().resolve()
        if p == home or p == home / "Desktop" or p == home / "Downloads":
            return False
        return p.is_dir()
    except Exception:
        return False


def _find_pids_in_dir(install_dir: str) -> set[int]:
    pids: set[int] = set()
    if not _is_specific_install_dir(install_dir):
        return pids
    prefix = os.path.normcase(os.path.abspath(install_dir)).rstrip("\\/") + os.sep
    for proc in psutil.process_iter(["pid", "exe"]):
        try:
            exe = proc.info.get("exe")
            if exe:
                exe_norm = os.path.normcase(os.path.abspath(exe))
                if exe_norm.startswith(prefix):
                    pids.add(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return pids


def _apply_cpu_priority(pids: set[int], priority: str, already_applied: set[int]) -> None:
    prio_key = (priority or "normal").lower()
    if prio_key == "normal":
        return
    cls_map = {
        "above_normal": getattr(psutil, "ABOVE_NORMAL_PRIORITY_CLASS", None),
        "high": getattr(psutil, "HIGH_PRIORITY_CLASS", None),
    }
    prio_cls = cls_map.get(prio_key)
    if prio_cls is None:
        return
    for pid in pids:
        if pid in already_applied:
            continue
        try:
            psutil.Process(pid).nice(prio_cls)
            already_applied.add(pid)
        except Exception:
            continue


def _is_exe_running(exe_path: str) -> bool:
    target = os.path.normcase(os.path.abspath(exe_path))
    for proc in psutil.process_iter(["exe"]):
        try:
            pexe = proc.info.get("exe")
            if pexe and os.path.normcase(os.path.abspath(pexe)) == target:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return False


def _launch_companion_apps(companion_apps: list[dict]) -> list[tuple[int, bool]]:
    spawned: list[tuple[int, bool]] = []
    for item in companion_apps or []:
        if not isinstance(item, dict):
            continue
        raw_path = str(item.get("path") or "").strip()
        if not raw_path:
            continue
        raw_args = str(item.get("args") or "").strip()
        low = raw_path.lower()
        try:
            if low.startswith(("http://", "https://", "steam://", "overwolf://", "discord://")):
                os.startfile(raw_path)
                continue
            p = Path(raw_path)
            if not p.is_file():
                continue
            if p.suffix.lower() == ".lnk":
                os.startfile(str(p))
                continue
            # Do NOT skip Overwolf sub-apps (e.g. MetaTFT) just because OverwolfLauncher.exe is running
            if not is_overwolf_subapp_args(raw_args) and _is_exe_running(str(p)):
                continue
            cmd = [str(p)]
            if raw_args:
                try:
                    cmd.extend(shlex.split(raw_args, posix=False))
                except ValueError:
                    cmd.append(raw_args)
            proc = subprocess.Popen(cmd, cwd=str(p.parent))
            spawned.append((proc.pid, bool(item.get("auto_close", False))))
        except Exception:
            continue
    return spawned


@dataclass
class _TrackedSession:
    game_id: int
    title: str
    launch_type: str
    install_dir: str
    started_at_iso: str
    start_mono: float
    pids: set[int] = field(default_factory=set)
    detected_any: bool = False
    grace_seconds: float = 15.0
    last_seen_mono: float = 0.0
    exit_misses: int = 0
    popen: Optional[subprocess.Popen] = None
    cpu_priority: str = "normal"
    priority_applied_pids: set[int] = field(default_factory=set)
    companion_pids: list[tuple[int, bool]] = field(default_factory=list)
    sampler: Optional[SessionTelemetrySampler] = None


class GameLauncher(QObject):
    game_started = pyqtSignal(int, str)      # game_id, title
    game_stopped = pyqtSignal(int, int)      # game_id, duration_seconds
    playtime_tick = pyqtSignal(int, int)     # game_id, elapsed_seconds
    launch_failed = pyqtSignal(int, str)     # game_id, error_message
    session_telemetry_ready = pyqtSignal(int, dict)  # game_id, telemetry summary

    def __init__(self, db: GameDatabase, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.db = db
        self._sessions: dict[int, _TrackedSession] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._poll_sessions)

    def is_running(self, game_id: int) -> bool:
        return game_id in self._sessions

    def running_game_ids(self) -> set[int]:
        return set(self._sessions.keys())

    def get_elapsed_seconds(self, game_id: int) -> int:
        sess = self._sessions.get(game_id)
        if not sess:
            return 0
        return max(0, int(time.monotonic() - sess.start_mono))

    def launch_game(self, game: Game) -> bool:
        if game.id is None:
            return False
        if game.id in self._sessions:
            return True

        ltype = (game.launch_type or "exe").lower()
        exe = (game.executable_path or "").strip()
        if not exe:
            self.launch_failed.emit(game.id, "Đường dẫn khởi chạy trống.")
            return False

        now_mono = time.monotonic()
        started_iso = datetime.now().isoformat(timespec="seconds")
        pids: set[int] = set()
        grace = 15.0
        detected = False
        popen_handle: Optional[subprocess.Popen] = None

        try:
            if ltype == "exe":
                exe_path = Path(exe)
                if not exe_path.is_file():
                    self.launch_failed.emit(game.id, f"Không tìm thấy tệp: {exe}")
                    return False
                cmd = [str(exe_path)]
                if game.launch_args.strip():
                    try:
                        cmd.extend(shlex.split(game.launch_args, posix=False))
                    except ValueError:
                        cmd.append(game.launch_args.strip())
                cwd = game.working_dir if game.working_dir and Path(game.working_dir).is_dir() else str(exe_path.parent)
                popen_handle = subprocess.Popen(cmd, cwd=cwd)
                pids.add(popen_handle.pid)
                detected = True
                grace = 12.0
            elif ltype == "uri":
                os.startfile(exe)
                grace = 90.0 if _is_specific_install_dir(game.install_dir) else 3.0
            elif ltype == "uwp":
                subprocess.Popen(["explorer.exe", exe])
                grace = 90.0 if _is_specific_install_dir(game.install_dir) else 3.0
            elif ltype == "lnk":
                lnk_path = Path(exe)
                if not lnk_path.is_file():
                    self.launch_failed.emit(game.id, f"Không tìm thấy lối tắt: {exe}")
                    return False
                os.startfile(str(lnk_path))
                grace = 45.0 if _is_specific_install_dir(game.install_dir) else 3.0
            else:
                self.launch_failed.emit(game.id, f"Loại khởi chạy không hỗ trợ: {ltype}")
                return False
        except Exception as exc:
            self.launch_failed.emit(game.id, f"Không thể mở game: {exc}")
            return False

        companion_pids = _launch_companion_apps(game.companion_apps or [])
        applied_prio: set[int] = set()
        if pids and (game.cpu_priority or "normal") != "normal":
            _apply_cpu_priority(pids, game.cpu_priority, applied_prio)

        self._sessions[game.id] = _TrackedSession(
            game_id=game.id,
            title=game.title,
            launch_type=ltype,
            install_dir=game.install_dir or "",
            started_at_iso=started_iso,
            start_mono=now_mono,
            pids=pids,
            detected_any=detected,
            grace_seconds=grace,
            last_seen_mono=now_mono if detected else 0.0,
            popen=popen_handle,
            cpu_priority=game.cpu_priority or "normal",
            priority_applied_pids=applied_prio,
            companion_pids=companion_pids,
            sampler=SessionTelemetrySampler(sample_interval_s=8.0),
        )
        if not self._timer.isActive():
            self._timer.start()
        self.game_started.emit(game.id, game.title)
        return True

    def stop_tracking(self, game_id: int) -> None:
        sess = self._sessions.pop(game_id, None)
        if not sess:
            return
        self._finalize_session(sess)
        if not self._sessions and self._timer.isActive():
            self._timer.stop()

    def shutdown(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        for gid in list(self._sessions.keys()):
            sess = self._sessions.pop(gid)
            self._finalize_session(sess)

    def _finalize_session(self, sess: _TrackedSession) -> None:
        duration = max(0, int(time.monotonic() - sess.start_mono))
        # Avoid inflating playtime when URI/UWP had no install_dir to verify
        if not sess.detected_any:
            duration = 0
        for cpid, auto_close in sess.companion_pids:
            if not auto_close:
                continue
            try:
                psutil.Process(cpid).terminate()
            except Exception:
                pass
        ended_iso = datetime.now().isoformat(timespec="seconds")
        try:
            self.db.record_play_session(sess.game_id, sess.started_at_iso, ended_iso, duration)
        except Exception:
            pass
        if sess.sampler is not None and duration >= 15:
            try:
                tel = sess.sampler.finalize()
                if tel.get("samples", 0) > 0:
                    self.db.record_session_telemetry(
                        sess.game_id,
                        sess.started_at_iso,
                        duration,
                        avg_cpu=tel["avg_cpu"],
                        peak_cpu=tel["peak_cpu"],
                        peak_ram_pct=tel["peak_ram_pct"],
                        battery_start=tel["battery_start"],
                        battery_end=tel["battery_end"],
                        battery_drain=tel["battery_drain"],
                    )
                    self.session_telemetry_ready.emit(sess.game_id, tel)
            except Exception:
                pass
        self.game_stopped.emit(sess.game_id, duration)

    def _poll_sessions(self) -> None:
        now = time.monotonic()
        finished: list[int] = []
        for gid, sess in list(self._sessions.items()):
            if sess.popen is not None and sess.popen.poll() is not None:
                sess.pids.discard(sess.popen.pid)
                sess.popen = None
            alive_pids: set[int] = set()
            for pid in sess.pids:
                try:
                    p = psutil.Process(pid)
                    if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                        alive_pids.add(pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue

            if _is_specific_install_dir(sess.install_dir):
                dir_pids = _find_pids_in_dir(sess.install_dir)
                alive_pids.update(dir_pids)

            sess.pids = alive_pids
            elapsed = max(0, int(now - sess.start_mono))

            if alive_pids:
                sess.detected_any = True
                sess.last_seen_mono = now
                sess.exit_misses = 0
                if sess.cpu_priority != "normal":
                    _apply_cpu_priority(alive_pids, sess.cpu_priority, sess.priority_applied_pids)
                if sess.sampler is not None:
                    sess.sampler.maybe_sample(now)
                self.playtime_tick.emit(gid, elapsed)
            else:
                if not sess.detected_any:
                    if elapsed >= sess.grace_seconds:
                        finished.append(gid)
                    else:
                        self.playtime_tick.emit(gid, elapsed)
                else:
                    # Wait briefly in case a launcher swaps PIDs
                    sess.exit_misses += 1
                    since_seen = now - sess.last_seen_mono
                    if since_seen >= min(sess.grace_seconds, 8.0) and sess.exit_misses >= 2:
                        finished.append(gid)
                    else:
                        self.playtime_tick.emit(gid, elapsed)

        for gid in finished:
            sess = self._sessions.pop(gid, None)
            if sess:
                self._finalize_session(sess)

        if not self._sessions and self._timer.isActive():
            self._timer.stop()
