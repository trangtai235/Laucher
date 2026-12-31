from datetime import datetime
from pathlib import Path

from .database import GameDatabase
from .models import Game
from .utils import format_playtime

ACHIEVEMENT_DEFS: tuple[dict, ...] = (
    {"key": "first_play", "title": "Bước chân đầu tiên", "desc": "Mở game lần đầu trên Nexus", "color": "#38BDF8"},
    {"key": "collector_5", "title": "Tủ game nhỏ", "desc": "Có ít nhất 5 game trong thư viện", "color": "#818CF8"},
    {"key": "collector_20", "title": "Nhà sưu tập", "desc": "Sở hữu 20 game trong thư viện", "color": "#A78BFA"},
    {"key": "hours_10", "title": "Người chơi nhiệt huyết", "desc": "Đạt tổng 10 giờ chơi", "color": "#34D399"},
    {"key": "hours_100", "title": "Chiến thần 100 giờ", "desc": "Đạt tổng 100 giờ chơi", "color": "#F59E0B"},
    {"key": "finisher_1", "title": "Phá đảo đầu tay", "desc": "Hoàn thành 1 tựa game", "color": "#10B981"},
    {"key": "finisher_5", "title": "Thợ săn danh hiệu", "desc": "Hoàn thành 5 tựa game", "color": "#F97316"},
    {"key": "night_owl", "title": "Cú đêm chính hiệu", "desc": "Chơi game trong khung 00:00 – 04:59", "color": "#6366F1"},
    {"key": "social_1", "title": "Có hội có phường", "desc": "Kết bạn ít nhất 1 người chơi trên Nexus", "color": "#EC4899"},
    {"key": "critic_3", "title": "Nhà phê bình", "desc": "Đánh giá sao cho ít nhất 3 game", "color": "#FBBF24"},
)


def evaluate_achievements(
    games: list[Game],
    sessions: list[dict],
    friends_count: int = 0,
) -> list[dict]:
    visible = [g for g in games if not g.is_hidden]
    total_games = len(visible)
    total_sec = sum(max(0, int(g.total_playtime_seconds or 0)) for g in games)
    total_hours = total_sec / 3600.0
    total_plays = sum(max(0, int(g.play_count or 0)) for g in games)
    completed = sum(1 for g in visible if (g.completion_status or "") == "completed")
    rated = sum(1 for g in visible if int(g.rating or 0) > 0)

    night_session = False
    for s in sessions or []:
        raw = str(s.get("started_at") or "").strip()
        if not raw:
            continue
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if 0 <= dt.hour < 5:
                night_session = True
                break
        except Exception:
            continue

    progress_map = {
        "first_play": (min(1, total_plays + len(sessions)), 1),
        "collector_5": (min(5, total_games), 5),
        "collector_20": (min(20, total_games), 20),
        "hours_10": (min(10.0, total_hours), 10.0),
        "hours_100": (min(100.0, total_hours), 100.0),
        "finisher_1": (min(1, completed), 1),
        "finisher_5": (min(5, completed), 5),
        "night_owl": (1 if night_session else 0, 1),
        "social_1": (min(1, int(friends_count or 0)), 1),
        "critic_3": (min(3, rated), 3),
    }

    results: list[dict] = []
    for spec in ACHIEVEMENT_DEFS:
        cur, goal = progress_map[spec["key"]]
        unlocked = cur >= goal
        pct = int(round((cur / goal) * 100)) if goal else 0
        results.append(
            {
                "key": spec["key"],
                "title": spec["title"],
                "desc": spec["desc"],
                "color": spec["color"],
                "unlocked": unlocked,
                "progress_pct": max(0, min(100, pct)),
            }
        )
    return results


def render_wrapped_card_png(
    db: GameDatabase, output_path: Path, friends_count: int = 0
) -> Path:
    """Render a sleek 900x520 PNG Nexus Gamer Card (Wrapped poster) via QPainter."""
    from PyQt5.QtCore import QRectF, Qt
    from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

    from .supabase_sync import compute_gamer_level, load_profile_from_db
    from .ui.avatar_utils import render_avatar_pixmap

    games = db.list_games(include_hidden=False)
    sessions = db.list_all_play_sessions(limit=500)
    achievements = evaluate_achievements(games, sessions, friends_count=friends_count)
    unlocked = [a for a in achievements if a["unlocked"]]
    total_sec = sum(max(0, int(g.total_playtime_seconds or 0)) for g in games)
    lv, lv_pct = compute_gamer_level(total_sec)
    prof = load_profile_from_db(db)
    name = prof.display_name or "Game thủ Nexus"
    fcode = prof.friend_code or ""
    local_av = str(db.get_setting("account_avatar_local", "") or "")

    w, h = 900, 520
    pm = QPixmap(w, h)
    pm.fill(QColor("#0B0F17"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    bg = QLinearGradient(0, 0, w, h)
    bg.setColorAt(0.0, QColor("#0F172A"))
    bg.setColorAt(0.55, QColor("#0B1120"))
    bg.setColorAt(1.0, QColor("#1E1B4B"))
    p.fillRect(0, 0, w, h, bg)

    # Outer frame border
    p.setPen(QPen(QColor("#38BDF8"), 2.0))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(16, 16, w - 32, h - 32), 20, 20)

    # Brand mark
    p.setPen(QColor("#38BDF8"))
    p.setFont(QFont("Segoe UI", 12, QFont.Bold))
    p.drawText(QRectF(42, 34, 420, 24), Qt.AlignLeft | Qt.AlignVCenter, "NEXUS GAME LAUNCHER  •  GAMER CARD")
    p.setPen(QColor("#64748B"))
    p.setFont(QFont("Segoe UI", 10))
    p.drawText(QRectF(w - 260, 34, 218, 24), Qt.AlignRight | Qt.AlignVCenter, datetime.now().strftime("%d/%m/%Y"))

    # Avatar + Name + Level
    av_pm = render_avatar_pixmap(
        86,
        display_name=name,
        avatar_color=prof.avatar_color,
        photo_path=local_av if not prof.avatar_preset else "",
        avatar_frame=prof.avatar_frame,
        avatar_preset=prof.avatar_preset,
    )
    p.drawPixmap(42, 78, av_pm)
    p.setPen(QColor("#F8FAFC"))
    p.setFont(QFont("Segoe UI", 26, QFont.Bold))
    p.drawText(QRectF(146, 80, 500, 40), Qt.AlignLeft | Qt.AlignVCenter, name)

    sub_line = f"Lv.{lv} ({lv_pct}%)" + (f"   •   {fcode}" if fcode else "")
    p.setPen(QColor("#38BDF8"))
    p.setFont(QFont("Segoe UI", 13, QFont.Bold))
    p.drawText(QRectF(146, 122, 500, 28), Qt.AlignLeft | Qt.AlignVCenter, sub_line)

    # 3 KPI stat boxes
    stats = [
        ("TỔNG GIỜ CHƠI", format_playtime(total_sec), "#34D399"),
        ("SỐ GAME", str(len(games)), "#38BDF8"),
        ("HUY HIỆU", f"{len(unlocked)}/{len(achievements)}", "#F59E0B"),
    ]
    for i, (lbl, val, col) in enumerate(stats):
        bx = 42 + i * 278
        rect = QRectF(bx, 186, 260, 82)
        p.setPen(QPen(QColor("#243047"), 1.2))
        p.setBrush(QColor("#111827"))
        p.drawRoundedRect(rect, 12, 12)
        p.setPen(QColor("#94A3B8"))
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.drawText(QRectF(bx + 16, 198, 228, 20), Qt.AlignLeft, lbl)
        p.setPen(QColor(col))
        p.setFont(QFont("Segoe UI", 22, QFont.Bold))
        p.drawText(QRectF(bx + 16, 220, 228, 38), Qt.AlignLeft | Qt.AlignVCenter, val)

    # Top 4 games horizontal bars
    p.setPen(QColor("#94A3B8"))
    p.setFont(QFont("Segoe UI", 10, QFont.Bold))
    p.drawText(QRectF(42, 290, 420, 20), Qt.AlignLeft, "TOP GAME CHƠI NHIỀU NHẤT")
    top_games = sorted(games, key=lambda g: g.total_playtime_seconds, reverse=True)[:4]
    max_sec = max((g.total_playtime_seconds for g in top_games), default=1) or 1
    for i, g in enumerate(top_games):
        y = 318 + i * 32
        p.setPen(QColor("#E2E8F0"))
        p.setFont(QFont("Segoe UI", 11, QFont.Bold))
        p.drawText(QRectF(42, y, 220, 24), Qt.AlignLeft | Qt.AlignVCenter, g.title[:28])
        bar_bg = QRectF(272, y + 6, 470, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1E293B"))
        p.drawRoundedRect(bar_bg, 6, 6)
        fill_w = max(14.0, 470.0 * (g.total_playtime_seconds / max_sec))
        bar_fg = QLinearGradient(272, y, 272 + fill_w, y)
        bar_fg.setColorAt(0.0, QColor("#38BDF8"))
        bar_fg.setColorAt(1.0, QColor("#818CF8"))
        p.setBrush(bar_fg)
        path = QPainterPath()
        path.addRoundedRect(QRectF(272, y + 6, fill_w, 12), 6, 6)
        p.fillPath(path, bar_fg)
        p.setPen(QColor("#94A3B8"))
        p.setFont(QFont("Segoe UI", 10))
        p.drawText(QRectF(752, y, 106, 24), Qt.AlignRight | Qt.AlignVCenter, format_playtime(g.total_playtime_seconds))

    # Unlocked badge pills strip
    if unlocked:
        bx = 42.0
        by = 456.0
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        fm = p.fontMetrics()
        for a in unlocked[:5]:
            txt = a["title"]
            tw = fm.horizontalAdvance(txt) + 22
            if bx + tw > w - 42:
                break
            c = QColor(a["color"])
            p.setPen(QPen(c, 1.0))
            p.setBrush(QColor(c.red(), c.green(), c.blue(), 40))
            p.drawRoundedRect(QRectF(bx, by, tw, 26), 13, 13)
            p.setPen(c)
            p.drawText(QRectF(bx, by, tw, 26), Qt.AlignCenter, txt)
            bx += tw + 8

    p.end()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pm.save(str(out), "PNG")
    return out
