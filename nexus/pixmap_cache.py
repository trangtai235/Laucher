import os
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from PIL import Image
from PyQt5.QtCore import QObject, QRunnable, Qt, QThreadPool, pyqtSignal
from PyQt5.QtGui import QImage, QPixmap

_MIN_FILE_BYTES = 64
_MIN_DIM = 16


def _decode_scaled_qimage(path_str: str, target_w: int, target_h: int) -> Optional[QImage]:
    try:
        p = Path(path_str)
        if not p.is_file() or p.stat().st_size < _MIN_FILE_BYTES:
            return None
        with Image.open(p) as im:
            w, h = im.size
            if w < _MIN_DIM or h < _MIN_DIM:
                return None
            # Keep generous 2x cap for crisp HiDPI scaling without wasting RAM
            cap_w = max(64, int(target_w * 1.6))
            cap_h = max(64, int(target_h * 1.6))
            rgba = im.convert("RGBA")
            if rgba.width > cap_w or rgba.height > cap_h:
                rgba.thumbnail((cap_w, cap_h), Image.Resampling.LANCZOS)
            raw = rgba.tobytes("raw", "RGBA")
            return QImage(raw, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()
    except Exception:
        return None


class _DecodeSignals(QObject):
    finished = pyqtSignal(tuple, str, object)  # cache_key, path_str, QImage | None


class _DecodeTask(QRunnable):
    def __init__(self, key: tuple, path_str: str, target_w: int, target_h: int, signals: _DecodeSignals):
        super().__init__()
        self.key = key
        self.path_str = path_str
        self.target_w = target_w
        self.target_h = target_h
        self.signals = signals

    def run(self):
        qimg = _decode_scaled_qimage(self.path_str, self.target_w, self.target_h)
        try:
            self.signals.finished.emit(self.key, self.path_str, qimg)
        except RuntimeError:
            pass


class PixmapCache(QObject):
    """Bounded LRU scaled QPixmap cache with off-thread Pillow decoding."""

    image_ready = pyqtSignal(str)

    def __init__(
        self,
        max_bytes: int = 48 * 1024 * 1024,
        max_items: int = 260,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self._max_bytes = max_bytes
        self._max_items = max_items
        self._entries: OrderedDict[tuple, tuple[QPixmap, int]] = OrderedDict()
        self._total_bytes = 0
        self._inflight: set[tuple] = set()
        self._failed: set[tuple] = set()
        self._pool = QThreadPool.globalInstance()
        self._signals = _DecodeSignals(self)
        self._signals.finished.connect(self._on_decoded)

    @staticmethod
    def _make_key(path_str: str, target_w: int, target_h: int) -> Optional[tuple]:
        if not path_str:
            return None
        try:
            st = os.stat(path_str)
            if st.st_size < _MIN_FILE_BYTES:
                return None
            return (os.path.normcase(path_str), st.st_mtime_ns, int(target_w), int(target_h))
        except OSError:
            return None

    def _put(self, key: tuple, pm: QPixmap) -> None:
        size_bytes = pm.width() * pm.height() * 4
        if key in self._entries:
            _, old_bytes = self._entries.pop(key)
            self._total_bytes -= old_bytes
        self._entries[key] = (pm, size_bytes)
        self._total_bytes += size_bytes
        self._evict()

    def _evict(self) -> None:
        while self._entries and (len(self._entries) > self._max_items or self._total_bytes > self._max_bytes):
            _, (_, b) = self._entries.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - b)

    def _on_decoded(self, key: tuple, path_str: str, qimg) -> None:
        self._inflight.discard(key)
        if qimg is None or qimg.isNull():
            self._failed.add(key)
            return
        pm = QPixmap.fromImage(qimg)
        if pm.isNull():
            self._failed.add(key)
            return
        self._put(key, pm)
        self.image_ready.emit(path_str)

    def get_sync(self, path_str: Optional[str], target_w: int = 200, target_h: int = 300) -> Optional[QPixmap]:
        if not path_str:
            return None
        key = self._make_key(path_str, target_w, target_h)
        if key is None or key in self._failed:
            return None
        if key in self._entries:
            self._entries.move_to_end(key)
            return self._entries[key][0]
        qimg = _decode_scaled_qimage(path_str, target_w, target_h)
        if qimg is None or qimg.isNull():
            self._failed.add(key)
            return None
        pm = QPixmap.fromImage(qimg)
        if pm.isNull():
            self._failed.add(key)
            return None
        self._put(key, pm)
        return pm

    def get_or_request(self, path_str: Optional[str], target_w: int = 200, target_h: int = 300) -> Optional[QPixmap]:
        if not path_str:
            return None
        key = self._make_key(path_str, target_w, target_h)
        if key is None or key in self._failed:
            return None
        if key in self._entries:
            self._entries.move_to_end(key)
            return self._entries[key][0]
        if key not in self._inflight:
            self._inflight.add(key)
            task = _DecodeTask(key, path_str, target_w, target_h, self._signals)
            self._pool.start(task)
        return None

    def invalidate(self, path_str: str) -> None:
        if not path_str:
            return
        norm = os.path.normcase(path_str)
        for k in [k for k in self._entries if k[0] == norm]:
            _, b = self._entries.pop(k)
            self._total_bytes = max(0, self._total_bytes - b)
        self._failed = {k for k in self._failed if k[0] != norm}

    def trim_to(self, fraction: float = 0.35) -> None:
        fraction = max(0.0, min(1.0, fraction))
        target_items = int(len(self._entries) * fraction)
        while len(self._entries) > target_items:
            _, (_, b) = self._entries.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - b)

    def clear(self) -> None:
        self._entries.clear()
        self._failed.clear()
        self._total_bytes = 0

    def stats(self) -> dict:
        return {
            "count": len(self._entries),
            "bytes": self._total_bytes,
            "mb": round(self._total_bytes / (1024 * 1024), 2),
            "inflight": len(self._inflight),
        }


_singleton_cache: Optional[PixmapCache] = None


def get_pixmap_cache() -> PixmapCache:
    global _singleton_cache
    if _singleton_cache is None:
        _singleton_cache = PixmapCache()
    return _singleton_cache
