import os
from collections import OrderedDict
from typing import Optional

from PyQt5.QtCore import QObject, QRunnable, QSize, QThreadPool, pyqtSignal
from PyQt5.QtGui import QImage, QImageReader, QPixmap, QPixmapCache

_MIN_FILE_BYTES = 64
_MIN_DIM = 16


def _decode_scaled_qimage(
    path_str: str,
    target_w: int,
    target_h: int,
    scale_factor: float = 1.2,
    fast_resample: bool = False,
) -> Optional[QImage]:
    try:
        st = os.stat(path_str)
        if st.st_size < _MIN_FILE_BYTES:
            return None
        reader = QImageReader(path_str)
        reader.setAutoTransform(True)
        sz = reader.size()
        w, h = sz.width(), sz.height()
        if w > 0 and h > 0:
            if w < _MIN_DIM or h < _MIN_DIM:
                return None
            cap_w = max(48, int(round(target_w * scale_factor)))
            cap_h = max(48, int(round(target_h * scale_factor)))
            if w > cap_w or h > cap_h:
                ratio = min(cap_w / float(w), cap_h / float(h))
                reader.setScaledSize(QSize(max(1, int(round(w * ratio))), max(1, int(round(h * ratio)))))
        qimg = reader.read()
        if qimg.isNull():
            # Fallback to Pillow only if Qt image plugins miss this format (e.g. certain WebP/CMYK)
            from PIL import Image

            with Image.open(path_str) as im:
                iw, ih = im.size
                if iw < _MIN_DIM or ih < _MIN_DIM:
                    return None
                cap_w = max(48, int(round(target_w * scale_factor)))
                cap_h = max(48, int(round(target_h * scale_factor)))
                if im.format == "JPEG" and (iw > cap_w or ih > cap_h):
                    im.draft("RGB", (cap_w, cap_h))
                has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
                work = im.convert("RGBA" if has_alpha else "RGB")
                if work.width > cap_w or work.height > cap_h:
                    work.thumbnail(
                        (cap_w, cap_h),
                        Image.Resampling.BILINEAR if fast_resample else Image.Resampling.LANCZOS,
                    )
                if has_alpha:
                    raw = work.tobytes("raw", "RGBA")
                    return QImage(raw, work.width, work.height, work.width * 4, QImage.Format_RGBA8888).copy()
                raw = work.tobytes("raw", "RGB")
                return QImage(raw, work.width, work.height, work.width * 3, QImage.Format_RGB888).copy()

        if qimg.width() < _MIN_DIM or qimg.height() < _MIN_DIM:
            return None
        if qimg.hasAlphaChannel():
            if qimg.format() != QImage.Format_RGBA8888:
                qimg = qimg.convertToFormat(QImage.Format_RGBA8888)
        else:
            if qimg.format() != QImage.Format_RGB888:
                qimg = qimg.convertToFormat(QImage.Format_RGB888)
        return qimg
    except Exception:
        return None


class _DecodeSignals(QObject):
    finished = pyqtSignal(int, tuple, str, object)  # generation, cache_key, path_str, QImage | None


class _DecodeTask(QRunnable):
    def __init__(
        self,
        generation: int,
        key: tuple,
        path_str: str,
        target_w: int,
        target_h: int,
        scale_factor: float,
        fast_resample: bool,
        signals: _DecodeSignals,
    ):
        super().__init__()
        self.generation = generation
        self.key = key
        self.path_str = path_str
        self.target_w = target_w
        self.target_h = target_h
        self.scale_factor = scale_factor
        self.fast_resample = fast_resample
        self.signals = signals

    def run(self):
        qimg = _decode_scaled_qimage(
            self.path_str,
            self.target_w,
            self.target_h,
            scale_factor=self.scale_factor,
            fast_resample=self.fast_resample,
        )
        try:
            self.signals.finished.emit(self.generation, self.key, self.path_str, qimg)
        except RuntimeError:
            pass


class PixmapCache(QObject):
    """Bounded LRU scaled QPixmap cache with low-RAM DCT downscaling and off-thread decoding."""

    image_ready = pyqtSignal(str)

    def __init__(
        self,
        max_bytes: int = 24 * 1024 * 1024,
        max_items: int = 140,
        scale_factor: float = 1.2,
        max_threads: int = 2,
        fast_resample: bool = False,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self._max_bytes = max_bytes
        self._max_items = max_items
        self._scale_factor = scale_factor
        self._fast_resample = fast_resample
        self._low_ram = False
        self._generation = 0
        self._entries: OrderedDict[tuple, tuple[QPixmap, int]] = OrderedDict()
        self._total_bytes = 0
        self._inflight: set[tuple] = set()
        self._failed: set[tuple] = set()
        self._path_key_cache: dict[tuple[str, int, int], tuple] = {}
        self._missing_paths: set[str] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, int(max_threads)))
        self._pool.setExpiryTimeout(5000)
        try:
            QPixmapCache.setCacheLimit(1024)
        except Exception:
            pass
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

    def _resolve_key(self, path_str: str, target_w: int, target_h: int) -> Optional[tuple]:
        if not path_str:
            return None
        norm = os.path.normcase(path_str)
        if norm in self._missing_paths:
            return None
        pk = (norm, int(target_w), int(target_h))
        cached = self._path_key_cache.get(pk)
        if cached is not None:
            return cached
        key = self._make_key(path_str, target_w, target_h)
        if key is None:
            self._missing_paths.add(norm)
            return None
        if len(self._path_key_cache) >= 2048:
            self._path_key_cache.clear()
        self._path_key_cache[pk] = key
        return key

    def configure(self, low_ram: bool = False) -> None:
        self._low_ram = bool(low_ram)
        old_scale = self._scale_factor
        if self._low_ram:
            self._max_bytes = 10 * 1024 * 1024
            self._max_items = 64
            self._scale_factor = 1.0
            self._fast_resample = True
            self._pool.setMaxThreadCount(1)
            try:
                QPixmapCache.setCacheLimit(512)
            except Exception:
                pass
        else:
            self._max_bytes = 24 * 1024 * 1024
            self._max_items = 140
            self._scale_factor = 1.2
            self._fast_resample = False
            self._pool.setMaxThreadCount(2)
            try:
                QPixmapCache.setCacheLimit(1024)
            except Exception:
                pass
        if old_scale != self._scale_factor:
            self.clear()
        else:
            self._evict()

    def _put(self, key: tuple, pm: QPixmap) -> None:
        bpp = 4 if pm.hasAlphaChannel() else 3
        size_bytes = pm.width() * pm.height() * bpp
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

    def _on_decoded(self, gen: int, key: tuple, path_str: str, qimg) -> None:
        if gen != self._generation:
            return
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
        key = self._resolve_key(path_str, target_w, target_h)
        if key is None or key in self._failed:
            return None
        if key in self._entries:
            self._entries.move_to_end(key)
            return self._entries[key][0]
        qimg = _decode_scaled_qimage(
            path_str,
            target_w,
            target_h,
            scale_factor=self._scale_factor,
            fast_resample=self._fast_resample,
        )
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
        key = self._resolve_key(path_str, target_w, target_h)
        if key is None or key in self._failed:
            return None
        if key in self._entries:
            self._entries.move_to_end(key)
            return self._entries[key][0]
        if key not in self._inflight:
            self._inflight.add(key)
            task = _DecodeTask(
                self._generation,
                key,
                path_str,
                target_w,
                target_h,
                self._scale_factor,
                self._fast_resample,
                self._signals,
            )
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
        for pk in [pk for pk in self._path_key_cache if pk[0] == norm]:
            self._path_key_cache.pop(pk, None)
        self._missing_paths.discard(norm)

    def trim_to(self, fraction: float = 0.35) -> None:
        fraction = max(0.0, min(1.0, fraction))
        target_items = int(len(self._entries) * fraction)
        while len(self._entries) > target_items:
            _, (_, b) = self._entries.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - b)

    def clear(self) -> None:
        self._generation += 1
        self._entries.clear()
        self._failed.clear()
        self._inflight.clear()
        self._path_key_cache.clear()
        self._missing_paths.clear()
        self._total_bytes = 0
        try:
            QPixmapCache.clear()
        except Exception:
            pass

    def stats(self) -> dict:
        return {
            "count": len(self._entries),
            "bytes": self._total_bytes,
            "mb": round(self._total_bytes / (1024 * 1024), 2),
            "max_mb": round(self._max_bytes / (1024 * 1024), 1),
            "max_items": self._max_items,
            "inflight": len(self._inflight),
            "low_ram": self._low_ram,
        }


_singleton_cache: Optional[PixmapCache] = None


def get_pixmap_cache() -> PixmapCache:
    global _singleton_cache
    if _singleton_cache is None:
        _singleton_cache = PixmapCache()
    return _singleton_cache
