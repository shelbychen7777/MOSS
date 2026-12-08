"""MOSS 动画与行为状态机。"""
from __future__ import annotations

import random
import time
from enum import Enum

from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Signal
from PySide6.QtGui import QGuiApplication


class PetState(str, Enum):
    IDLE = "idle"
    WALK = "walk"
    SLEEP = "sleep"
    WORK = "work"
    DONE = "done"
    ERROR = "error"
    DRAG = "drag"
    TALK = "talk"


_IDLE_QUIPS = [
    "{user}，今天想先看哪个模型的新消息？",
    "算力不够？不如先喝口水，我继续盯着开源榜～",
    "眼镜擦亮了！随时准备帮 {user} 抓新论文。",
    "好奇怪，最近大家都叫自己 Agent，其实我也是！",
    "双击我就可以直接看今天的 AI 日报哦，{user}。",
]


class PetStateMachine(QObject):
    state_changed = Signal(str, bool)      # (action_name, facing_left)
    move_requested = Signal(int, int)      # (new_x, new_y)
    quip_requested = Signal(str)

    def __init__(
        self,
        *,
        autonomous_walk: bool = True,
        sleep_after_sec: int = 180,
        user_title: str = "B0SS",
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.state: PetState = PetState.IDLE
        self.facing_left: bool = False
        self.job_active: bool = False
        self.autonomous_walk: bool = autonomous_walk
        self.sleep_after_sec: int = max(15, int(sleep_after_sec))
        self._user_title: str = (user_title or "B0SS").strip() or "B0SS"
        self._last_interaction: float = time.monotonic()

        self._pos = QPoint(0, 0)
        self._size = (140, 140)
        self._walk_target: QPoint | None = None
        self._walk_fx: float = 0.0
        self._walk_fy: float = 0.0

        self._decision_timer = QTimer(self)
        self._decision_timer.setSingleShot(True)
        self._decision_timer.timeout.connect(self._on_decision)

        self._walk_timer = QTimer(self)
        self._walk_timer.setInterval(33)
        self._walk_timer.timeout.connect(self._on_walk_tick)

        self._temp_timer = QTimer(self)
        self._temp_timer.setSingleShot(True)
        self._temp_timer.timeout.connect(self._on_temp_timeout)

        self._schedule_decision()

    def sync_geometry(self, pos: QPoint, size: tuple[int, int]) -> None:
        self._pos = QPoint(pos)
        self._size = size
        self._walk_fx = float(pos.x())
        self._walk_fy = float(pos.y())

    def touch_interaction(self) -> None:
        self._last_interaction = time.monotonic()

    def _schedule_decision(self) -> None:
        self._decision_timer.start(random.randint(7000, 15000))

    def _transition(self, new_state: PetState, *, facing_left: bool | None = None) -> None:
        if facing_left is not None:
            self.facing_left = facing_left
        if new_state != PetState.WALK:
            self._walk_timer.stop()
            self._walk_target = None
        if new_state not in (PetState.DONE, PetState.ERROR, PetState.TALK):
            self._temp_timer.stop()
        changed = (self.state != new_state) or (facing_left is not None)
        self.state = new_state
        if changed:
            self.state_changed.emit(new_state.value, self.facing_left)

    def _available_bounds(self) -> QRect:
        center = QPoint(self._pos.x() + self._size[0] // 2, self._pos.y() + self._size[1] // 2)
        screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)

    def _on_decision(self) -> None:
        self._schedule_decision()
        if self.job_active or self.state != PetState.IDLE:
            return
        idle_elapsed = time.monotonic() - self._last_interaction
        if idle_elapsed >= self.sleep_after_sec:
            self._transition(PetState.SLEEP)
            return

        roll = random.random()
        if self.autonomous_walk and roll < 0.65:
            self._start_random_walk()
        elif roll < 0.80:
            self.quip_requested.emit(random.choice(_IDLE_QUIPS).format(user=self._user_title))

    def _start_random_walk(self) -> None:
        bounds = self._available_bounds()
        max_x = max(bounds.left(), bounds.right() - self._size[0])
        max_y = max(bounds.top(), bounds.bottom() - self._size[1])
        dx = random.choice([-1, 1]) * random.randint(80, 320)
        dy = random.randint(-45, 45)
        tx = max(bounds.left(), min(max_x, self._pos.x() + dx))
        ty = max(bounds.top(), min(max_y, self._pos.y() + dy))
        if abs(tx - self._pos.x()) < 16 and abs(ty - self._pos.y()) < 10:
            return
        self._walk_target = QPoint(tx, ty)
        self._walk_fx = float(self._pos.x())
        self._walk_fy = float(self._pos.y())
        facing_left = tx < self._pos.x()
        self._transition(PetState.WALK, facing_left=facing_left)
        self._walk_timer.start()

    def _on_walk_tick(self) -> None:
        if self.state != PetState.WALK or self._walk_target is None:
            self._walk_timer.stop()
            return
        dx = self._walk_target.x() - self._walk_fx
        dy = self._walk_target.y() - self._walk_fy
        dist = (dx * dx + dy * dy) ** 0.5
        speed = 2.6
        if dist <= speed:
            self._pos = QPoint(self._walk_target)
            self.move_requested.emit(self._pos.x(), self._pos.y())
            self._transition(PetState.IDLE)
            return
        self._walk_fx += dx / dist * speed
        self._walk_fy += dy / dist * speed
        nx, ny = int(round(self._walk_fx)), int(round(self._walk_fy))
        if nx != self._pos.x() or ny != self._pos.y():
            self._pos = QPoint(nx, ny)
            self.move_requested.emit(nx, ny)

    def _on_temp_timeout(self) -> None:
        if not self.job_active and self.state in (PetState.DONE, PetState.ERROR, PetState.TALK):
            self._transition(PetState.IDLE)

    # ---- 外部状态控制 ----
    def start_work(self) -> None:
        self.touch_interaction()
        self.job_active = True
        self._transition(PetState.WORK)

    def finish_work(self, ok: bool) -> None:
        self.touch_interaction()
        self.job_active = False
        self._transition(PetState.DONE if ok else PetState.ERROR)
        self._temp_timer.start(12000 if ok else 10000)

    def begin_drag(self) -> None:
        self.touch_interaction()
        self._transition(PetState.DRAG)

    def end_drag(self) -> None:
        self.touch_interaction()
        self._transition(PetState.WORK if self.job_active else PetState.IDLE)

    def wake_up(self) -> bool:
        self.touch_interaction()
        if self.state == PetState.SLEEP:
            self._transition(PetState.IDLE)
            return True
        return False

    def set_talk(self, duration_ms: int = 3500) -> None:
        self.touch_interaction()
        if self.job_active or self.state == PetState.DRAG:
            return
        self._transition(PetState.TALK)
        self._temp_timer.start(max(1000, duration_ms))

    def set_autonomous_walk(self, enabled: bool) -> None:
        self.autonomous_walk = enabled
        if not enabled and self.state == PetState.WALK:
            self._transition(PetState.IDLE)

    def set_user_title(self, user_title: str) -> None:
        self._user_title = (user_title or "B0SS").strip() or "B0SS"
