import hashlib
from typing import Optional

from PyQt5.QtCore import QPoint, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt5.QtWidgets import QWidget

from ...config import CARD_SIZES, get_platform_info
from ...icon_extractor import load_safe_pixmap
from ...models import Game
from ...utils import format_elapsed_clock, format_playtime, normalize_search_text
from ..theme import get_current_theme

_GRADIENT_PALETTES = [
    ("#1E3A6E", "#0C152B", "#38BDF8"),
    ("#46205E", "#140B21", "#C084FC"),
    ("#11453B", "#081C18", "#10B981"),
    ("#581F30", "#1A0A11", "#F43F5E"),
    ("#4E3512", "#1A1207", "#F59E0B"),
    ("#22326B", "#0D132B", "#818CF8"),
    ("#154558", "#0A1B24", "#22D3EE"),
    ("#49295B", "#180D20", "#E879F9"),
]

# Bespoke luxury palettes & crisp monograms for iconic non-Steam games when no cover is downloaded yet
_KNOWN_BRAND_STYLES = {
    "lien minh huyen thoai": (("#0F3B5E", "#071728", "#C8AA6E"), "LoL"),
    "league of legends": (("#0F3B5E", "#071728", "#C8AA6E"), "LoL"),
    "dau truong chan ly": (("#4A1E6B", "#140923", "#F59E0B"), "TFT"),
    "teamfighttactics": (("#4A1E6B", "#140923", "#F59E0B"), "TFT"),
    "teamfight tactics": (("#4A1E6B", "#140923", "#F59E0B"), "TFT"),
    "valorant": (("#6E172A", "#140810", "#FF4655"), "VAL"),
    "genshin impact": (("#2B357A", "#0D1029", "#A78BFA"), "GI"),
    "honkai: star rail": (("#1E2D5E", "#090D1F", "#38BDF8"), "HSR"),
    "zenless zone zero": (("#4B3C14", "#121008", "#FACC15"), "ZZZ"),
    "minecraft": (("#1E4F28", "#0A1910", "#22C55E"), "MC"),
    "legends of runeterra": (("#1F4756", "#0A1A22", "#60A5FA"), "LoR"),
}


def _make_px_font(px: int, bold: bool = False) -> QFont:
    f = QFont("Segoe UI")
    f.setPixelSize(px)
    f.setWeight(QFont.Bold if bold else QFont.Normal)
    return f


def _match_brand_style(title: str) -> Optional[tuple[tuple[str, str, str], str]]:
    norm = normalize_search_text(title)
    for key, style in _KNOWN_BRAND_STYLES.items():
        if key in norm:
            return style
    return None


def deterministic_palette(title: str) -> tuple[str, str, str]:
    brand = _match_brand_style(title)
    if brand:
        return brand[0]
    h = int(hashlib.md5((title or "game").encode("utf-8", errors="ignore")).hexdigest()[:6], 16)
    return _GRADIENT_PALETTES[h % len(_GRADIENT_PALETTES)]


def _initials(title: str) -> str:
    brand = _match_brand_style(title)
    if brand:
        return brand[1]
    words = [w for w in (title or "G").split() if w and w[0].isalnum()]
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return (title or "G")[:2].upper()


def _wrap_two_lines(text: str, fm: QFontMetrics, max_width: int) -> list[str]:
    """Deterministically wrap text into 1 or 2 lines guaranteed to fit max_width."""
    text = (text or "").strip()
    if not text or max_width <= 12:
        return [""]
    if fm.horizontalAdvance(text) <= max_width:
        return [text]

    words = text.split()
    if len(words) == 1:
        return [fm.elidedText(text, Qt.ElideRight, max_width)]

    line1 = ""
    split_idx = 0
    for i, w in enumerate(words):
        cand = f"{line1} {w}".strip()
        if fm.horizontalAdvance(cand) <= max_width:
            line1 = cand
            split_idx = i + 1
        else:
            if i == 0:
                line1 = fm.elidedText(w, Qt.ElideRight, max_width)
                split_idx = 1
            break

    rem = " ".join(words[split_idx:]).strip()
    if not rem:
        return [line1]
    line2 = fm.elidedText(rem, Qt.ElideRight, max_width)
    return [line1, line2]


def _aspect_fill_rect(img_w: int, img_h: int, target_w: int, target_h: int) -> QRect:
    if img_w <= 0 or img_h <= 0 or target_w <= 0 or target_h <= 0:
        return QRect(0, 0, img_w, img_h)
    target_ratio = target_w / target_h
    img_ratio = img_w / img_h
    if img_ratio > target_ratio:
        new_w = int(img_h * target_ratio)
        x = (img_w - new_w) // 2
        return QRect(x, 0, new_w, img_h)
    new_h = int(img_w / target_ratio)
    y = max(0, int((img_h - new_h) * 0.22))
    return QRect(0, y, img_w, new_h)


class GameCard(QWidget):
    clicked = pyqtSignal(int)
    launch_requested = pyqtSignal(int)
    favorite_toggled = pyqtSignal(int)
    context_menu_requested = pyqtSignal(int, QPoint)

    def __init__(
        self,
        game: Game,
        size_key: str = "medium",
        selected: bool = False,
        running: bool = False,
        elapsed_seconds: int = 0,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.game = game
        self._size_key = size_key if size_key in CARD_SIZES else "medium"
        self._selected = selected
        self._running = running
        self._elapsed = elapsed_seconds
        self._hovered = False
        self._cover_pm: Optional[QPixmap] = None
        self._icon_pm: Optional[QPixmap] = None

        w, h = CARD_SIZES[self._size_key]
        self.setFixedSize(w, h)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_ctx)
        self.setToolTip(f"{game.title}\nNhấn đúp hoặc bấm nút ▶ để chơi ngay")
        self._load_images()

    def sizeHint(self) -> QSize:
        w, h = CARD_SIZES[self._size_key]
        return QSize(w, h)

    def _load_images(self) -> None:
        self._cover_pm = load_safe_pixmap(self.game.cover_path)
        self._icon_pm = None
        if self._cover_pm is None:
            # For Riot games whose icon is still the generic RiotClientServices fist, prefer bespoke brand monogram!
            brand = _match_brand_style(self.game.title)
            if brand and self.game.platform == "riot" and (
                "RiotClientServices" in (self.game.executable_path or "")
                and (not self.game.icon_path or "aba7596aa4df1675" in self.game.icon_path)
            ):
                self._icon_pm = None
            else:
                self._icon_pm = load_safe_pixmap(self.game.icon_path)

    def update_game(self, game: Game) -> None:
        old_cover = self.game.cover_path
        old_icon = self.game.icon_path
        self.game = game
        self.setToolTip(f"{game.title}\nNhấn đúp hoặc bấm nút ▶ để chơi ngay")
        if game.cover_path != old_cover or game.icon_path != old_icon:
            self._load_images()
        self.update()

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
            self.update()

    def set_running(self, running: bool, elapsed_seconds: int = 0) -> None:
        self._running = running
        self._elapsed = elapsed_seconds
        self.update()

    def _fav_rect(self) -> QRectF:
        return QRectF(self.width() - 36, 9, 27, 27)

    def _quick_play_rect(self) -> QRectF:
        return QRectF(self.width() - 39, self.height() - 40, 29, 29)

    def _play_btn_rect(self) -> QRectF:
        bw, bh = min(122, self.width() - 34), 38
        bx = (self.width() - bw) / 2
        by = (self.height() - 62) / 2 - bh / 2 + 12
        return QRectF(bx, by, bw, bh)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.game.id is not None:
            pos = event.pos()
            if self._fav_rect().contains(pos):
                self.favorite_toggled.emit(self.game.id)
                return
            if self._quick_play_rect().contains(pos):
                self.launch_requested.emit(self.game.id)
                return
            if self._hovered and self._play_btn_rect().contains(pos):
                self.launch_requested.emit(self.game.id)
                return
            self.clicked.emit(self.game.id)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.game.id is not None:
            self.launch_requested.emit(self.game.id)
        super().mouseDoubleClickEvent(event)

    def _on_ctx(self, pos: QPoint):
        if self.game.id is not None:
            self.context_menu_requested.emit(self.game.id, self.mapToGlobal(pos))

    def paintEvent(self, event):
        theme = get_current_theme()
        accent_hex = theme["accent"]
        play_hex = theme["play"]

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        w, h = self.width(), self.height()
        rect = QRectF(1.5, 1.5, w - 3, h - 3)
        radius = 14.0

        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.save()
        painter.setClipPath(clip)

        # Cover / Smart Aspect-Ratio Showcase / Bespoke Brand Fallback
        if self._cover_pm is not None:
            pm = self._cover_pm
            ratio = pm.width() / max(1, pm.height())
            if ratio > 1.18:
                bg_src = _aspect_fill_rect(pm.width(), pm.height(), w, h)
                painter.drawPixmap(rect, pm, QRectF(bg_src))
                dim = QColor(theme["bg"])
                dim.setAlpha(205)
                painter.fillRect(rect, dim)

                c1, _, _ = deterministic_palette(self.game.title)
                tint = QLinearGradient(0, 0, w, h)
                tc1 = QColor(c1)
                tc1.setAlpha(105)
                tc2 = QColor(theme["bg"])
                tc2.setAlpha(160)
                tint.setColorAt(0.0, tc1)
                tint.setColorAt(1.0, tc2)
                painter.fillRect(rect, tint)

                inner_w = w - 18
                inner_h = min(int(inner_w / ratio), int(h * 0.48))
                draw_w = inner_h * ratio
                if draw_w > inner_w:
                    draw_w = inner_w
                    inner_h = int(draw_w / ratio)
                bx = (w - draw_w) / 2
                by = max(42, (h - 78 - inner_h) / 2 + 22)
                banner_rect = QRectF(bx, by, draw_w, inner_h)

                bclip = QPainterPath()
                bclip.addRoundedRect(banner_rect, 9, 9)
                painter.save()
                painter.setClipPath(bclip)
                painter.drawPixmap(banner_rect, pm, QRectF(0, 0, pm.width(), pm.height()))
                painter.restore()
                painter.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(banner_rect, 9, 9)
            else:
                src = _aspect_fill_rect(pm.width(), pm.height(), w, h)
                painter.drawPixmap(rect, pm, QRectF(src))
        else:
            c1, c2, c_acc = deterministic_palette(self.game.title)
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0.0, QColor(c1))
            grad.setColorAt(1.0, QColor(c2))
            painter.fillRect(rect, grad)

            rad = QRadialGradient(w * 0.5, h * 0.36, w * 0.62)
            ac = QColor(c_acc)
            ac.setAlpha(82)
            rad.setColorAt(0.0, ac)
            rad.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(rect, rad)

            cx, cy = w * 0.5, h * 0.36
            r_ped = min(w * 0.28, 50)
            border_c = QColor(c_acc)
            border_c.setAlpha(115)
            painter.setPen(QPen(border_c, 1.6))
            painter.setBrush(QColor(9, 12, 22, 125))
            painter.drawEllipse(QRectF(cx - r_ped, cy - r_ped, r_ped * 2, r_ped * 2))

            if self._icon_pm is not None:
                icon_sz = int(min(r_ped * 1.42, 68))
                scaled = self._icon_pm.scaled(
                    icon_sz, icon_sz, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
                painter.drawPixmap(
                    int(cx - scaled.width() / 2),
                    int(cy - scaled.height() / 2),
                    scaled,
                )
            else:
                mono = _initials(self.game.title)
                mono_px = 26 if len(mono) >= 3 else 30
                if self._size_key == "small":
                    mono_px -= 4
                painter.setFont(_make_px_font(mono_px, bold=True))
                painter.setPen(QColor("#F8FAFC"))
                painter.drawText(
                    QRectF(cx - r_ped, cy - r_ped, r_ped * 2, r_ped * 2),
                    Qt.AlignCenter,
                    mono,
                )

        # Rich tall bottom scrim so Vietnamese text is crystal clear over bright artwork (like GTA V)
        scrim = QLinearGradient(0, h * 0.42, 0, h)
        scrim.setColorAt(0.0, QColor(7, 10, 18, 0))
        scrim.setColorAt(0.55, QColor(7, 10, 18, 210))
        scrim.setColorAt(0.80, QColor(7, 10, 18, 242))
        scrim.setColorAt(1.0, QColor(7, 10, 18, 252))
        painter.fillRect(QRectF(0, h * 0.42, w, h * 0.58), scrim)

        # Hover overlay veil + centered PLAY pill
        if self._hovered:
            painter.fillRect(rect, QColor(7, 10, 18, 118))
            btn_rect = self._play_btn_rect()
            btn_color = QColor("#EF4444") if self._running else QColor(play_hex)
            painter.setPen(Qt.NoPen)
            painter.setBrush(btn_color)
            painter.drawRoundedRect(btn_rect, 19, 19)

            painter.setFont(_make_px_font(13, bold=True))
            painter.setPen(QColor("#FFFFFF"))
            btn_text = f"● {format_elapsed_clock(self._elapsed)}" if self._running else "▶  CHƠI"
            painter.drawText(btn_rect, Qt.AlignCenter, btn_text)

        # Platform pill (top-left)
        pinfo = get_platform_info(self.game.platform)
        badge_text = pinfo["short_label"]
        badge_font = _make_px_font(10, bold=True)
        painter.setFont(badge_font)
        fm_b = QFontMetrics(badge_font)
        bw = fm_b.horizontalAdvance(badge_text) + 14
        badge_rect = QRectF(9, 9, bw, 21)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(9, 12, 22, 220))
        painter.drawRoundedRect(badge_rect, 6, 6)
        painter.setPen(QPen(QColor(pinfo["color"]), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(badge_rect, 6, 6)
        painter.setPen(QColor(pinfo["color"]))
        painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

        # Running pill (below platform pill)
        if self._running and not self._hovered:
            rr = QRectF(9, 34, 82, 20)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(16, 185, 129, 238))
            painter.drawRoundedRect(rr, 6, 6)
            painter.setFont(_make_px_font(10, bold=True))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(rr, Qt.AlignCenter, f"● {format_elapsed_clock(self._elapsed)}")

        # Favorite star button (top-right)
        if self.game.is_favorite or self._hovered:
            fr = self._fav_rect()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(9, 12, 22, 210))
            painter.drawEllipse(fr)
            painter.setFont(_make_px_font(15, bold=True))
            painter.setPen(QColor("#F59E0B") if self.game.is_favorite else QColor("#CBD5E1"))
            painter.drawText(fr, Qt.AlignCenter, "★" if self.game.is_favorite else "☆")

        # Deterministic DPI-proof title (1 or 2 individual lines, ZERO top clipping!)
        text_w = w - 52
        title_px = 12 if self._size_key == "small" else 13
        title_font = _make_px_font(title_px, bold=True)
        painter.setFont(title_font)
        tfm = QFontMetrics(title_font)
        lines = _wrap_two_lines(self.game.title, tfm, int(text_w))
        line_h = tfm.height() + 1

        sub_bottom_y = h - 24
        first_line_top = sub_bottom_y - 3 - len(lines) * line_h
        painter.setPen(QColor("#F8FAFC"))
        for idx, line in enumerate(lines):
            ly = first_line_top + idx * line_h
            painter.drawText(QRectF(11, ly, text_w, line_h + 2), Qt.AlignLeft | Qt.AlignVCenter, line)

        # Subtitle (playtime / running elapsed)
        painter.setFont(_make_px_font(11, bold=False))
        painter.setPen(QColor("#34D399") if self._running else QColor("#A8B3CF"))
        sub_text = (
            f"Đang chạy • {format_elapsed_clock(self._elapsed)}"
            if self._running
            else format_playtime(self.game.total_playtime_seconds)
        )
        painter.drawText(QRectF(11, h - 23, text_w, 16), Qt.AlignLeft | Qt.AlignVCenter, sub_text)

        # Persistent 1-click quick-play circular button (bottom-right)
        qp = self._quick_play_rect()
        qp_color = QColor("#EF4444") if self._running else QColor(play_hex)
        if not self._hovered:
            qp_color.setAlpha(232)
        painter.setPen(Qt.NoPen)
        painter.setBrush(qp_color)
        painter.drawEllipse(qp)
        painter.setFont(_make_px_font(12, bold=True))
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(
            qp.adjusted(1 if not self._running else 0, 0, 0, 0),
            Qt.AlignCenter,
            "■" if self._running else "▶",
        )

        painter.restore()

        # Luminous border synced to active theme
        if self._running:
            pen = QPen(QColor(play_hex), 2.4)
        elif self._selected:
            pen = QPen(QColor(accent_hex), 2.4)
        elif self._hovered:
            hc = QColor(accent_hex)
            hc.setAlpha(185)
            pen = QPen(hc, 1.8)
        else:
            pen = QPen(QColor(theme["border"]), 1.1)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, radius, radius)
