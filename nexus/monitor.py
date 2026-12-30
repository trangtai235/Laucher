from typing import Optional

import psutil
from PyQt5.QtCore import QObject, QTimer, pyqtSignal

from .models import SystemStats


class SystemMonitor(QObject):
    stats_updated = pyqtSignal(object)  # SystemStats

    def __init__(self, interval_ms: int = 3000, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._enabled = True
        self._proc = psutil.Process()
        self._timer = QTimer(self)
        self._timer.setInterval(max(1000, int(interval_ms)))
        self._timer.timeout.connect(self.sample)
        # Prime cpu_percent baseline so first real sample is meaningful
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def set_interval(self, interval_ms: int) -> None:
        self._timer.setInterval(max(1000, int(interval_ms)))

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if self._enabled:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        if not self._enabled:
            return
        self.sample()
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        if self._timer.isActive():
            self._timer.stop()

    def sample(self) -> SystemStats:
        stats = SystemStats()
        try:
            stats.cpu_percent = float(psutil.cpu_percent(interval=None))
        except Exception:
            stats.cpu_percent = 0.0
        try:
            mem = psutil.virtual_memory()
            stats.ram_percent = float(mem.percent)
            stats.ram_used_gb = mem.used / (1024 ** 3)
            stats.ram_total_gb = mem.total / (1024 ** 3)
        except Exception:
            pass
        try:
            batt = psutil.sensors_battery()
            if batt is not None:
                stats.battery_percent = int(round(batt.percent))
                stats.battery_plugged = bool(batt.power_plugged)
        except Exception:
            pass
        try:
            stats.app_ram_mb = round(self._proc.memory_info().rss / (1024 * 1024), 1)
        except Exception:
            stats.app_ram_mb = 0.0
        self.stats_updated.emit(stats)
        return stats
