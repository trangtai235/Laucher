from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

from ..config import AVATAR_FRAMES, PRESENCE_MODES

_FRAME_MAP = {f["key"]: f["colors"] for f in AVATAR_FRAMES}


def avatar_contrast_text(hex_color: str) -> str:
    h = (hex_color or "#38BDF8").lstrip("#")
    if len(h) != 6:
        return "#08101A"
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        return "#08101A" if lum >= 150 else "#F8FAFC"
    except ValueError:
        return "#08101A"


def draw_avatar_preset_glyph(painter: QPainter, preset: str, rect: QRectF, color: QColor) -> None:
    """Draw lightweight vector gamer presets via QPainter (no SVG dependency)."""
    cx, cy = rect.center().x(), rect.center().y()
    s = min(rect.width(), rect.height()) * 0.50
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setBrush(color)
    painter.setPen(Qt.NoPen)

    if preset == "controller":
        painter.drawRoundedRect(QRectF(cx - s * 0.92, cy - s * 0.42, s * 1.84, s * 0.88), s * 0.36, s * 0.36)
        painter.setPen(QPen(QColor(0, 0, 0, 120), max(1.4, s * 0.11), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx - s * 0.58, cy), QPointF(cx - s * 0.24, cy))
        painter.drawLine(QPointF(cx - s * 0.41, cy - s * 0.17), QPointF(cx - s * 0.41, cy + s * 0.17))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 130))
        painter.drawEllipse(QPointF(cx + s * 0.38, cy - s * 0.11), s * 0.10, s * 0.10)
        painter.drawEllipse(QPointF(cx + s * 0.56, cy + s * 0.08), s * 0.10, s * 0.10)
    elif preset == "crown":
        poly = QPolygonF([
            QPointF(cx - s * 0.78, cy + s * 0.48),
            QPointF(cx - s * 0.88, cy - s * 0.28),
            QPointF(cx - s * 0.34, cy + s * 0.05),
            QPointF(cx, cy - s * 0.56),
            QPointF(cx + s * 0.34, cy + s * 0.05),
            QPointF(cx + s * 0.88, cy - s * 0.28),
            QPointF(cx + s * 0.78, cy + s * 0.48),
        ])
        painter.drawPolygon(poly)
        painter.drawRoundedRect(QRectF(cx - s * 0.78, cy + s * 0.52, s * 1.56, s * 0.18), 2, 2)
    elif preset == "bolt":
        poly = QPolygonF([
            QPointF(cx + s * 0.14, cy - s * 0.84),
            QPointF(cx - s * 0.56, cy + s * 0.06),
            QPointF(cx - s * 0.02, cy + s * 0.06),
            QPointF(cx - s * 0.18, cy + s * 0.84),
            QPointF(cx + s * 0.58, cy - s * 0.10),
            QPointF(cx + s * 0.04, cy - s * 0.10),
        ])
        painter.drawPolygon(poly)
    elif preset == "star":
        import math

        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = s * 0.86 if i % 2 == 0 else s * 0.38
            pts.append(QPointF(cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
        painter.drawPolygon(QPolygonF(pts))
    elif preset == "shield":
        path = QPainterPath()
        path.moveTo(cx, cy - s * 0.84)
        path.lineTo(cx + s * 0.74, cy - s * 0.48)
        path.lineTo(cx + s * 0.62, cy + s * 0.20)
        path.quadTo(cx + s * 0.32, cy + s * 0.70, cx, cy + s * 0.86)
        path.quadTo(cx - s * 0.32, cy + s * 0.70, cx - s * 0.62, cy + s * 0.20)
        path.lineTo(cx - s * 0.74, cy - s * 0.48)
        path.closeSubpath()
        painter.drawPath(path)
    elif preset == "flame":
        path = QPainterPath()
        path.moveTo(cx, cy - s * 0.88)
        path.cubicTo(cx + s * 0.72, cy - s * 0.28, cx + s * 0.78, cy + s * 0.42, cx, cy + s * 0.84)
        path.cubicTo(cx - s * 0.78, cy + s * 0.42, cx - s * 0.72, cy - s * 0.28, cx, cy - s * 0.88)
        painter.drawPath(path)
    elif preset == "sword":
        painter.setPen(QPen(color, max(2.2, s * 0.24), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx - s * 0.56, cy + s * 0.56), QPointF(cx + s * 0.64, cy - s * 0.64))
        painter.drawLine(QPointF(cx - s * 0.42, cy + s * 0.02), QPointF(cx - s * 0.02, cy + s * 0.42))
    elif preset == "diamond":
        poly = QPolygonF([
            QPointF(cx - s * 0.48, cy - s * 0.52),
            QPointF(cx + s * 0.48, cy - s * 0.52),
            QPointF(cx + s * 0.86, cy - s * 0.08),
            QPointF(cx, cy + s * 0.78),
            QPointF(cx - s * 0.86, cy - s * 0.08),
        ])
        painter.drawPolygon(poly)
    elif preset == "cat":
        painter.drawEllipse(QPointF(cx, cy + s * 0.14), s * 0.62, s * 0.52)
        painter.drawPolygon(QPolygonF([
            QPointF(cx - s * 0.56, cy - s * 0.06),
            QPointF(cx - s * 0.48, cy - s * 0.68),
            QPointF(cx - s * 0.12, cy - s * 0.28),
        ]))
        painter.drawPolygon(QPolygonF([
            QPointF(cx + s * 0.56, cy - s * 0.06),
            QPointF(cx + s * 0.48, cy - s * 0.68),
            QPointF(cx + s * 0.12, cy - s * 0.28),
        ]))
    elif preset == "rocket":
        path = QPainterPath()
        path.moveTo(cx, cy - s * 0.86)
        path.quadTo(cx + s * 0.50, cy - s * 0.20, cx + s * 0.32, cy + s * 0.54)
        path.lineTo(cx - s * 0.32, cy + s * 0.54)
        path.quadTo(cx - s * 0.50, cy - s * 0.20, cx, cy - s * 0.86)
        painter.drawPath(path)
        painter.drawPolygon(QPolygonF([
            QPointF(cx - s * 0.30, cy + s * 0.22),
            QPointF(cx - s * 0.68, cy + s * 0.68),
            QPointF(cx - s * 0.22, cy + s * 0.54),
        ]))
        painter.drawPolygon(QPolygonF([
            QPointF(cx + s * 0.30, cy + s * 0.22),
            QPointF(cx + s * 0.68, cy + s * 0.68),
            QPointF(cx + s * 0.22, cy + s * 0.54),
        ]))
    elif preset == "headset":
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(color, max(2.0, s * 0.20), Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(QRectF(cx - s * 0.64, cy - s * 0.62, s * 1.28, s * 1.16), 0 * 16, 180 * 16)
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(cx - s * 0.78, cy - s * 0.04, s * 0.30, s * 0.60), s * 0.12, s * 0.12)
        painter.drawRoundedRect(QRectF(cx + s * 0.48, cy - s * 0.04, s * 0.30, s * 0.60), s * 0.12, s * 0.12)
    painter.restore()


def frame_pen(frame_key: str, rect: QRectF, width: float) -> Optional[QPen]:
    colors = _FRAME_MAP.get(frame_key or "none", [])
    if not colors:
        return None
    if len(colors) == 1:
        return QPen(QColor(colors[0]), width)
    if len(colors) > 2:
        grad = QConicalGradient(rect.center(), 45)
        n = len(colors)
        for idx, c in enumerate(colors):
            grad.setColorAt(idx / n, QColor(c))
        grad.setColorAt(1.0, QColor(colors[0]))
        return QPen(QBrush(grad), width)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0.0, QColor(colors[0]))
    grad.setColorAt(1.0, QColor(colors[1]))
    return QPen(QBrush(grad), width)


def render_avatar_pixmap(
    size: int,
    display_name: str = "N",
    avatar_color: str = "#38BDF8",
    photo_path: str = "",
    avatar_frame: str = "none",
    avatar_preset: str = "",
    presence_dot: Optional[str] = None,
    dot_border_color: str = "#0F1624",
) -> QPixmap:
    """Render circular user avatar with optional photo, preset glyph, frame, and status dot."""
    sz = max(16, int(size))
    out = QPixmap(sz, sz)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    has_frame = bool(_FRAME_MAP.get(avatar_frame or "none"))
    ring_w = max(2.0, sz * 0.075) if has_frame else 0.0
    inset = ring_w + (1.0 if has_frame else 0.0)
    inner = QRectF(inset, inset, sz - inset * 2, sz - inset * 2)

    clip = QPainterPath()
    clip.addEllipse(inner)
    p.save()
    p.setClipPath(clip)

    drew_photo = False
    if photo_path and Path(photo_path).is_file():
        src = QPixmap(photo_path)
        if not src.isNull():
            iw, ih = src.width(), src.height()
            side = min(iw, ih)
            cropped = src.copy((iw - side) // 2, (ih - side) // 2, side, side).scaled(
                int(round(inner.width())),
                int(round(inner.height())),
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            p.drawPixmap(int(round(inner.x())), int(round(inner.y())), cropped)
            drew_photo = True

    if not drew_photo:
        base_c = QColor(avatar_color or "#38BDF8")
        grad = QLinearGradient(inner.topLeft(), inner.bottomRight())
        grad.setColorAt(0.0, base_c.lighter(115))
        grad.setColorAt(1.0, base_c.darker(118))
        p.fillRect(inner, grad)
        fg = QColor(avatar_contrast_text(avatar_color))
        if avatar_preset:
            draw_avatar_preset_glyph(p, avatar_preset, inner, fg)
        else:
            initial = (display_name.strip()[:1] or "N").upper()
            f = QFont("Segoe UI", max(8, int(inner.height() * 0.42)), QFont.Bold)
            p.setFont(f)
            p.setPen(fg)
            p.drawText(inner, Qt.AlignCenter, initial)

    p.restore()

    if has_frame:
        fr_rect = QRectF(ring_w / 2.0, ring_w / 2.0, sz - ring_w, sz - ring_w)
        pen = frame_pen(avatar_frame, fr_rect, ring_w)
        if pen is not None:
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(fr_rect)

    if presence_dot is not None:
        d_col = QColor(PRESENCE_MODES.get(presence_dot, {"color": "#64748B"})["color"])
        dot_r = max(3.8, sz * 0.16)
        cx = sz - dot_r - 1.0
        cy = sz - dot_r - 1.0
        p.setBrush(QColor(dot_border_color))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, cy), dot_r + 1.8, dot_r + 1.8)
        p.setBrush(d_col)
        p.drawEllipse(QPointF(cx, cy), dot_r, dot_r)

    p.end()
    return out


def draw_google_g_icon(size: int = 18) -> QIcon:
    """Draw a crisp 4-color Google 'G' mark using QPainter (zero external files/SVG)."""
    sz = max(14, int(size))
    pm = QPixmap(sz, sz)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pad = sz * 0.14
    rect = QRectF(pad, pad, sz - pad * 2, sz - pad * 2)
    pen_w = max(2.2, sz * 0.19)

    for start_deg, span_deg, hex_col in (
        (45, 95, "#EA4335"),   # red
        (140, 80, "#FBBC05"),  # yellow
        (220, 95, "#34A853"),  # green
        (-45, 50, "#4285F4"),  # blue right arc
    ):
        p.setPen(QPen(QColor(hex_col), pen_w, Qt.SolidLine, Qt.FlatCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(rect, start_deg * 16, span_deg * 16)

    # Blue horizontal crossbar
    cy = sz / 2.0
    p.setPen(QPen(QColor("#4285F4"), pen_w * 0.92, Qt.SolidLine, Qt.FlatCap))
    p.drawLine(QPointF(sz * 0.52, cy), QPointF(sz - pad, cy))
    p.end()
    return QIcon(pm)
