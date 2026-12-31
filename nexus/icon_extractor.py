import ctypes
import hashlib
import os
import tempfile
import xml.etree.ElementTree as ET
from ctypes import wintypes
from pathlib import Path
from typing import Optional

_MIN_FILE_BYTES = 64
_MIN_DIM = 16
_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
_MATTE_BG = (15, 21, 34)  # #0F1522 dark matte for RGBA -> JPEG


def _icon_cache_path(exe_path: str, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(exe_path.lower().encode("utf-8", errors="ignore")).hexdigest()[:16]
    return dest_dir / f"icon_{key}.png"


def _atomic_save_pil(im, out_path: Path, fmt: str = "JPEG", **save_kwargs) -> bool:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=out_path.suffix, dir=str(out_path.parent))
    try:
        os.close(fd)
        im.save(tmp_name, format=fmt, **save_kwargs)
        os.replace(tmp_name, out_path)
        return out_path.is_file() and out_path.stat().st_size >= _MIN_FILE_BYTES
    except Exception:
        try:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
        except OSError:
            pass
        return False


def _composite_to_rgb(im, bg: tuple[int, int, int] = _MATTE_BG):
    from PIL import Image

    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        canvas = Image.new("RGBA", rgba.size, (*bg, 255))
        canvas.alpha_composite(rgba)
        return canvas.convert("RGB")
    return im.convert("RGB")


def has_image_file(path: Optional[str]) -> bool:
    """Fast stat-only check for non-empty image files (zero Pillow decoding)."""
    if not path:
        return False
    try:
        return os.path.isfile(path) and os.path.getsize(path) >= _MIN_FILE_BYTES
    except OSError:
        return False


def is_valid_image_file(path: Optional[str]) -> bool:
    if not path:
        return False
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size < _MIN_FILE_BYTES:
            return False
        from PIL import Image

        with Image.open(p) as im:
            w, h = im.size
            if w < _MIN_DIM or h < _MIN_DIM:
                return False
            im.load()
        return True
    except Exception:
        return False


def load_safe_pixmap(path: Optional[str], max_size: Optional[tuple[int, int]] = None):
    """Load QPixmap safely with Pillow fallback (handles WebP/ICO/CMYK/corrupt files).

    When max_size is provided, downscales via Pillow draft()/thumbnail() before
    allocating the QPixmap so callers never hold uncompressed full-res bitmaps.
    """
    if not path:
        return None
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size < _MIN_FILE_BYTES:
            return None
    except OSError:
        return None

    from PyQt5.QtGui import QImage, QPixmap

    if max_size is not None:
        cap_w, cap_h = max(16, int(max_size[0])), max(16, int(max_size[1]))
        try:
            from PIL import Image

            with Image.open(p) as im:
                w, h = im.size
                if w < _MIN_DIM or h < _MIN_DIM:
                    return None
                if im.format == "JPEG" and (w > cap_w or h > cap_h):
                    im.draft("RGB", (cap_w, cap_h))
                has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
                work = im
                if has_alpha:
                    if work.mode != "RGBA":
                        work = work.convert("RGBA")
                elif work.mode != "RGB":
                    work = work.convert("RGB")
                if work.width > cap_w or work.height > cap_h:
                    work.thumbnail((cap_w, cap_h), Image.Resampling.LANCZOS)
                if has_alpha:
                    data = work.tobytes("raw", "RGBA")
                    qimg = QImage(data, work.width, work.height, work.width * 4, QImage.Format_RGBA8888).copy()
                else:
                    data = work.tobytes("raw", "RGB")
                    qimg = QImage(data, work.width, work.height, work.width * 3, QImage.Format_RGB888).copy()
                pm = QPixmap.fromImage(qimg)
                if not pm.isNull():
                    return pm
        except Exception:
            return None

    try:
        pm = QPixmap(str(p))
        if not pm.isNull() and pm.width() >= _MIN_DIM and pm.height() >= _MIN_DIM:
            return pm
    except Exception:
        pass

    # Fallback via Pillow for formats Qt plugins miss (WebP, CMYK JPEG, non-standard PNG/ICO)
    try:
        from PIL import Image

        with Image.open(p) as im:
            w, h = im.size
            if w < _MIN_DIM or h < _MIN_DIM:
                return None
            rgba = im.convert("RGBA")
            data = rgba.tobytes("raw", "RGBA")
            qimg = QImage(data, w, h, w * 4, QImage.Format_RGBA8888).copy()
            pm = QPixmap.fromImage(qimg)
            if not pm.isNull():
                return pm
    except Exception:
        return None
    return None


def _pixmap_has_visible_pixels(pm) -> bool:
    if pm is None or pm.isNull():
        return False
    try:
        from PyQt5.QtCore import Qt
        from PyQt5.QtGui import QImage

        img = pm.toImage().scaled(16, 16, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        img = img.convertToFormat(QImage.Format_ARGB32)
        non_empty = 0
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.alpha() > 16:
                    non_empty += 1
                    if non_empty >= 4:
                        return True
    except Exception:
        return True
    return False


def _extract_hicon_pixmap(exe_path: str, target_size: int = 256):
    from PyQt5 import QtWinExtras

    user32 = ctypes.windll.user32
    user32.PrivateExtractIconsW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HICON),
        ctypes.POINTER(wintypes.UINT),
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.PrivateExtractIconsW.restype = wintypes.UINT
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL

    for sz in (target_size, 128, 64, 48):
        hicon = wintypes.HICON()
        icon_id = wintypes.UINT()
        count = user32.PrivateExtractIconsW(
            exe_path, 0, sz, sz, ctypes.byref(hicon), ctypes.byref(icon_id), 1, 0
        )
        if count > 0 and hicon.value:
            try:
                pm = QtWinExtras.QtWin.fromHICON(int(hicon.value))
                if not pm.isNull() and _pixmap_has_visible_pixels(pm):
                    return pm
            finally:
                user32.DestroyIcon(hicon)
    return None


def _save_qpixmap_atomic(pm, out_path: Path) -> bool:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".png", dir=str(out_path.parent))
    try:
        os.close(fd)
        if pm.save(tmp_name, "PNG") and os.path.getsize(tmp_name) >= _MIN_FILE_BYTES:
            os.replace(tmp_name, out_path)
            return True
    except Exception:
        pass
    try:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
    except OSError:
        pass
    return False


def extract_exe_icon(exe_path: str, dest_dir: Path) -> Optional[str]:
    if not exe_path or not os.path.isfile(exe_path):
        return None
    out_path = _icon_cache_path(exe_path, dest_dir)
    if is_valid_image_file(str(out_path)):
        return str(out_path)

    # Direct .ico extraction via Pillow (picks largest crisp frame)
    if exe_path.lower().endswith(".ico"):
        try:
            from PIL import Image

            with Image.open(exe_path) as im:
                sizes = getattr(im, "ico", None)
                if sizes and hasattr(sizes, "sizes"):
                    best_sz = max(sizes.sizes(), key=lambda s: s[0] * s[1])
                    frame = sizes.getimage(best_sz)
                else:
                    frame = im.copy()
                frame = frame.convert("RGBA")
                if _atomic_save_pil(frame, out_path, fmt="PNG"):
                    return str(out_path)
        except Exception:
            pass

    # Win32 PrivateExtractIconsW -> QtWin.fromHICON (checks non-blank pixels)
    try:
        from PyQt5.QtWidgets import QApplication

        if QApplication.instance() is not None:
            pm = _extract_hicon_pixmap(exe_path, 256)
            if pm is not None and _save_qpixmap_atomic(pm, out_path):
                return str(out_path)
    except Exception:
        pass

    # Fallback: QFileIconProvider
    try:
        from PyQt5.QtCore import QFileInfo
        from PyQt5.QtWidgets import QApplication, QFileIconProvider

        if QApplication.instance() is not None:
            provider = QFileIconProvider()
            icon = provider.icon(QFileInfo(exe_path))
            pm = icon.pixmap(128, 128)
            if not pm.isNull() and _pixmap_has_visible_pixels(pm) and _save_qpixmap_atomic(pm, out_path):
                return str(out_path)
    except Exception:
        pass

    return None


def cache_image_copy(
    src_path: str,
    dest_dir: Path,
    max_size: tuple[int, int] = (900, 1350),
    prefix: str = "img",
    preserve_alpha: bool = False,
) -> Optional[str]:
    if not src_path or not os.path.isfile(src_path):
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        stat = os.stat(src_path)
        if stat.st_size < _MIN_FILE_BYTES:
            return None
        ext = ".png" if preserve_alpha else ".jpg"
        digest = hashlib.md5(
            f"{src_path}|{stat.st_size}|{stat.st_mtime}|{preserve_alpha}".encode("utf-8")
        ).hexdigest()[:12]
        out_path = dest_dir / f"{prefix}_{digest}{ext}"
        if is_valid_image_file(str(out_path)):
            return str(out_path)
        from PIL import Image

        with Image.open(src_path) as im:
            w, h = im.size
            if w < _MIN_DIM or h < _MIN_DIM:
                return None
            if preserve_alpha:
                out_im = im.convert("RGBA")
                out_im.thumbnail(max_size, Image.Resampling.LANCZOS)
                if _atomic_save_pil(out_im, out_path, fmt="PNG", optimize=True):
                    return str(out_path)
            else:
                out_im = _composite_to_rgb(im)
                out_im.thumbnail(max_size, Image.Resampling.LANCZOS)
                if _atomic_save_pil(out_im, out_path, fmt="JPEG", quality=92, optimize=True):
                    return str(out_path)
    except Exception:
        return None
    return None


def _find_uwp_scaled_asset(base_dir: Path, rel_path: str) -> Optional[Path]:
    rel = rel_path.replace("/", os.sep).replace("\\", os.sep).lstrip(os.sep)
    exact = base_dir / rel
    if exact.is_file():
        return exact
    parent = exact.parent
    if not parent.is_dir():
        return None
    stem = exact.stem.lower()
    suffix = exact.suffix.lower()
    matches = []
    try:
        for cand in parent.iterdir():
            if not cand.is_file():
                continue
            name_low = cand.name.lower()
            if name_low.startswith(stem + ".") and name_low.endswith(suffix):
                matches.append(cand)
    except OSError:
        return None
    if not matches:
        return None
    # Prefer higher scale variants (scale-400, scale-200, ...)
    matches.sort(key=lambda p: p.name.lower(), reverse=True)
    return matches[0]


def find_local_folder_art(install_dir: str) -> tuple[Optional[str], Optional[str]]:
    """Find local cover/poster and hero/banner images inside a game install directory.

    Supports both standard local art filenames and UWP/Xbox AppxManifest.xml visual elements.
    """
    if not install_dir:
        return None, None
    root = Path(install_dir)
    if not root.is_dir():
        return None, None

    cover: Optional[str] = None
    hero: Optional[str] = None

    # 1. Check UWP/Xbox AppxManifest.xml
    manifest = root / "AppxManifest.xml"
    if manifest.is_file():
        try:
            tree = ET.parse(manifest)
            xml_root = tree.getroot()
            for elem in xml_root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "VisualElements":
                    for attr in ("Square310x310Logo", "Square150x150Logo", "Logo"):
                        val = elem.attrib.get(attr)
                        if val and cover is None:
                            found = _find_uwp_scaled_asset(root, val)
                            if found and is_valid_image_file(str(found)):
                                cover = str(found)
                    wide_val = elem.attrib.get("Wide310x150Logo")
                    if wide_val and hero is None:
                        found = _find_uwp_scaled_asset(root, wide_val)
                        if found and is_valid_image_file(str(found)):
                            hero = str(found)
                elif tag == "SplashScreen" and hero is None:
                    val = elem.attrib.get("Image")
                    if val:
                        found = _find_uwp_scaled_asset(root, val)
                        if found and is_valid_image_file(str(found)):
                            hero = str(found)
        except Exception:
            pass

    # 2. Check common local art filenames in root folder
    cover_names = ("cover", "poster", "boxart", "folder", "capsule", "logo")
    hero_names = ("hero", "banner", "backdrop", "background", "splash", "header")

    try:
        entries = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS]
    except OSError:
        entries = []

    if cover is None:
        for cname in cover_names:
            cand = next((p for p in entries if p.stem.lower() == cname), None)
            if cand and is_valid_image_file(str(cand)):
                cover = str(cand)
                break

    if hero is None:
        for hname in hero_names:
            cand = next((p for p in entries if p.stem.lower() == hname), None)
            if cand and is_valid_image_file(str(cand)):
                hero = str(cand)
                break

    return cover, hero
