"""Fullscreen HiDPI-aware screen snipper overlay for MOSS."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class ScreenSnipper(QWidget):
    """Frameless fullscreen region capture overlay."""

    captured = Signal(Path)
    cancelled = Signal()

    def __init__(self, save_dir: Path, parent: QWidget | None = None):
        super().__init__(parent)
        self.save_dir = Path(save_dir)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self._full_pixmap: QPixmap | None = None
        self._origin: QPoint | None = None
        self._current: QPoint | None = None

    def start(self) -> None:
        """Capture current screen and display interactive crop overlay."""
        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos) or QGuiApplication.primaryScreen()
        if screen is None:
            self.cancelled.emit()
            return
        self._full_pixmap = screen.grabWindow(0)
        self._origin = None
        self._current = None
        self.setGeometry(screen.geometry())
        self.show()
        self.raise_()
        self.activateWindow()

    def _selection_rect(self) -> QRect | None:
        if self._origin is None or self._current is None:
            return None
        return QRect(self._origin, self._current).normalized()

    def _cancel(self) -> None:
        self._origin = None
        self._current = None
        self.hide()
        self.cancelled.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._full_pixmap is None:
            return
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._full_pixmap)

        sel = self._selection_rect()
        overlay = QColor(0, 0, 0, 115)
        if sel and sel.width() > 2 and sel.height() > 2:
            outer = QPainterPath()
            outer.addRect(self.rect())
            inner = QPainterPath()
            inner.addRect(sel)
            p.fillPath(outer.subtracted(inner), overlay)

            p.setPen(QPen(QColor("#2563EB"), 2))
            p.drawRect(sel)

            dpr = self._full_pixmap.devicePixelRatio() or 1.0
            label = f"{int(round(sel.width() * dpr))} × {int(round(sel.height() * dpr))}"
            badge_y = max(24, sel.top() - 24)
            badge_rect = QRect(sel.left(), badge_y, max(88, len(label) * 9 + 16), 22)
            p.fillRect(badge_rect, QColor(15, 23, 42, 210))
            p.setPen(QColor("#FFFFFF"))
            p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, label)
        else:
            p.fillRect(self.rect(), overlay)
            hint_rect = QRect(self.width() // 2 - 160, 28, 320, 32)
            p.fillRect(hint_rect, QColor(15, 23, 42, 200))
            p.setPen(QColor("#F8FAFC"))
            p.drawText(hint_rect, Qt.AlignmentFlag.AlignCenter, "拖拽框选截图区域 · 右键或 Esc 取消")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.position().toPoint()
            self._origin = pt
            self._current = pt
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._origin is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._origin is None:
            return
        self._current = event.position().toPoint()
        sel = self._selection_rect()
        self._origin = None
        self._current = None
        self.hide()

        if sel is None or sel.width() < 8 or sel.height() < 8 or self._full_pixmap is None:
            self.cancelled.emit()
            return

        dpr = self._full_pixmap.devicePixelRatio() or 1.0
        phys = QRect(
            int(round(sel.x() * dpr)),
            int(round(sel.y() * dpr)),
            int(round(sel.width() * dpr)),
            int(round(sel.height() * dpr)),
        ).intersected(QRect(0, 0, self._full_pixmap.width(), self._full_pixmap.height()))
        if phys.width() < 4 or phys.height() < 4:
            self.cancelled.emit()
            return

        cropped = self._full_pixmap.copy(phys)
        self.save_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        out_path = self.save_dir / f"snip_{ts}.png"
        cropped.save(str(out_path), "PNG")
        self.captured.emit(out_path)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        else:
            super().keyPressEvent(event)
