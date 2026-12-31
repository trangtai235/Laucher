import time
from typing import Optional

import psutil


class SessionTelemetrySampler:
    """Lightweight Anti-Cheat-safe session sampler using psutil only (zero injection)."""

    def __init__(self, sample_interval_s: float = 8.0):
        self._interval_s = max(2.0, float(sample_interval_s))
        self._last_sample_mono = 0.0
        self._cpu_samples: list[float] = []
        self._peak_ram_pct = 0.0
        self._batt_start: Optional[int] = None
        self._batt_end: Optional[int] = None
        # Prime cpu_percent delta counter without blocking
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass
        self._sample_battery(initial=True)

    def _sample_battery(self, initial: bool = False) -> None:
        try:
            batt = psutil.sensors_battery()
            if batt is not None:
                pct = int(round(batt.percent))
                if initial and self._batt_start is None:
                    self._batt_start = pct
                self._batt_end = pct
        except Exception:
            pass

    def maybe_sample(self, now_mono: Optional[float] = None) -> bool:
        now = time.monotonic() if now_mono is None else float(now_mono)
        if self._last_sample_mono > 0.0 and (now - self._last_sample_mono) < self._interval_s:
            return False
        self._last_sample_mono = now
        try:
            cpu = float(psutil.cpu_percent(interval=None))
            if 0.0 <= cpu <= 100.0:
                self._cpu_samples.append(cpu)
                if len(self._cpu_samples) > 3600:
                    # Keep bounded memory on marathon sessions
                    del self._cpu_samples[:1800]
        except Exception:
            pass
        try:
            ram_pct = float(psutil.virtual_memory().percent)
            if ram_pct > self._peak_ram_pct:
                self._peak_ram_pct = ram_pct
        except Exception:
            pass
        self._sample_battery(initial=False)
        return True

    def finalize(self) -> dict:
        self._sample_battery(initial=False)
        avg_cpu = sum(self._cpu_samples) / len(self._cpu_samples) if self._cpu_samples else 0.0
        peak_cpu = max(self._cpu_samples) if self._cpu_samples else 0.0
        drain = None
        if self._batt_start is not None and self._batt_end is not None:
            drain = max(0, self._batt_start - self._batt_end)
        return {
            "avg_cpu": round(avg_cpu, 1),
            "peak_cpu": round(peak_cpu, 1),
            "peak_ram_pct": round(self._peak_ram_pct, 1),
            "battery_start": self._batt_start,
            "battery_end": self._batt_end,
            "battery_drain": drain,
            "samples": len(self._cpu_samples),
        }
