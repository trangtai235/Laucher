import hashlib
from functools import lru_cache
from typing import Optional

from PyQt5.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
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
from ...models import Game
from ...pixmap_cache import get_pixmap_cache
from ...utils import format_elapsed_clock, format_playtime, normalize_search_text
from ..theme import get_current_theme

GAME_DRAG_MIME = "application/x-nexus-game-id"


def make_game_drag_pixmap(title: str) -> QPixmap:
    theme = get_current_theme()
    text = (title or "Game").strip()
    font = _make_px_font(12, bold=True)
    fm = QFontMetrics(font)
    label = fm.elidedText(text, Qt.ElideRight, 180)
    w = min(230, fm.horizontalAdvance(label) + 34)
    h = 34
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    rect = QRectF(1.5, 1.5, w - 3, h - 3)
    p.setBrush(QColor(theme["sidebar"]))
    p.setPen(QPen(QColor(theme["accent"]), 1.6))
    p.drawRoundedRect(rect, 10, 10)
    p.setFont(font)
    p.setPen(QColor(theme["text_primary"]))
    p.drawText(rect.adjusted(12, 0, -10, 0), Qt.AlignLeft | Qt.AlignVCenter, label)
    p.end()
    return pm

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


_FONT_CACHE: dict[tuple[int, bool], QFont] = {}
_WRAP_CACHE: dict[tuple[str, int, int], list[str]] = {}


def _make_px_font(px: int, bold: bool = False) -> QFont:
    key = (int(px), bool(bold))
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    f = QFont("Segoe UI")
    f.setPixelSize(key[0])
    f.setWeight(QFont.Bold if key[1] else QFont.Normal)
    _FONT_CACHE[key] = f
    return f


@lru_cache(maxsize=512)
def match_brand_style(title: str) -> Optional[tuple[tuple[str, str, str], str]]:
    norm = normalize_search_text(title)
    for key, style in _KNOWN_BRAND_STYLES.items():
        if key in norm:
            return style
    return None


@lru_cache(maxsize=512)
def deterministic_palette(title: str) -> tuple[str, str, str]:
    brand = match_brand_style(title)
    if brand:
        return brand[0]
    h = int(hashlib.md5((title or "game").encode("utf-8", errors="ignore")).hexdigest()[:6], 16)
    return _GRADIENT_PALETTES[h % len(_GRADIENT_PALETTES)]


def _initials(title: str) -> str:
    brand = match_brand_style(title)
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


def should_skip_generic_riot_icon(game: Game) -> bool:
    brand = match_brand_style(game.title)
    return bool(
        brand
        and game.platform == "riot"
        and "RiotClientServices" in (game.executable_path or "")
        and (not game.icon_path or "aba7596aa4df1675" in game.icon_path)
    )


def card_fav_rect(card_rect: QRectF) -> QRectF:
    return QRectF(card_rect.right() - 36, card_rect.top() + 9, 27, 27)


def card_quick_play_rect(card_rect: QRectF) -> QRectF:
    return QRectF(card_rect.right() - 39, card_rect.bottom() - 40, 29, 29)


def card_hover_play_rect(card_rect: QRectF) -> QRectF:
    w, h = card_rect.width(), card_rect.height()
    bw, bh = min(122, w - 34), 38
    bx = card_rect.left() + (w - bw) / 2
    by = card_rect.top() + (h - 62) / 2 - bh / 2 + 12
    return QRectF(bx, by, bw, bh)


def paint_game_card_to_painter(
    painter: QPainter,
    card_rect: QRectF,
    game: Game,
    size_key: str = "medium",
    selected: bool = False,
    hovered: bool = False,
    running: bool = False,
    elapsed_seconds: int = 0,
    cover_pm: Optional[QPixmap] = None,
    icon_pm: Optional[QPixmap] = None,
    folder_colors: Optional[list[str]] = None,
    multi_checked: bool = False,
    fast_render: bool = False,
) -> None:
    """Shared DPI-proof renderer used by both GameCard widget and VirtualGameGridView delegate."""
    theme = get_current_theme()
    accent_hex = theme["accent"]
    play_hex = theme["play"]

    x0, y0 = card_rect.left(), card_rect.top()
    w, h = card_rect.width(), card_rect.height()
    inner = card_rect.adjusted(1.5, 1.5, -1.5, -1.5)
    radius = 14.0

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, not fast_render)

    clip = QPainterPath()
    clip.addRoundedRect(inner, radius, radius)
    painter.save()
    painter.setClipPath(clip)

    # Cover / Smart Aspect-Ratio Showcase / Bespoke Brand Fallback
    if cover_pm is not None:
        ratio = cover_pm.width() / max(1, cover_pm.height())
        if ratio > 1.18:
            bg_src = _aspect_fill_rect(cover_pm.width(), cover_pm.height(), int(w), int(h))
            painter.drawPixmap(inner, cover_pm, QRectF(bg_src))
            dim = QColor(theme["bg"])
            dim.setAlpha(205)
            painter.fillRect(inner, dim)

            c1, _, _ = deterministic_palette(game.title)
            tint = QLinearGradient(x0, y0, x0 + w, y0 + h)
            tc1 = QColor(c1)
            tc1.setAlpha(105)
            tc2 = QColor(theme["bg"])
            tc2.setAlpha(160)
            tint.setColorAt(0.0, tc1)
            tint.setColorAt(1.0, tc2)
            painter.fillRect(inner, tint)

            inner_w = w - 18
            inner_h = min(int(inner_w / ratio), int(h * 0.48))
            draw_w = inner_h * ratio
            if draw_w > inner_w:
                draw_w = inner_w
                inner_h = int(draw_w / ratio)
            bx = x0 + (w - draw_w) / 2
            by = y0 + max(42, (h - 78 - inner_h) / 2 + 22)
            banner_rect = QRectF(bx, by, draw_w, inner_h)

            bclip = QPainterPath()
            bclip.addRoundedRect(banner_rect, 9, 9)
            painter.save()
            painter.setClipPath(bclip)
            painter.drawPixmap(banner_rect, cover_pm, QRectF(0, 0, cover_pm.width(), cover_pm.height()))
            painter.restore()
            painter.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(banner_rect, 9, 9)
        else:
            src = _aspect_fill_rect(cover_pm.width(), cover_pm.height(), int(w), int(h))
            painter.drawPixmap(inner, cover_pm, QRectF(src))
    else:
        c1, c2, c_acc = deterministic_palette(game.title)
        grad = QLinearGradient(x0, y0, x0 + w, y0 + h)
        grad.setColorAt(0.0, QColor(c1))
        grad.setColorAt(1.0, QColor(c2))
        painter.fillRect(inner, grad)

        if not fast_render:
            rad = QRadialGradient(x0 + w * 0.5, y0 + h * 0.36, w * 0.62)
            ac = QColor(c_acc)
            ac.setAlpha(82)
            rad.setColorAt(0.0, ac)
            rad.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(inner, rad)

        cx, cy = x0 + w * 0.5, y0 + h * 0.36
        r_ped = min(w * 0.28, 50)
        border_c = QColor(c_acc)
        border_c.setAlpha(115)
        painter.setPen(QPen(border_c, 1.6))
        painter.setBrush(QColor(9, 12, 22, 125))
        painter.drawEllipse(QRectF(cx - r_ped, cy - r_ped, r_ped * 2, r_ped * 2))

        if icon_pm is not None:
            icon_sz = int(min(r_ped * 1.42, 68))
            iw, ih = icon_pm.width(), icon_pm.height()
            if iw > 0 and ih > 0:
                sc = min(icon_sz / iw, icon_sz / ih)
                dw, dh = iw * sc, ih * sc
                painter.drawPixmap(
                    QRectF(cx - dw / 2.0, cy - dh / 2.0, dw, dh),
                    icon_pm,
                    QRectF(0, 0, iw, ih),
                )
        else:
            mono = _initials(game.title)
            mono_px = 26 if len(mono) >= 3 else 30
            if size_key == "small":
                mono_px -= 4
            painter.setFont(_make_px_font(mono_px, bold=True))
            painter.setPen(QColor("#F8FAFC"))
            painter.drawText(
                QRectF(cx - r_ped, cy - r_ped, r_ped * 2, r_ped * 2),
                Qt.AlignCenter,
                mono,
            )

    # Rich tall bottom scrim
    scrim = QLinearGradient(0, y0 + h * 0.42, 0, y0 + h)
    scrim.setColorAt(0.0, QColor(7, 10, 18, 0))
    scrim.setColorAt(0.55, QColor(7, 10, 18, 210))
    scrim.setColorAt(0.80, QColor(7, 10, 18, 242))
    scrim.setColorAt(1.0, QColor(7, 10, 18, 252))
    painter.fillRect(QRectF(x0, y0 + h * 0.42, w, h * 0.58), scrim)

    # Hover veil + centered PLAY pill
    if hovered:
        painter.fillRect(inner, QColor(7, 10, 18, 118))
        btn_rect = card_hover_play_rect(card_rect)
        btn_color = QColor("#EF4444") if running else QColor(play_hex)
        painter.setPen(Qt.NoPen)
        painter.setBrush(btn_color)
        painter.drawRoundedRect(btn_rect, 19, 19)
        painter.setFont(_make_px_font(13, bold=True))
        painter.setPen(QColor("#FFFFFF"))
        btn_text = f"● {format_elapsed_clock(elapsed_seconds)}" if running else "▶  CHƠI"
        painter.drawText(btn_rect, Qt.AlignCenter, btn_text)

    # Platform pill (top-left)
    pinfo = get_platform_info(game.platform)
    badge_text = pinfo["short_label"]
    badge_font = _make_px_font(10, bold=True)
    painter.setFont(badge_font)
    fm_b = QFontMetrics(badge_font)
    bw = fm_b.horizontalAdvance(badge_text) + 14
    badge_rect = QRectF(x0 + 9, y0 + 9, bw, 21)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(9, 12, 22, 220))
    painter.drawRoundedRect(badge_rect, 6, 6)
    painter.setPen(QPen(QColor(pinfo["color"]), 1))
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(badge_rect, 6, 6)
    painter.setPen(QColor(pinfo["color"]))
    painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

    # Optional PIN pill + Custom folder color dots (up to 3, placed right after platform badge)
    dot_x = badge_rect.right() + 5
    max_right = card_fav_rect(card_rect).left() - 8
    if game.is_pinned and dot_x + 30 <= max_right:
        pin_rect = QRectF(dot_x, y0 + 9, 30, 21)
        painter.setPen(QPen(QColor("#F59E0B"), 1))
        painter.setBrush(QColor(9, 12, 22, 220))
        painter.drawRoundedRect(pin_rect, 6, 6)
        painter.setFont(_make_px_font(9, bold=True))
        painter.setPen(QColor("#FBBF24"))
        painter.drawText(pin_rect, Qt.AlignCenter, "PIN")
        dot_x = pin_rect.right() + 5

    if folder_colors:
        dot_y = badge_rect.center().y() - 4.0
        for col_hex in folder_colors[:3]:
            if dot_x + 8 > max_right:
                break
            painter.setBrush(QColor(col_hex or "#38BDF8"))
            painter.setPen(QPen(QColor(9, 12, 22, 235), 1.4))
            painter.drawEllipse(QRectF(dot_x, dot_y, 8.5, 8.5))
            dot_x += 11.5

    # Running pill
    if running and not hovered:
        rr = QRectF(x0 + 9, y0 + 34, 82, 20)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(16, 185, 129, 238))
        painter.drawRoundedRect(rr, 6, 6)
        painter.setFont(_make_px_font(10, bold=True))
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(rr, Qt.AlignCenter, f"● {format_elapsed_clock(elapsed_seconds)}")

    # Multi-select check badge OR Favorite star button (top-right)
    if multi_checked:
        fr = card_fav_rect(card_rect)
        painter.setPen(QPen(QColor("#FFFFFF"), 1.6))
        painter.setBrush(QColor(accent_hex))
        painter.drawEllipse(fr)
        painter.setFont(_make_px_font(14, bold=True))
        painter.setPen(QColor(theme["accent_fg"]))
        painter.drawText(fr, Qt.AlignCenter, "✓")
    elif game.is_favorite or hovered:
        fr = card_fav_rect(card_rect)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(9, 12, 22, 210))
        painter.drawEllipse(fr)
        painter.setFont(_make_px_font(15, bold=True))
        painter.setPen(QColor("#F59E0B") if game.is_favorite else QColor("#CBD5E1"))
        painter.drawText(fr, Qt.AlignCenter, "★" if game.is_favorite else "☆")

    # Deterministic DPI-proof title (1-2 individual lines)
    text_w = w - 52
    title_px = 12 if size_key == "small" else 13
    title_font = _make_px_font(title_px, bold=True)
    painter.setFont(title_font)
    tfm = QFontMetrics(title_font)
    wrap_key = (game.title, title_px, int(text_w))
    lines = _WRAP_CACHE.get(wrap_key)
    if lines is None:
        if len(_WRAP_CACHE) >= 512:
            _WRAP_CACHE.clear()
        lines = _wrap_two_lines(game.title, tfm, int(text_w))
        _WRAP_CACHE[wrap_key] = lines
    line_h = tfm.height() + 1

    sub_bottom_y = y0 + h - 24
    first_line_top = sub_bottom_y - 3 - len(lines) * line_h
    painter.setPen(QColor("#F8FAFC"))
    for idx, line in enumerate(lines):
        ly = first_line_top + idx * line_h
        painter.drawText(QRectF(x0 + 11, ly, text_w, line_h + 2), Qt.AlignLeft | Qt.AlignVCenter, line)

    # Subtitle
    painter.setFont(_make_px_font(11, bold=False))
    painter.setPen(QColor("#34D399") if running else QColor("#A8B3CF"))
    sub_text = (
        f"Đang chạy • {format_elapsed_clock(elapsed_seconds)}"
        if running
        else format_playtime(game.total_playtime_seconds)
    )
    painter.drawText(QRectF(x0 + 11, y0 + h - 23, text_w, 16), Qt.AlignLeft | Qt.AlignVCenter, sub_text)

    # Persistent quick-play button
    qp = card_quick_play_rect(card_rect)
    qp_color = QColor("#EF4444") if running else QColor(play_hex)
    if not hovered:
        qp_color.setAlpha(232)
    painter.setPen(Qt.NoPen)
    painter.setBrush(qp_color)
    painter.drawEllipse(qp)
    painter.setFont(_make_px_font(12, bold=True))
    painter.setPen(QColor("#FFFFFF"))
    painter.drawText(
        qp.adjusted(1 if not running else 0, 0, 0, 0),
        Qt.AlignCenter,
        "■" if running else "▶",
    )

    painter.restore()

    # Luminous border
    if running:
        pen = QPen(QColor(play_hex), 2.4)
    elif multi_checked:
        pen = QPen(QColor(accent_hex), 2.8)
    elif selected:
        pen = QPen(QColor(accent_hex), 2.4)
    elif hovered:
        hc = QColor(accent_hex)
        hc.setAlpha(185)
        pen = QPen(hc, 1.8)
    else:
        pen = QPen(QColor(theme["border"]), 1.1)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(inner, radius, radius)
    if not fast_render:
        painter.setPen(QPen(QColor(255, 255, 255, 26), 1.0))
        painter.drawLine(
            QPointF(inner.left() + radius, inner.top() + 1.0),
            QPointF(inner.right() - radius, inner.top() + 1.0),
        )
    painter.restore()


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
        w, h = CARD_SIZES[self._size_key]
        cache = get_pixmap_cache()
        self._cover_pm = cache.get_sync(self.game.cover_path, w, h)
        self._icon_pm = None
        if self._cover_pm is None and not should_skip_generic_riot_icon(self.game):
            self._icon_pm = cache.get_sync(self.game.icon_path, 96, 96)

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
            rect_f = QRectF(0, 0, self.width(), self.height())
            if card_fav_rect(rect_f).contains(pos):
                self.favorite_toggled.emit(self.game.id)
                return
            if card_quick_play_rect(rect_f).contains(pos):
                self.launch_requested.emit(self.game.id)
                return
            if self._hovered and card_hover_play_rect(rect_f).contains(pos):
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
        painter = QPainter(self)
        paint_game_card_to_painter(
            painter,
            QRectF(0, 0, self.width(), self.height()),
            self.game,
            size_key=self._size_key,
            selected=self._selected,
            hovered=self._hovered,
            running=self._running,
            elapsed_seconds=self._elapsed,
            cover_pm=self._cover_pm,
            icon_pm=self._icon_pm,
        )
