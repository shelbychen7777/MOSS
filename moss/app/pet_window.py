"""无边框透明置顶的桌宠窗口。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

from ..agent.reader import is_supported_attachment
from .skin import ActionClip, Skin


class PetWindow(QWidget):
    clicked = Signal()
    double_clicked = Signal()
    context_menu_requested = Signal(QPoint)
    position_changed = Signal(QRect)
    drag_started = Signal()
    drag_ended = Signal(QPoint)
    files_dropped = Signal(list)

    def __init__(self, skin: Skin, *, always_on_top: bool = True, parent: QWidget | None = None):
        flags = Qt.FramelessWindowHint | Qt.Tool
        if always_on_top:
            flags |= Qt.WindowStaysOnTopHint
        super().__init__(parent, flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAcceptDrops(True)

        self._skin = skin
        self._clip: ActionClip = skin.get_action("idle")
        self._facing_left = False
        self._frame_idx = 0
        self._always_on_top = always_on_top

        self._press_global: QPoint | None = None
        self._win_start: QPoint | None = None
        self._dragging = False

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._next_frame)

        self.resize(*skin.size)
        self._apply_clip()

    def set_skin(self, skin: Skin) -> None:
        cur_action = self._clip.name
        self._skin = skin
        self.resize(*skin.size)
        self.set_action(cur_action, self._facing_left)
        self.position_changed.emit(self.frameGeometry())

    def set_action(self, action: str, facing_left: bool = False) -> None:
        clip = self._skin.get_action(action)
        action_changed = clip.name != self._clip.name
        self._clip = clip
        self._facing_left = facing_left
        if action_changed:
            self._frame_idx = 0
        self._apply_clip()
        self.update()

    def _apply_clip(self) -> None:
        interval = max(40, int(round(1000 / max(1, self._clip.fps))))
        self._anim_timer.start(interval)

    def _next_frame(self) -> None:
        frames = self._clip.frames_left if self._facing_left else self._clip.frames
        if not frames:
            return
        if self._frame_idx + 1 < len(frames):
            self._frame_idx += 1
        elif self._clip.loop:
            self._frame_idx = 0
        self.update()

    def set_always_on_top(self, enabled: bool) -> None:
        if self._always_on_top == enabled:
            return
        self._always_on_top = enabled
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, enabled)
        if was_visible:
            self.show()

    def _clamp_to_screens(self, target: QPoint) -> QPoint:
        screens = QGuiApplication.screens()
        if not screens:
            return target
        cx = target.x() + self.width() // 2
        cy = target.y() + self.height() // 2
        screen = QGuiApplication.screenAt(QPoint(cx, cy)) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        x = max(avail.left(), min(avail.right() - self.width(), target.x()))
        y = max(avail.top(), min(avail.bottom() - self.height(), target.y()))
        return QPoint(x, y)

    def move_clamped(self, x: int, y: int) -> None:
        pt = self._clamp_to_screens(QPoint(x, y))
        self.move(pt)
        self.position_changed.emit(self.frameGeometry())

    def paintEvent(self, event) -> None:  # type: ignore[override]
        frames = self._clip.frames_left if self._facing_left else self._clip.frames
        if not frames:
            return
        pm = frames[self._frame_idx % len(frames)]
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        logical_w = pm.width() / pm.devicePixelRatio()
        logical_h = pm.height() / pm.devicePixelRatio()
        x = int((self.width() - logical_w) / 2)
        y = int((self.height() - logical_h) / 2)
        p.drawPixmap(x, y, pm)
        p.end()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._win_start = self.pos()
            self._dragging = False
            event.accept()
        elif event.button() == Qt.RightButton:
            self.context_menu_requested.emit(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if not (event.buttons() & Qt.LeftButton) or self._press_global is None or self._win_start is None:
            return
        cur = event.globalPosition().toPoint()
        delta = cur - self._press_global
        if not self._dragging and delta.manhattanLength() > 5:
            self._dragging = True
            self.drag_started.emit()
        if self._dragging:
            self.move_clamped(self._win_start.x() + delta.x(), self._win_start.y() + delta.y())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            if self._dragging:
                self._dragging = False
                self.drag_ended.emit(self.pos())
            else:
                self.clicked.emit()
            self._press_global = None
            self._win_start = None
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            self.double_clicked.emit()
            event.accept()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # type: ignore[override]
        md = event.mimeData()
        if md and md.hasUrls():
            for u in md.urls():
                if u.isLocalFile() and is_supported_attachment(u.toLocalFile()):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # type: ignore[override]
        md = event.mimeData()
        if not md or not md.hasUrls():
            event.ignore()
            return
        paths = [
            Path(u.toLocalFile())
            for u in md.urls()
            if u.isLocalFile() and is_supported_attachment(u.toLocalFile())
        ]
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
        else:
            event.ignore()
