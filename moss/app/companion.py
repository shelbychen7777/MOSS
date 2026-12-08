"""Desktop companion scheduler: Pomodoro focus timer, health reminders, greetings, and DND."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from ..config import Config, save_config

log = logging.getLogger(__name__)

_HOLIDAYS: dict[tuple[int, int], str] = {
    (1, 1): "🎉 {user}，新年快乐！新的一年 MOSS 会继续陪你盯紧 AI 前沿动态～",
    (2, 14): "💐 {user}，情人节快乐！忙完工作也别忘了享受生活呀～",
    (5, 1): "🌤️ {user}，劳动节快乐！假期好好休息，科技圈情报交给我盯着就好。",
    (6, 1): "🎈 {user}，儿童节快乐！祝你永远保持第一次看到新事物时的好奇心～",
    (10, 1): "🏮 {user}，国庆快乐！假期愉快，有大新闻 MOSS 随时向你汇报。",
    (10, 24): "💻 {user}，1024 程序员节快乐！愿算力充沛、代码零 Bug～",
    (12, 25): "🎄 {user}，圣诞快乐！愿灵感与好消息如期而至～",
}


def build_greeting(now: datetime, user_title: str = "B0SS") -> tuple[str, str] | None:
    """Return (greeting_key, message) for holiday or time-of-day window, else None."""
    user = (user_title or "B0SS").strip()
    day_str = now.date().isoformat()
    holiday_tmpl = _HOLIDAYS.get((now.month, now.day))
    if holiday_tmpl:
        return f"holiday:{day_str}", holiday_tmpl.format(user=user)

    hm = now.hour * 60 + now.minute
    if 6 * 60 <= hm <= 10 * 60 + 30:
        return (
            f"morning:{day_str}",
            f"☀️ 早安 {user}！新的一天元气满满，想看看今天 AI 圈有什么新鲜事吗？",
        )
    if 11 * 60 + 45 <= hm <= 13 * 60 + 30:
        return (
            f"noon:{day_str}",
            f"🍱 {user}，中午啦！记得按时吃午饭、眯一会儿再继续战斗～",
        )
    if 18 * 60 <= hm <= 21 * 60:
        return (
            f"evening:{day_str}",
            f"🌆 {user}，辛苦一天啦！傍晚注意放松肩颈，随时可以喊我陪你聊聊天～",
        )
    if hm >= 22 * 60 + 30 or hm < 3 * 60:
        return (
            f"night:{day_str}",
            f"🌙 {user}，夜深了注意早点休息哦，熬夜太伤算力啦～",
        )
    return None


class CompanionManager(QObject):
    """Coordinates Pomodoro focus sessions, health reminders, greetings, and DND mode."""

    pomodoro_tick = Signal(str, int)           # (phase: idle|work|break, remaining_sec)
    pomodoro_phase_changed = Signal(str, str)  # (phase, message)
    reminder_triggered = Signal(str, str)      # (kind: sedentary|water|eye|greeting|pomodoro, message)
    dnd_changed = Signal(bool)

    def __init__(self, cfg: Config, parent: QObject | None = None):
        super().__init__(parent)
        self.cfg = cfg
        self.dnd: bool = bool(cfg.get_path("companion.dnd", False))
        self.phase: str = "idle"
        self.remaining_sec: int = int(cfg.get_path("companion.pomodoro_work_min", 25)) * 60
        self.paused: bool = False
        self.completed_cycles: int = 0
        self._work_min: int = max(1, int(cfg.get_path("companion.pomodoro_work_min", 25)))
        self._break_min: int = max(1, int(cfg.get_path("companion.pomodoro_break_min", 5)))

        now_m = time.monotonic()
        self._last_health_ts: dict[str, float] = {
            "sedentary": now_m,
            "water": now_m,
            "eye": now_m,
        }
        self._state = self._load_state()

        self._pomo_timer = QTimer(self)
        self._pomo_timer.setInterval(1000)
        self._pomo_timer.timeout.connect(self._on_pomodoro_second)

        self._check_timer = QTimer(self)
        self._check_timer.setInterval(60_000)
        self._check_timer.timeout.connect(self.check_reminders)
        self._check_timer.start()

    @property
    def _state_path(self) -> Path:
        return self.cfg.data_dir / "companion_state.json"

    def _load_state(self) -> dict[str, Any]:
        today = datetime.now().date().isoformat()
        if self._state_path.exists():
            try:
                data = json.loads(self._state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    if data.get("cycles_date") == today:
                        self.completed_cycles = int(data.get("completed_cycles", 0))
                    else:
                        data["cycles_date"] = today
                        data["completed_cycles"] = 0
                    data.setdefault("sent_greetings", [])
                    return data
            except Exception:  # noqa: BLE001
                pass
        return {"cycles_date": today, "completed_cycles": 0, "sent_greetings": []}

    def _save_state(self) -> None:
        try:
            self._state["cycles_date"] = datetime.now().date().isoformat()
            self._state["completed_cycles"] = self.completed_cycles
            self._state_path.write_text(
                json.dumps(self._state, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def reload_config(self, cfg: Config) -> None:
        self.cfg = cfg
        new_dnd = bool(cfg.get_path("companion.dnd", False))
        if new_dnd != self.dnd:
            self.dnd = new_dnd
            self.dnd_changed.emit(self.dnd)
        self._work_min = max(1, int(cfg.get_path("companion.pomodoro_work_min", 25)))
        self._break_min = max(1, int(cfg.get_path("companion.pomodoro_break_min", 5)))
        if self.phase == "idle":
            self.remaining_sec = self._work_min * 60
            self.pomodoro_tick.emit(self.phase, self.remaining_sec)

    def set_dnd(self, enabled: bool, *, persist: bool = True) -> None:
        enabled = bool(enabled)
        if self.dnd == enabled:
            return
        self.dnd = enabled
        self.cfg.set_path("companion.dnd", enabled)
        if persist:
            save_config(self.cfg)
        self.dnd_changed.emit(enabled)

    # ---------------------------------------------------------------- 番茄专注钟
    def start_pomodoro(self, work_min: int | None = None, break_min: int | None = None) -> None:
        if work_min is not None:
            self._work_min = max(1, int(work_min))
        else:
            self._work_min = max(1, int(self.cfg.get_path("companion.pomodoro_work_min", 25)))
        if break_min is not None:
            self._break_min = max(1, int(break_min))
        else:
            self._break_min = max(1, int(self.cfg.get_path("companion.pomodoro_break_min", 5)))

        user = str(self.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        self.phase = "work"
        self.paused = False
        self.remaining_sec = self._work_min * 60
        self._pomo_timer.start()
        self.pomodoro_phase_changed.emit("work", f"🍅 专注模式开始（{self._work_min} 分钟），加油 {user}！")
        self.pomodoro_tick.emit(self.phase, self.remaining_sec)

    def pause_pomodoro(self) -> None:
        if self.phase != "idle" and not self.paused:
            self.paused = True
            self._pomo_timer.stop()
            self.pomodoro_tick.emit(self.phase, self.remaining_sec)

    def resume_pomodoro(self) -> None:
        if self.phase != "idle" and self.paused:
            self.paused = False
            self._pomo_timer.start()
            self.pomodoro_tick.emit(self.phase, self.remaining_sec)

    def toggle_pomodoro_pause(self) -> None:
        if self.phase == "idle":
            self.start_pomodoro()
        elif self.paused:
            self.resume_pomodoro()
        else:
            self.pause_pomodoro()

    def stop_pomodoro(self) -> None:
        self._pomo_timer.stop()
        self.phase = "idle"
        self.paused = False
        self.remaining_sec = self._work_min * 60
        self.pomodoro_phase_changed.emit("idle", "番茄钟已重置")
        self.pomodoro_tick.emit(self.phase, self.remaining_sec)

    def step_pomodoro_second(self) -> None:
        """Advance Pomodoro timer by 1 second (exposed for deterministic testing)."""
        self._on_pomodoro_second()

    def _on_pomodoro_second(self) -> None:
        if self.phase == "idle" or self.paused:
            return
        self.remaining_sec = max(0, self.remaining_sec - 1)
        if self.remaining_sec > 0:
            self.pomodoro_tick.emit(self.phase, self.remaining_sec)
            return

        user = self.cfg.get_path("persona.user_title", "B0SS")
        if self.phase == "work":
            self.completed_cycles += 1
            self._save_state()
            self.phase = "break"
            self.remaining_sec = self._break_min * 60
            msg = f"🎉 {user} 专注结束！已完成第 {self.completed_cycles} 个番茄，休息 {self._break_min} 分钟喝口水吧～"
            self.pomodoro_phase_changed.emit("break", msg)
            self.reminder_triggered.emit("pomodoro", msg)
            self.pomodoro_tick.emit(self.phase, self.remaining_sec)
        else:
            self._pomo_timer.stop()
            self.phase = "idle"
            self.paused = False
            self.remaining_sec = self._work_min * 60
            msg = f"☕ {user} 休息结束，随时可以开启下一轮专注！"
            self.pomodoro_phase_changed.emit("idle", msg)
            self.reminder_triggered.emit("pomodoro", msg)
            self.pomodoro_tick.emit(self.phase, self.remaining_sec)

    # ---------------------------------------------------------------- 健康提醒与问候
    def check_reminders(
        self,
        now: datetime | None = None,
        *,
        monotonic_now: float | None = None,
    ) -> list[tuple[str, str]]:
        """Evaluate scheduled health reminders & greetings; returns triggered events."""
        if self.dnd:
            return []

        dt = now or datetime.now()
        mono = monotonic_now if monotonic_now is not None else time.monotonic()
        user = str(self.cfg.get_path("persona.user_title", "B0SS") or "B0SS")
        triggered: list[tuple[str, str]] = []

        rules = (
            (
                "sedentary",
                "companion.sedentary_enabled",
                "companion.sedentary_interval_min",
                50,
                f"🧍 {user}，已经连续坐很久啦！站起来伸个懒腰活动一下吧～",
            ),
            (
                "water",
                "companion.water_enabled",
                "companion.water_interval_min",
                60,
                f"💧 {user}，记得喝几口温水补充水分，别等口渴了才喝哦～",
            ),
            (
                "eye",
                "companion.eye_enabled",
                "companion.eye_interval_min",
                40,
                f"👀 {user}，看屏幕挺久了，远眺窗外 20 秒让眼睛放松一下吧！",
            ),
        )

        for kind, en_key, int_key, default_min, msg in rules:
            if not self.cfg.get_path(en_key, True):
                self._last_health_ts[kind] = mono
                continue
            interval_sec = max(1, int(self.cfg.get_path(int_key, default_min))) * 60
            if mono - self._last_health_ts[kind] >= interval_sec:
                self._last_health_ts[kind] = mono
                triggered.append((kind, msg))
                self.reminder_triggered.emit(kind, msg)

        if self.cfg.get_path("companion.greetings_enabled", True):
            greet = build_greeting(dt, user)
            if greet:
                g_key, g_msg = greet
                sent: list[str] = list(self._state.get("sent_greetings") or [])
                if g_key not in sent:
                    sent.append(g_key)
                    self._state["sent_greetings"] = sent[-30:]
                    self._save_state()
                    triggered.append(("greeting", g_msg))
                    self.reminder_triggered.emit("greeting", g_msg)

        return triggered

    def dispose(self) -> None:
        self._pomo_timer.stop()
        self._check_timer.stop()
        self._save_state()
