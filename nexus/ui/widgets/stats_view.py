from datetime import datetime
from typing import Optional

from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt5.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ...config import get_platform_info
from ...models import Game
from ...utils import format_playtime, format_relative_time
from ..theme import get_current_theme


def _px_font(px: int, bold: bool = False) -> QFont:
    f = QFont("Segoe UI")
    f.setPixelSize(px)
    f.setWeight(QFont.Bold if bold else QFont.Normal)
    return f


def _fmt_short_date(iso_day: str) -> str:
    try:
        dt = datetime.strptime(iso_day[:10], "%Y-%m-%d")
        return dt.strftime("%d/%m")
    except Exception:
        return iso_day[-5:]


def _fmt_axis_value(seconds: int) -> str:
    if seconds <= 0:
        return "0"
    if seconds >= 3600:
        h = seconds / 3600
        return f"{h:.0f}g" if abs(h - round(h)) < 0.1 else f"{h:.1f}g"
    return f"{max(1, seconds // 60)}p"


class _DailyBarChartWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(210)
        self.setMouseTracking(True)
        self._data: list[tuple[str, int]] = []
        self._bar_rects: list[tuple[QRectF, str, int]] = []
        self._hover_idx: int = -1

    def set_data(self, daily: list[tuple[str, int]]) -> None:
        self._data = list(daily or [])
        self._hover_idx = -1
        self.update()

    def mouseMoveEvent(self, event):
        new_idx = -1
        for i, (rect, day_str, secs) in enumerate(self._bar_rects):
            hit = QRectF(rect.left() - 2, 16, rect.width() + 4, self.height() - 32)
            if hit.contains(event.pos()):
                new_idx = i
                try:
                    dt_lbl = datetime.strptime(day_str[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
                except Exception:
                    dt_lbl = day_str
                val_txt = format_playtime(secs) if secs > 0 else "Chưa chơi"
                QToolTip.showText(event.globalPos(), f"Ngày {dt_lbl}: {val_txt}", self)
                break
        if new_idx != self._hover_idx:
            self._hover_idx = new_idx
            if new_idx < 0:
                QToolTip.hideText()
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        theme = get_current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        self._bar_rects = []

        if not self._data:
            p.setFont(_px_font(13))
            p.setPen(QColor(theme["text_muted"]))
            p.drawText(self.rect(), Qt.AlignCenter, "Chưa có dữ liệu phiên chơi.")
            return

        total_sec = sum(max(0, s) for _, s in self._data)
        max_sec = max((max(0, s) for _, s in self._data), default=0)
        pad_left, pad_right, pad_top, pad_bottom = 42, 14, 16, 30
        plot_w = max(10, w - pad_left - pad_right)
        plot_h = max(10, h - pad_top - pad_bottom)

        # Nice ceiling
        scale_max = max(max_sec, 1800)  # minimum 30m axis when empty/tiny
        if scale_max >= 3600:
            hours_ceil = int((scale_max + 3599) // 3600)
            scale_max = hours_ceil * 3600
        else:
            mins_ceil = max(30, int(((scale_max // 60) + 14) // 15) * 15)
            scale_max = mins_ceil * 60

        # Grid lines + Y labels
        p.setFont(_px_font(10))
        grid_color = QColor(theme["border"])
        for step in range(4):
            frac = step / 3.0
            y = pad_top + plot_h * (1.0 - frac)
            p.setPen(QPen(grid_color, 1))
            p.drawLine(pad_left, int(y), w - pad_right, int(y))
            p.setPen(QColor(theme["text_muted"]))
            lbl = _fmt_axis_value(int(round(scale_max * frac)))
            p.drawText(QRectF(0, y - 8, pad_left - 6, 16), Qt.AlignRight | Qt.AlignVCenter, lbl)

        n = len(self._data)
        slot_w = plot_w / max(1, n)
        bar_w = max(6.0, min(30.0, slot_w * 0.62))
        accent = QColor(theme["accent"])
        accent2 = QColor(theme["accent2"])
        label_stride = 1 if n <= 7 else (2 if n <= 14 else 5)

        for idx, (day_str, secs) in enumerate(self._data):
            secs = max(0, secs)
            cx = pad_left + idx * slot_w + slot_w / 2.0
            bx = cx - bar_w / 2.0
            if secs > 0:
                bh = max(5.0, (secs / scale_max) * plot_h)
            else:
                bh = 3.0
            by = pad_top + plot_h - bh
            bar_rect = QRectF(bx, by, bar_w, bh)
            self._bar_rects.append((bar_rect, day_str, secs))

            is_hover = idx == self._hover_idx
            if secs > 0:
                grad = QLinearGradient(bx, by, bx, pad_top + plot_h)
                if is_hover:
                    grad.setColorAt(0.0, QColor("#34D399"))
                    grad.setColorAt(1.0, accent)
                else:
                    grad.setColorAt(0.0, accent)
                    grad.setColorAt(1.0, accent2)
                p.setBrush(grad)
            else:
                empty_c = QColor(theme["border_strong"])
                empty_c.setAlpha(150 if is_hover else 95)
                p.setBrush(empty_c)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(bar_rect, min(6.0, bar_w / 2.0), min(6.0, bar_w / 2.0))

            if idx % label_stride == 0 or idx == n - 1:
                p.setFont(_px_font(10, bold=is_hover))
                p.setPen(QColor(theme["text_primary"] if is_hover else theme["text_muted"]))
                p.drawText(
                    QRectF(cx - 22, pad_top + plot_h + 7, 44, 18),
                    Qt.AlignCenter,
                    _fmt_short_date(day_str),
                )

        if total_sec == 0:
            p.setFont(_px_font(12))
            p.setPen(QColor(theme["text_secondary"]))
            p.drawText(
                QRectF(pad_left, pad_top, plot_w, plot_h - 14),
                Qt.AlignCenter,
                "Chưa có phiên chơi nào trong khoảng thời gian này — bấm Chơi để bắt đầu ghi nhận!",
            )


class StatsView(QWidget):
    launch_game_requested = pyqtSignal(int)
    delete_session_requested = pyqtSignal(int)
    range_changed = pyqtSignal(int)
    export_wrapped_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._days = 14
        self._last_payload: Optional[tuple] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._host = QWidget()
        self._root = QVBoxLayout(self._host)
        self._root.setContentsMargins(22, 16, 22, 22)
        self._root.setSpacing(14)

        # Header + Day Range selector
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self._title_lbl = QLabel("Thống kê & Lịch sử chơi")
        self._title_lbl.setStyleSheet("font-size: 20px; font-weight: 800; color: #F8FAFC;")
        self._sub_lbl = QLabel("Theo dõi tổng giờ chơi, thói quen hàng ngày, top game và các phiên gần đây.")
        self._sub_lbl.setStyleSheet("font-size: 12px; color: #7A88A8;")
        title_col.addWidget(self._title_lbl)
        title_col.addWidget(self._sub_lbl)
        hdr.addLayout(title_col, 1)

        seg = QFrame()
        seg.setObjectName("SegmentGroup")
        seg_lay = QHBoxLayout(seg)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(2)
        self._range_group = QButtonGroup(self)
        self._range_group.setExclusive(True)
        self._range_btns: dict[int, QPushButton] = {}
        for d in (7, 14, 30):
            b = QPushButton(f"{d} ngày")
            b.setObjectName("SegmentButton")
            b.setCheckable(True)
            b.setChecked(d == self._days)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked=False, val=d: self._on_range_click(val))
            self._range_group.addButton(b)
            seg_lay.addWidget(b)
            self._range_btns[d] = b
        hdr.addWidget(seg)
        btn_wrap = QPushButton("Xuất Thẻ Game thủ (PNG)")
        btn_wrap.setObjectName("AccentButton")
        btn_wrap.setFixedHeight(32)
        btn_wrap.setStyleSheet("padding: 4px 12px; font-size: 11px; font-weight: 700; border-radius: 9px;")
        btn_wrap.setCursor(Qt.PointingHandCursor)
        btn_wrap.clicked.connect(self.export_wrapped_requested.emit)
        hdr.addWidget(btn_wrap)
        self._root.addLayout(hdr)

        # 4 KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_total = self._make_kpi_card("TỔNG GIỜ CHƠI", "Chưa chơi", "Tổng hợp thư viện hiện tại")
        self._kpi_sessions = self._make_kpi_card("PHIÊN CHƠI ĐÃ GHI", "0", "Trung bình: —")
        self._kpi_games = self._make_kpi_card("GAME ĐÃ CHƠI", "0 / 0", "Đã từng mở ít nhất 1 lần")
        self._kpi_longest = self._make_kpi_card("PHIÊN DÀI NHẤT", "—", "Kỷ lục 1 lần ngồi chơi")
        for card, _, _ in (self._kpi_total, self._kpi_sessions, self._kpi_games, self._kpi_longest):
            kpi_row.addWidget(card, 1)
        self._root.addLayout(kpi_row)

        # Mid row: Daily Chart + Top Games
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        chart_card, chart_lay = self._make_section_card("GIỜ CHƠI THEO NGÀY")
        self._chart_subtitle = QLabel("14 ngày gần nhất • Di chuột vào từng cột để xem chi tiết")
        self._chart_subtitle.setStyleSheet("font-size: 11px; color: #7A88A8;")
        chart_lay.addWidget(self._chart_subtitle)
        self._chart = _DailyBarChartWidget()
        chart_lay.addWidget(self._chart, 1)
        mid_row.addWidget(chart_card, 3)

        top_card, self._top_lay = self._make_section_card("TOP GAME CHƠI NHIỀU NHẤT")
        self._top_body = QVBoxLayout()
        self._top_body.setSpacing(8)
        self._top_lay.addLayout(self._top_body)
        self._top_lay.addStretch()
        mid_row.addWidget(top_card, 2)
        self._root.addLayout(mid_row)

        # Bottom row: Platform Breakdown + Recent History
        bot_row = QHBoxLayout()
        bot_row.setSpacing(12)

        plat_card, plat_lay = self._make_section_card("PHÂN BỔ THEO NỀN TẢNG")
        self._plat_body = QVBoxLayout()
        self._plat_body.setSpacing(8)
        plat_lay.addLayout(self._plat_body)
        plat_lay.addStretch()
        bot_row.addWidget(plat_card, 2)

        hist_card, hist_lay = self._make_section_card("LỊCH SỬ CHƠI GẦN ĐÂY")
        self._hist_body = QVBoxLayout()
        self._hist_body.setSpacing(6)
        hist_lay.addLayout(self._hist_body)
        hist_lay.addStretch()
        bot_row.addWidget(hist_card, 3)
        self._root.addLayout(bot_row)

        # Achievements & Laptop Telemetry row
        extra_row = QHBoxLayout()
        extra_row.setSpacing(12)
        ach_card, ach_lay = self._make_section_card("HUY HIỆU & THÀNH TỰU NEXUS")
        self._ach_body = QVBoxLayout()
        self._ach_body.setSpacing(6)
        ach_lay.addLayout(self._ach_body)
        ach_lay.addStretch()
        extra_row.addWidget(ach_card, 1)

        tel_card, tel_lay = self._make_section_card("SỨC KHỎE LAPTOP THEO GAME")
        self._tel_body = QVBoxLayout()
        self._tel_body.setSpacing(6)
        tel_lay.addLayout(self._tel_body)
        tel_lay.addStretch()
        extra_row.addWidget(tel_card, 1)
        self._root.addLayout(extra_row)

        self._root.addStretch()
        scroll.setWidget(self._host)
        outer.addWidget(scroll)

    def _make_kpi_card(self, label: str, value: str, sub: str):
        theme = get_current_theme()
        card = QFrame()
        card.setObjectName("MonitorCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(15, 13, 15, 13)
        lay.setSpacing(4)
        l_lbl = QLabel(label)
        l_lbl.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {theme['text_muted']}; letter-spacing: 0.6px;")
        v_lbl = QLabel(value)
        v_lbl.setStyleSheet(f"font-size: 20px; font-weight: 800; color: {theme['text_primary']};")
        s_lbl = QLabel(sub)
        s_lbl.setStyleSheet(f"font-size: 11px; color: {theme['text_secondary']};")
        lay.addWidget(l_lbl)
        lay.addWidget(v_lbl)
        lay.addWidget(s_lbl)
        return card, v_lbl, s_lbl

    def _make_section_card(self, title: str):
        theme = get_current_theme()
        card = QFrame()
        card.setObjectName("MonitorCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)
        lbl = QLabel(title)
        lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['text_muted']}; letter-spacing: 0.6px;")
        lay.addWidget(lbl)
        return card, lay

    def _clear_layout(self, lay: QVBoxLayout) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())  # type: ignore[arg-type]

    def _on_range_click(self, days: int) -> None:
        self._days = days
        self.range_changed.emit(days)

    def current_days(self) -> int:
        return self._days

    def refresh_theme(self) -> None:
        theme = get_current_theme()
        self._title_lbl.setStyleSheet(f"font-size: 20px; font-weight: 800; color: {theme['text_primary']};")
        self._sub_lbl.setStyleSheet(f"font-size: 12px; color: {theme['text_muted']};")
        self._chart_subtitle.setStyleSheet(f"font-size: 11px; color: {theme['text_muted']};")
        if self._last_payload is not None:
            self.set_data(*self._last_payload)
        self._chart.update()

    def set_data(
        self,
        summary: dict,
        daily: list[tuple[str, int]],
        top_games: list[Game],
        platform_breakdown: list[tuple[str, int, int]],
        history: list[dict],
        days: int = 14,
    ) -> None:
        theme = get_current_theme()
        self._days = days
        self._last_payload = (summary, daily, top_games, platform_breakdown, history, days)
        if days in self._range_btns:
            self._range_btns[days].setChecked(True)

        total_sec = int(summary.get("total_seconds", 0))
        sessions = int(summary.get("total_sessions", 0))
        launches = int(summary.get("total_launches", 0))
        played = int(summary.get("played_games_count", 0))
        total_g = int(summary.get("total_games_count", 0))
        avg_sec = int(summary.get("avg_session_seconds", 0))
        max_sec = int(summary.get("longest_session_seconds", 0))

        self._kpi_total[1].setText(format_playtime(total_sec))
        self._kpi_total[2].setText(f"Tổng {launches} lượt mở game")
        self._kpi_sessions[1].setText(str(sessions))
        self._kpi_sessions[2].setText(f"Trung bình: {format_playtime(avg_sec) if avg_sec > 0 else '—'}")
        self._kpi_games[1].setText(f"{played} / {total_g}")
        pct = int(round((played / total_g) * 100)) if total_g > 0 else 0
        self._kpi_games[2].setText(f"Đã trải nghiệm {pct}% thư viện")
        self._kpi_longest[1].setText(format_playtime(max_sec) if max_sec > 0 else "—")
        self._kpi_longest[2].setText("Kỷ lục 1 phiên chơi")

        self._chart_subtitle.setText(f"{days} ngày gần nhất • Di chuột vào từng cột để xem chi tiết")
        self._chart.set_data(daily)

        # Top games list
        self._clear_layout(self._top_body)
        if not top_games:
            empty_t = QLabel("Chưa có game nào được ghi nhận thời gian chơi.")
            empty_t.setWordWrap(True)
            empty_t.setStyleSheet(f"font-size: 12px; color: {theme['text_muted']}; padding: 14px 0;")
            self._top_body.addWidget(empty_t)
        else:
            top_max = max(1, max(g.total_playtime_seconds for g in top_games))
            for rank, g in enumerate(top_games[:6], start=1):
                row_w = QWidget()
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(0, 2, 0, 2)
                rl.setSpacing(8)

                rk_lbl = QLabel(f"#{rank}")
                rk_lbl.setFixedWidth(22)
                rk_color = "#F59E0B" if rank == 1 else (theme["accent"] if rank <= 3 else theme["text_muted"])
                rk_lbl.setStyleSheet(f"font-size: 12px; font-weight: 800; color: {rk_color};")
                rl.addWidget(rk_lbl)

                col = QVBoxLayout()
                col.setSpacing(3)
                top_line = QHBoxLayout()
                name_lbl = QLabel(g.title)
                name_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {theme['text_primary']};")
                time_lbl = QLabel(format_playtime(g.total_playtime_seconds))
                time_lbl.setStyleSheet(f"font-size: 11px; color: {theme['text_secondary']}; font-weight: 600;")
                top_line.addWidget(name_lbl, 1)
                top_line.addWidget(time_lbl)
                col.addLayout(top_line)

                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setValue(max(4, int((g.total_playtime_seconds / top_max) * 100)) if g.total_playtime_seconds > 0 else 0)
                bar.setTextVisible(False)
                bar.setFixedHeight(5)
                bar.setStyleSheet(
                    f"QProgressBar {{ background-color: {theme['bg']}; border: none; border-radius: 2px; }}"
                    f"QProgressBar::chunk {{ background-color: {theme['accent']}; border-radius: 2px; }}"
                )
                col.addWidget(bar)
                rl.addLayout(col, 1)

                play_btn = QPushButton("▶")
                play_btn.setObjectName("PlayButton")
                play_btn.setFixedSize(26, 26)
                play_btn.setCursor(Qt.PointingHandCursor)
                play_btn.setStyleSheet("padding: 0px; font-size: 10px; border-radius: 13px;")
                play_btn.setToolTip(f"Chơi ngay {g.title}")
                play_btn.clicked.connect(lambda checked=False, gid=g.id: gid is not None and self.launch_game_requested.emit(gid))
                rl.addWidget(play_btn)
                self._top_body.addWidget(row_w)

        # Platform breakdown
        self._clear_layout(self._plat_body)
        if not platform_breakdown:
            empty_p = QLabel("Chưa có dữ liệu nền tảng.")
            empty_p.setStyleSheet(f"font-size: 12px; color: {theme['text_muted']}; padding: 10px 0;")
            self._plat_body.addWidget(empty_p)
        else:
            sum_plat_sec = sum(s for _, s, _ in platform_breakdown)
            sum_plat_cnt = max(1, sum(c for _, _, c in platform_breakdown))
            for pkey, psec, pcnt in platform_breakdown:
                pinfo = get_platform_info(pkey)
                ratio = (psec / sum_plat_sec) if sum_plat_sec > 0 else (pcnt / sum_plat_cnt)
                pct_val = int(round(ratio * 100))

                pw = QWidget()
                pl = QVBoxLayout(pw)
                pl.setContentsMargins(0, 2, 0, 2)
                pl.setSpacing(3)

                head = QHBoxLayout()
                head.setSpacing(7)
                dot = QLabel()
                dot.setFixedSize(8, 8)
                dot.setStyleSheet(f"background-color: {pinfo['color']}; border-radius: 4px;")
                nm = QLabel(f"{pinfo['label']} ({pcnt} game)")
                nm.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {theme['text_primary']};")
                val = QLabel(f"{format_playtime(psec)} • {pct_val}%" if sum_plat_sec > 0 else f"{pcnt} game • {pct_val}%")
                val.setStyleSheet(f"font-size: 11px; color: {theme['text_secondary']};")
                head.addWidget(dot)
                head.addWidget(nm, 1)
                head.addWidget(val)
                pl.addLayout(head)

                pbar = QProgressBar()
                pbar.setRange(0, 100)
                pbar.setValue(max(2, pct_val) if pct_val > 0 else 0)
                pbar.setTextVisible(False)
                pbar.setFixedHeight(6)
                pbar.setStyleSheet(
                    f"QProgressBar {{ background-color: {theme['bg']}; border: none; border-radius: 3px; }}"
                    f"QProgressBar::chunk {{ background-color: {pinfo['color']}; border-radius: 3px; }}"
                )
                pl.addWidget(pbar)
                self._plat_body.addWidget(pw)

        # Recent play history
        self._clear_layout(self._hist_body)
        if not history:
            empty_h = QLabel("Lịch sử phiên chơi đang trống. Mỗi lần bạn mở game từ Nexus, phiên chơi sẽ được lưu tại đây.")
            empty_h.setWordWrap(True)
            empty_h.setStyleSheet(f"font-size: 12px; color: {theme['text_muted']}; padding: 12px 0;")
            self._hist_body.addWidget(empty_h)
        else:
            for rec in history[:14]:
                row_f = QFrame()
                row_f.setStyleSheet(
                    f"QFrame {{ background-color: {theme['bg']}; border: 1px solid {theme['border']}; border-radius: 9px; }}"
                )
                hl = QHBoxLayout(row_f)
                hl.setContentsMargins(10, 7, 10, 7)
                hl.setSpacing(8)

                pinfo = get_platform_info(rec["platform"])
                dot = QLabel()
                dot.setFixedSize(7, 7)
                dot.setStyleSheet(f"background-color: {pinfo['color']}; border-radius: 3px; border: none;")
                hl.addWidget(dot)

                tcol = QVBoxLayout()
                tcol.setSpacing(1)
                g_lbl = QLabel(rec["title"])
                g_lbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {theme['text_primary']}; border: none;")
                when_lbl = QLabel(format_relative_time(rec["started_at"]))
                when_lbl.setStyleSheet(f"font-size: 10px; color: {theme['text_muted']}; border: none;")
                tcol.addWidget(g_lbl)
                tcol.addWidget(when_lbl)
                hl.addLayout(tcol, 1)

                dur_lbl = QLabel(format_playtime(rec["duration_seconds"]))
                dur_lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {theme['play']}; border: none;")
                hl.addWidget(dur_lbl)

                btn_play = QPushButton("▶")
                btn_play.setObjectName("SecondaryButton")
                btn_play.setFixedSize(26, 26)
                btn_play.setCursor(Qt.PointingHandCursor)
                btn_play.setStyleSheet("padding: 0px; font-size: 10px; border-radius: 7px;")
                btn_play.setToolTip("Chơi lại trò chơi này")
                btn_play.clicked.connect(
                    lambda checked=False, gid=rec["game_id"]: self.launch_game_requested.emit(gid)
                )
                hl.addWidget(btn_play)

                btn_del = QPushButton("×")
                btn_del.setObjectName("DangerButton")
                btn_del.setFixedSize(26, 26)
                btn_del.setCursor(Qt.PointingHandCursor)
                btn_del.setStyleSheet("padding: 0px; font-size: 13px; font-weight: 700; border-radius: 7px;")
                btn_del.setToolTip("Xóa phiên chơi này khỏi lịch sử")
                btn_del.clicked.connect(
                    lambda checked=False, sid=rec["session_id"]: self.delete_session_requested.emit(sid)
                )
                hl.addWidget(btn_del)

                self._hist_body.addWidget(row_f)

    def set_extras(self, achievements: list[dict], telemetry_rows: list[dict]) -> None:
        theme = get_current_theme()
        self._clear_layout(self._ach_body)
        if not achievements:
            self._ach_body.addWidget(QLabel("Chưa có dữ liệu thành tựu."))
        else:
            unlocked_cnt = sum(1 for a in achievements if a.get("unlocked"))
            sum_lbl = QLabel(f"Đã mở khóa {unlocked_cnt}/{len(achievements)} huy hiệu")
            sum_lbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {theme['accent']};")
            self._ach_body.addWidget(sum_lbl)
            for a in achievements:
                col = a["color"] if a.get("unlocked") else theme["text_muted"]
                mark = "★" if a.get("unlocked") else f"{a.get('progress_pct', 0)}%"
                lbl = QLabel(f"[{mark}]  {a['title']} — {a['desc']}")
                lbl.setWordWrap(True)
                lbl.setStyleSheet(f"font-size: 11px; color: {col}; font-weight: {'700' if a.get('unlocked') else '500'};")
                self._ach_body.addWidget(lbl)

        self._clear_layout(self._tel_body)
        if not telemetry_rows:
            empty = QLabel("Chơi game từ Nexus (>15 giây) để tự động đo CPU, RAM đỉnh và mức tụt pin.")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"font-size: 12px; color: {theme['text_muted']};")
            self._tel_body.addWidget(empty)
        else:
            for r in telemetry_rows[:8]:
                batt_s = f" • Pin -{r['avg_battery_drain']:.0f}%" if r.get("avg_battery_drain") is not None else ""
                lbl = QLabel(
                    f"• {r['title']}: CPU TB {r['avg_cpu']}% (đỉnh {r['peak_cpu']}%) • RAM đỉnh {r['peak_ram_pct']}%{batt_s}"
                )
                lbl.setWordWrap(True)
                lbl.setStyleSheet(f"font-size: 11px; color: {theme['text_primary']};")
                self._tel_body.addWidget(lbl)
