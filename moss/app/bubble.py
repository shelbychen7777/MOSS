"""不抢焦点的气泡通知窗口，可点击回调（例如直接打开今日日报）。"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from .theme import DEFAULT_THEME, get_theme_tokens, is_dark_theme, normalize_theme


class SpeechBubble(QWidget):
    _TAIL = 10
    _PAD = 6

    def __init__(self, parent: QWidget | None = None, *, theme_id: str = DEFAULT_THEME):
        super().__init__(
            parent,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        self._theme_id = normalize_theme(theme_id)
        self._on_click: Callable[[], None] | None = None
        self._anchor_rect = QRect()
        self._tail_on_top = False
        self._tail_x_offset = 0

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12 + self._PAD, 12, 12 + self._TAIL)
        outer.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self._text = QLabel()
        self._text.setWordWrap(True)
        self._text.setMaximumWidth(240)
        top_row.addWidget(self._text, 1)

        self._close_btn = QToolButton()
        self._close_btn.setText("×")
        self._close_btn.setCursor(Qt.PointingHandCursor)
        self._close_btn.setFixedSize(18, 18)
        self._close_btn.clicked.connect(self.hide)
        top_row.addWidget(self._close_btn, 0, Qt.AlignTop)
        outer.addLayout(top_row)

        self._hint = QLabel()
        self._hint.hide()
        outer.addWidget(self._hint)
        self._outer = outer
        self.set_theme(self._theme_id)

    def set_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        t = get_theme_tokens(self._theme_id)
        self._text.setStyleSheet(
            f"background: transparent; color: {t['bubble_text']}; "
            "font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px;"
        )
        self._close_btn.setStyleSheet(
            f"QToolButton {{ border: none; background: transparent; color: {t['bubble_close']}; font-size: 14px; font-weight: bold; }}"
            f"QToolButton:hover {{ color: {t['bubble_close_hover']}; }}"
        )
        self._hint.setStyleSheet(
            f"background: transparent; color: {t['bubble_hint']}; "
            "font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 12px; font-weight: 600;"
        )
        self.update()

    def show_message(
        self,
        text: str,
        *,
        anchor_rect: QRect,
        duration_ms: int = 6000,
        on_click: Callable[[], None] | None = None,
        hint: str = "",
    ) -> None:
        self._on_click = on_click
        self._text.setText(text)
        if hint:
            self._hint.setText(hint)
            self._hint.show()
        else:
            self._hint.hide()
        self.setCursor(QCursor(Qt.PointingHandCursor) if on_click else QCursor(Qt.ArrowCursor))

        self.adjustSize()
        self.reposition(anchor_rect)
        self.show()

        self._hide_timer.stop()
        if duration_ms > 0:
            self._hide_timer.start(duration_ms)

    def reposition(self, anchor_rect: QRect) -> None:
        self._anchor_rect = QRect(anchor_rect)
        if not anchor_rect.isValid():
            return
        screen = QGuiApplication.screenAt(anchor_rect.center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)

        w, h = self.width(), self.height()
        ideal_x = anchor_rect.center().x() - w // 2
        x = max(avail.left() + 8, min(avail.right() - w - 8, ideal_x))

        above_y = anchor_rect.top() - h + 4
        if above_y >= avail.top() + 8:
            y = above_y
            self._tail_on_top = False
            self._outer.setContentsMargins(14, 12 + self._PAD, 12, 12 + self._TAIL)
        else:
            y = min(avail.bottom() - h - 8, anchor_rect.bottom() - 4)
            self._tail_on_top = True
            self._outer.setContentsMargins(14, 12 + self._TAIL, 12, 12 + self._PAD)

        self._tail_x_offset = max(22, min(w - 22, anchor_rect.center().x() - x))
        self.move(x, y)
        self.update()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton and self._on_click is not None:
            cb = self._on_click
            self.hide()
            cb()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        top = float(self._TAIL if self._tail_on_top else self._PAD)
        bot = float(h - (self._PAD if self._tail_on_top else self._TAIL))
        rect_h = max(20.0, bot - top)
        tx = float(self._tail_x_offset)

        path = QPainterPath()
        path.addRoundedRect(2.0, top, w - 4.0, rect_h, 12.0, 12.0)

        tri = QPainterPath()
        if self._tail_on_top:
            tri.moveTo(tx - 8, top + 1)
            tri.lineTo(tx, top - self._TAIL + 2)
            tri.lineTo(tx + 8, top + 1)
        else:
            tri.moveTo(tx - 8, bot - 1)
            tri.lineTo(tx, bot + self._TAIL - 2)
            tri.lineTo(tx + 8, bot - 1)
        tri.closeSubpath()
        combined = path.united(tri)

        t = get_theme_tokens(self._theme_id)
        # 轻微投影
        p.save()
        p.translate(0, 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(8, 3, 24, 95) if is_dark_theme(self._theme_id) else QColor(15, 23, 42, 28))
        p.drawPath(combined)
        p.restore()

        p.setPen(QPen(QColor(t["bubble_border"]), 1.5))
        p.setBrush(
            QColor(
                int(t["bubble_bg_r"]),
                int(t["bubble_bg_g"]),
                int(t["bubble_bg_b"]),
                int(t["bubble_bg_a"]),
            )
        )
        p.drawPath(combined)
        p.end()
