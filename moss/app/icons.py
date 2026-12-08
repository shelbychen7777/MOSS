"""Minimalist geometric vector line icons rendered via QPainter (2x HiDPI)."""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QTabWidget, QWidget

_ICON_ROLE_COLORS: dict[str, dict[str, str]] = {
    "cosmos": {
        "default": "#EFE6FA",
        "muted": "#C9ABD9",
        "accent": "#38BDF8",
        "primary": "#FFFFFF",
        "gold": "#FBBF24",
    },
    "light": {
        "default": "#334155",
        "muted": "#64748B",
        "accent": "#2563EB",
        "primary": "#FFFFFF",
        "gold": "#D97706",
    },
}


def _draw_icon(name: str, p: QPainter, color: QColor) -> None:
    pen = QPen(color, 1.85, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "planet":
        p.drawEllipse(QPointF(12, 12), 5.6, 5.6)
        p.save()
        p.translate(12, 12)
        p.rotate(-24)
        p.drawArc(QRectF(-10.5, -3.4, 21.0, 6.8), -32 * 16, 244 * 16)
        p.restore()
    elif name == "digest":
        p.drawRoundedRect(QRectF(4, 3.5, 16, 17), 2.5, 2.5)
        p.drawLine(QPointF(7.5, 8.5), QPointF(16.5, 8.5))
        p.drawLine(QPointF(7.5, 12.5), QPointF(16.5, 12.5))
        p.drawLine(QPointF(7.5, 16.5), QPointF(12.5, 16.5))
    elif name == "chat":
        path = QPainterPath()
        path.moveTo(5.5, 17.5)
        path.lineTo(4.0, 20.5)
        path.lineTo(8.5, 18.5)
        path.lineTo(18.0, 18.5)
        path.quadTo(20.5, 18.5, 20.5, 16.0)
        path.lineTo(20.5, 7.0)
        path.quadTo(20.5, 4.5, 18.0, 4.5)
        path.lineTo(6.0, 4.5)
        path.quadTo(3.5, 4.5, 3.5, 7.0)
        path.lineTo(3.5, 15.8)
        path.quadTo(3.5, 17.3, 5.5, 17.5)
        p.drawPath(path)
        p.drawLine(QPointF(8.5, 10.0), QPointF(15.5, 10.0))
        p.drawLine(QPointF(8.5, 13.5), QPointF(13.0, 13.5))
    elif name == "knowledge":
        p.drawEllipse(QRectF(5, 4, 14, 5))
        p.drawArc(QRectF(5, 9.5, 14, 5), 180 * 16, 180 * 16)
        p.drawArc(QRectF(5, 15, 14, 5), 180 * 16, 180 * 16)
        p.drawLine(QPointF(5, 6.5), QPointF(5, 17.5))
        p.drawLine(QPointF(19, 6.5), QPointF(19, 17.5))
    elif name == "memory":
        p.drawRoundedRect(QRectF(5.5, 3.5, 13, 17), 3, 3)
        p.drawEllipse(QPointF(12, 9.5), 2.5, 2.5)
        p.drawArc(QRectF(8.2, 13.5, 7.6, 5.5), 0, 180 * 16)
    elif name == "timer":
        p.drawLine(QPointF(9.5, 3.5), QPointF(14.5, 3.5))
        p.drawLine(QPointF(12, 3.5), QPointF(12, 6.0))
        p.drawEllipse(QPointF(12, 13.5), 7.2, 7.2)
        p.drawLine(QPointF(12, 13.5), QPointF(12, 9.5))
        p.drawLine(QPointF(12, 13.5), QPointF(15.2, 15.2))
    elif name == "palette":
        p.drawEllipse(QPointF(12, 12), 8.2, 8.2)
        for pt in ((9.2, 9.2), (14.5, 8.8), (15.5, 13.2), (9.5, 14.5)):
            p.setBrush(color)
            p.drawEllipse(QPointF(*pt), 1.0, 1.0)
        p.setBrush(Qt.NoBrush)
    elif name == "settings":
        p.drawEllipse(QPointF(12, 12), 3.2, 3.2)
        p.drawEllipse(QPointF(12, 12), 6.8, 6.8)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            p.drawLine(
                QPointF(12 + math.cos(rad) * 6.8, 12 + math.sin(rad) * 6.8),
                QPointF(12 + math.cos(rad) * 9.5, 12 + math.sin(rad) * 9.5),
            )
    elif name == "refresh":
        p.drawArc(QRectF(4.5, 4.5, 15, 15), 35 * 16, 285 * 16)
        p.drawLine(QPointF(18.5, 5.2), QPointF(19.2, 9.2))
        p.drawLine(QPointF(19.2, 9.2), QPointF(15.3, 8.5))
    elif name == "chart":
        p.drawLine(QPointF(4, 19.5), QPointF(20, 19.5))
        p.drawRoundedRect(QRectF(5.8, 12.5, 3, 7), 0.8, 0.8)
        p.drawRoundedRect(QRectF(10.5, 8.0, 3, 11.5), 0.8, 0.8)
        p.drawRoundedRect(QRectF(15.2, 5.0, 3, 14.5), 0.8, 0.8)
    elif name == "volume":
        poly = QPainterPath()
        poly.moveTo(4.5, 9.5)
        poly.lineTo(8.2, 9.5)
        poly.lineTo(12.8, 5.5)
        poly.lineTo(12.8, 18.5)
        poly.lineTo(8.2, 14.5)
        poly.lineTo(4.5, 14.5)
        poly.closeSubpath()
        p.drawPath(poly)
        p.drawArc(QRectF(13.5, 8.8, 4.2, 6.4), -55 * 16, 110 * 16)
        p.drawArc(QRectF(14.5, 6.2, 6.2, 11.6), -55 * 16, 110 * 16)
    elif name == "stop":
        p.drawRoundedRect(QRectF(6.5, 6.5, 11, 11), 2, 2)
    elif name == "globe":
        p.drawEllipse(QPointF(12, 12), 8.2, 8.2)
        p.drawEllipse(QPointF(12, 12), 3.8, 8.2)
        p.drawLine(QPointF(4.2, 12), QPointF(19.8, 12))
    elif name == "file_text":
        path = QPainterPath()
        path.moveTo(6, 3.8)
        path.lineTo(14.5, 3.8)
        path.lineTo(18.5, 7.8)
        path.lineTo(18.5, 20.2)
        path.lineTo(6, 20.2)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(14.5, 3.8), QPointF(14.5, 7.8))
        p.drawLine(QPointF(14.5, 7.8), QPointF(18.5, 7.8))
        p.drawLine(QPointF(8.8, 12.2), QPointF(15.5, 12.2))
        p.drawLine(QPointF(8.8, 16.0), QPointF(15.5, 16.0))
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3.8, 7.2)
        path.lineTo(9.2, 7.2)
        path.lineTo(11.0, 9.2)
        path.lineTo(20.2, 9.2)
        path.lineTo(20.2, 18.8)
        path.lineTo(3.8, 18.8)
        path.closeSubpath()
        p.drawPath(path)
    elif name in ("star", "star_filled"):
        pts: list[QPointF] = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = 8.4 if i % 2 == 0 else 3.7
            pts.append(QPointF(12 + r * math.cos(ang), 12.3 + r * math.sin(ang)))
        star = QPainterPath()
        star.moveTo(pts[0])
        for pt in pts[1:]:
            star.lineTo(pt)
        star.closeSubpath()
        if name == "star_filled":
            p.setBrush(color)
        p.drawPath(star)
    elif name == "plus":
        p.drawLine(QPointF(12, 5.5), QPointF(12, 18.5))
        p.drawLine(QPointF(5.5, 12), QPointF(18.5, 12))
    elif name == "edit":
        p.drawLine(QPointF(4.5, 19.5), QPointF(9.0, 18.4))
        p.drawLine(QPointF(4.5, 19.5), QPointF(5.6, 15.0))
        p.drawLine(QPointF(5.6, 15.0), QPointF(15.8, 4.8))
        p.drawLine(QPointF(9.0, 18.4), QPointF(19.2, 8.2))
        p.drawLine(QPointF(15.8, 4.8), QPointF(19.2, 8.2))
    elif name == "trash":
        p.drawLine(QPointF(4.8, 7.2), QPointF(19.2, 7.2))
        p.drawLine(QPointF(9.2, 7.2), QPointF(9.8, 4.5))
        p.drawLine(QPointF(9.8, 4.5), QPointF(14.2, 4.5))
        p.drawLine(QPointF(14.2, 4.5), QPointF(14.8, 7.2))
        p.drawRoundedRect(QRectF(6.8, 7.2, 10.4, 12.5), 1.8, 1.8)
        p.drawLine(QPointF(10.0, 10.5), QPointF(10.0, 16.5))
        p.drawLine(QPointF(14.0, 10.5), QPointF(14.0, 16.5))
    elif name == "save":
        p.drawRoundedRect(QRectF(4.2, 4.2, 15.6, 15.6), 2.2, 2.2)
        p.drawRect(QRectF(7.8, 4.2, 7.6, 5.2))
        p.drawRect(QRectF(7.5, 13.0, 9.0, 6.8))
    elif name == "reset":
        p.drawArc(QRectF(5.0, 5.0, 14.0, 14.0), 145 * 16, -290 * 16)
        p.drawLine(QPointF(5.2, 5.2), QPointF(5.0, 9.4))
        p.drawLine(QPointF(5.0, 9.4), QPointF(9.0, 8.6))
    elif name == "back":
        p.drawLine(QPointF(18.5, 12), QPointF(5.5, 12))
        p.drawLine(QPointF(10.8, 6.8), QPointF(5.5, 12))
        p.drawLine(QPointF(10.8, 17.2), QPointF(5.5, 12))
    elif name == "chevron_left":
        p.drawLine(QPointF(14.8, 6.2), QPointF(8.8, 12))
        p.drawLine(QPointF(8.8, 12), QPointF(14.8, 17.8))
    elif name == "chevron_right":
        p.drawLine(QPointF(9.2, 6.2), QPointF(15.2, 12))
        p.drawLine(QPointF(15.2, 12), QPointF(9.2, 17.8))
    elif name == "external":
        p.drawLine(QPointF(14.0, 5.0), QPointF(19.0, 5.0))
        p.drawLine(QPointF(19.0, 5.0), QPointF(19.0, 10.0))
        p.drawLine(QPointF(11.5, 12.5), QPointF(19.0, 5.0))
        path = QPainterPath()
        path.moveTo(11.0, 6.5)
        path.lineTo(5.5, 6.5)
        path.lineTo(5.5, 18.5)
        path.lineTo(17.5, 18.5)
        path.lineTo(17.5, 13.0)
        p.drawPath(path)
    elif name == "paperclip":
        path = QPainterPath()
        path.moveTo(15.8, 8.2)
        path.lineTo(9.4, 14.6)
        path.arcTo(QRectF(7.6, 13.2, 4.2, 4.2), 135 * 16, 180 * 16)
        path.lineTo(17.6, 10.2)
        path.arcTo(QRectF(12.2, 4.4, 6.4, 6.4), -45 * 16, 180 * 16)
        path.lineTo(7.4, 13.4)
        p.drawPath(path)
    elif name == "scissors":
        p.drawEllipse(QPointF(7.2, 16.8), 2.5, 2.5)
        p.drawEllipse(QPointF(7.2, 7.2), 2.5, 2.5)
        p.drawLine(QPointF(9.2, 8.6), QPointF(19.0, 17.0))
        p.drawLine(QPointF(9.2, 15.4), QPointF(19.0, 7.0))
    elif name == "search":
        p.drawEllipse(QPointF(10.6, 10.6), 6.0, 6.0)
        p.drawLine(QPointF(15.0, 15.0), QPointF(19.5, 19.5))
    elif name == "eye":
        path = QPainterPath()
        path.moveTo(3.5, 12)
        path.quadTo(12, 5.2, 20.5, 12)
        path.quadTo(12, 18.8, 3.5, 12)
        p.drawPath(path)
        p.drawEllipse(QPointF(12, 12), 2.6, 2.6)
    elif name == "eye_off":
        path = QPainterPath()
        path.moveTo(3.5, 12)
        path.quadTo(12, 5.8, 20.5, 12)
        path.quadTo(12, 18.2, 3.5, 12)
        p.drawPath(path)
        p.drawLine(QPointF(4.8, 19.2), QPointF(19.2, 4.8))
    elif name == "moon":
        path = QPainterPath()
        path.moveTo(15.2, 4.8)
        path.arcTo(QRectF(4.5, 4.2, 15.0, 15.6), 75 * 16, 220 * 16)
        path.quadTo(11.5, 13.0, 15.2, 4.8)
        p.drawPath(path)
    elif name == "sun":
        p.drawEllipse(QPointF(12, 12), 4.0, 4.0)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            p.drawLine(
                QPointF(12 + math.cos(rad) * 6.5, 12 + math.sin(rad) * 6.5),
                QPointF(12 + math.cos(rad) * 9.0, 12 + math.sin(rad) * 9.0),
            )
    elif name == "play":
        tri = QPainterPath()
        tri.moveTo(7.5, 5.8)
        tri.lineTo(18.5, 12.0)
        tri.lineTo(7.5, 18.2)
        tri.closeSubpath()
        p.drawPath(tri)
    elif name == "pause":
        p.drawRoundedRect(QRectF(6.5, 5.5, 3.5, 13.0), 1.0, 1.0)
        p.drawRoundedRect(QRectF(14.0, 5.5, 3.5, 13.0), 1.0, 1.0)
    elif name == "send":
        path = QPainterPath()
        path.moveTo(20.0, 4.5)
        path.lineTo(4.0, 11.0)
        path.lineTo(10.5, 13.5)
        path.lineTo(13.0, 20.0)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(10.5, 13.5), QPointF(20.0, 4.5))
    elif name == "pin":
        p.drawLine(QPointF(8.5, 5.0), QPointF(15.5, 5.0))
        p.drawLine(QPointF(9.5, 5.0), QPointF(8.2, 13.0))
        p.drawLine(QPointF(14.5, 5.0), QPointF(15.8, 13.0))
        p.drawLine(QPointF(6.5, 13.0), QPointF(17.5, 13.0))
        p.drawLine(QPointF(12.0, 13.0), QPointF(12.0, 19.8))
    elif name == "walk":
        p.drawEllipse(QPointF(13.0, 5.5), 1.9, 1.9)
        p.drawLine(QPointF(12.5, 8.2), QPointF(10.8, 14.0))
        p.drawLine(QPointF(10.8, 14.0), QPointF(8.0, 19.5))
        p.drawLine(QPointF(11.4, 14.2), QPointF(15.5, 19.5))
        p.drawLine(QPointF(12.0, 10.0), QPointF(8.0, 12.8))
        p.drawLine(QPointF(12.2, 10.0), QPointF(16.0, 12.2))
    elif name == "bell_off":
        path = QPainterPath()
        path.moveTo(6.5, 15.8)
        path.lineTo(6.5, 11.2)
        path.arcTo(QRectF(6.5, 5.2, 11.0, 11.0), 180 * 16, -180 * 16)
        path.lineTo(17.5, 15.8)
        path.lineTo(19.0, 17.2)
        path.lineTo(5.0, 17.2)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(10.5, 19.5), QPointF(13.5, 19.5))
        p.drawLine(QPointF(4.8, 4.8), QPointF(19.2, 19.2))
    elif name == "power":
        p.drawLine(QPointF(12.0, 4.2), QPointF(12.0, 11.5))
        p.drawArc(QRectF(5.5, 6.2, 13.0, 13.0), 132 * 16, 276 * 16)
    elif name == "sliders":
        for y, x in ((7.0, 9.0), (12.0, 15.0), (17.0, 10.5)):
            p.drawLine(QPointF(4.5, y), QPointF(x - 2.0, y))
            p.drawLine(QPointF(x + 2.0, y), QPointF(19.5, y))
            p.drawEllipse(QPointF(x, y), 2.0, 2.0)
    elif name == "cpu":
        p.drawRoundedRect(QRectF(6.8, 6.8, 10.4, 10.4), 1.8, 1.8)
        p.drawRect(QRectF(10.0, 10.0, 4.0, 4.0))
        for k in (9.5, 14.5):
            p.drawLine(QPointF(k, 4.0), QPointF(k, 6.8))
            p.drawLine(QPointF(k, 17.2), QPointF(k, 20.0))
            p.drawLine(QPointF(4.0, k), QPointF(6.8, k))
            p.drawLine(QPointF(17.2, k), QPointF(20.0, k))
    elif name == "rss":
        p.setBrush(color)
        p.drawEllipse(QPointF(6.5, 17.5), 1.4, 1.4)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(-1.5, 10.5, 16.0, 16.0), 0, 90 * 16)
        p.drawArc(QRectF(-6.0, 6.0, 25.0, 25.0), 0, 90 * 16)
    elif name == "upload":
        p.drawLine(QPointF(12.0, 15.5), QPointF(12.0, 5.2))
        p.drawLine(QPointF(8.0, 9.2), QPointF(12.0, 5.2))
        p.drawLine(QPointF(16.0, 9.2), QPointF(12.0, 5.2))
        p.drawLine(QPointF(5.5, 18.8), QPointF(18.5, 18.8))
    elif name == "download":
        p.drawLine(QPointF(12.0, 4.8), QPointF(12.0, 15.2))
        p.drawLine(QPointF(8.0, 11.2), QPointF(12.0, 15.2))
        p.drawLine(QPointF(16.0, 11.2), QPointF(12.0, 15.2))
        p.drawLine(QPointF(5.5, 18.8), QPointF(18.5, 18.8))
    elif name == "sparkle":
        star = QPainterPath()
        star.moveTo(12, 4.2)
        star.quadTo(12.5, 11.5, 19.8, 12.0)
        star.quadTo(12.5, 12.5, 12.0, 19.8)
        star.quadTo(11.5, 12.5, 4.2, 12.0)
        star.quadTo(11.5, 11.5, 12.0, 4.2)
        p.drawPath(star)
    else:
        p.drawEllipse(QPointF(12, 12), 6.5, 6.5)


@lru_cache(maxsize=512)
def get_icon(name: str, color: str = "#EFE6FA", size: int = 16) -> QIcon:
    """Render a crisp 2x vector line icon as a QIcon."""
    px = max(12, int(size))
    pm = QPixmap(px * 2, px * 2)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(2.0)

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(px / 24.0, px / 24.0)
    _draw_icon(name, p, QColor(color))
    p.end()

    icon = QIcon(pm)
    return icon


def _resolve_color(theme_id: str, role: str, target: Any = None) -> str:
    from .theme import get_theme_base

    base = get_theme_base(theme_id)
    pal = _ICON_ROLE_COLORS.get(base, _ICON_ROLE_COLORS["cosmos"])
    if role == "default" and isinstance(target, QWidget) and target.objectName() == "PrimaryBtn":
        return pal["primary"]
    return pal.get(role, pal["default"])


def bind_icon(
    target: QAbstractButton | QAction,
    name: str,
    size: int = 16,
    *,
    color_role: str = "default",
    theme_id: str = "cosmos",
) -> None:
    """Attach an icon specification to a button or action and render it immediately."""
    setattr(target, "_moss_icon_spec", (name, size, color_role))
    icon = get_icon(name, _resolve_color(theme_id, color_role, target), size)
    target.setIcon(icon)
    if isinstance(target, QAbstractButton):
        target.setIconSize(QSize(size, size))


def bind_tab_icon(
    tab_widget: QTabWidget,
    index: int,
    name: str,
    size: int = 15,
    *,
    color_role: str = "muted",
    theme_id: str = "cosmos",
) -> None:
    """Attach an icon specification to a QTabWidget tab and render it immediately."""
    mapping: dict[int, tuple[str, int, str]] = getattr(tab_widget, "_moss_tab_icons", {})
    mapping[index] = (name, size, color_role)
    setattr(tab_widget, "_moss_tab_icons", mapping)
    tab_widget.setIconSize(QSize(size, size))
    tab_widget.setTabIcon(index, get_icon(name, _resolve_color(theme_id, color_role, tab_widget), size))


def refresh_icons(root: QObject, theme_id: str) -> None:
    """Re-tint every icon bound via bind_icon/bind_tab_icon under root."""
    objects: list[QObject] = [root]
    objects.extend(root.findChildren(QObject))
    for obj in objects:
        spec = getattr(obj, "_moss_icon_spec", None)
        if spec is not None and isinstance(obj, (QAbstractButton, QAction)):
            name, size, role = spec
            obj.setIcon(get_icon(name, _resolve_color(theme_id, role, obj), size))
        tab_icons = getattr(obj, "_moss_tab_icons", None)
        if tab_icons and isinstance(obj, QTabWidget):
            for idx, (name, size, role) in tab_icons.items():
                if 0 <= idx < obj.count():
                    obj.setTabIcon(idx, get_icon(name, _resolve_color(theme_id, role, obj), size))
