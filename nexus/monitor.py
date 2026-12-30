from typing import Optional

import psutil
from PyQt5.QtCore import QObject, QTimer, pyqtSignal

from .models import SystemStats


class SystemMonitor(QObject):
    stats_updated = pyqtSignal(object)  # SystemStats

    def __init__(self, interval_ms: int = 3000, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.sample)
        # Prime cpu_percent baseline so first real sample is meaningful
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def start(self) -> None:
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
        self.stats_updated.emit(stats)
        return stats
