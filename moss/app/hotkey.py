"""Windows global hotkey manager using Win32 RegisterHotKey + QAbstractNativeEventFilter."""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject

from ..config import Config

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MOD_MAP = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "super": MOD_WIN,
    "meta": MOD_WIN,
}

_VK_SPECIAL = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "ins": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "/": 0xBF,
    ".": 0xBE,
    ",": 0xBC,
    ";": 0xBA,
    "'": 0xDE,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    "-": 0xBD,
    "=": 0xBB,
    "`": 0xC0,
}


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Parse a shortcut string like 'Alt+Shift+M' into Win32 (modifiers, vk_code)."""
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        raise ValueError("快捷键不能为空")

    mods = 0
    key_token: str | None = None
    for part in parts:
        low = part.lower()
        if low in _MOD_MAP:
            mods |= _MOD_MAP[low]
        elif key_token is None:
            key_token = part
        else:
            raise ValueError(f"快捷键包含多个主键: {spec}")

    if not key_token:
        raise ValueError(f"快捷键缺少主键: {spec}")

    low_key = key_token.lower()
    vk: int | None = None
    if len(key_token) == 1 and key_token.isalnum():
        vk = ord(key_token.upper())
    elif low_key.startswith("f") and low_key[1:].isdigit():
        fn = int(low_key[1:])
        if 1 <= fn <= 24:
            vk = 0x70 + (fn - 1)
    elif low_key in _VK_SPECIAL:
        vk = _VK_SPECIAL[low_key]

    if vk is None:
        raise ValueError(f"不支持的按键名称: {key_token}")

    is_fn = 0x70 <= vk <= 0x87
    if mods == 0 and not is_fn:
        raise ValueError(f"全局快捷键必须包含修饰键（如 Alt/Ctrl/Shift）或使用 F1~F24: {spec}")

    return mods, vk


class _WinHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, on_hotkey: Callable[[int], None]):
        super().__init__()
        self._on_hotkey = on_hotkey

    def nativeEventFilter(self, eventType, message):  # noqa: N802,N803
        if bytes(eventType) == b"windows_generic_MSG" and message is not None:
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    self._on_hotkey(int(msg.wParam))
                    return True, 0
            except Exception as e:  # noqa: BLE001
                log.debug("解析 WM_HOTKEY 事件失败: %s", e)
        return False, 0


class GlobalHotkeyManager(QObject):
    """Registers and dispatches Win32 global hotkeys safely."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._registered_ids: set[int] = set()
        self._filter: _WinHotkeyFilter | None = None
        if sys.platform == "win32":
            app = QCoreApplication.instance()
            if app is not None:
                self._filter = _WinHotkeyFilter(self._dispatch)
                app.installNativeEventFilter(self._filter)

    def _dispatch(self, hotkey_id: int) -> None:
        cb = self._callbacks.get(hotkey_id)
        if cb:
            try:
                cb()
            except Exception as e:  # noqa: BLE001
                log.warning("快捷键回调执行异常: %s", e)

    def register(self, hotkey_id: int, spec: str, callback: Callable[[], None]) -> tuple[bool, str]:
        try:
            mods, vk = parse_hotkey(spec)
        except ValueError as e:
            return False, str(e)

        if sys.platform != "win32":
            return False, "当前平台不支持 Win32 全局快捷键"

        user32 = ctypes.windll.user32
        if hotkey_id in self._registered_ids:
            user32.UnregisterHotKey(None, hotkey_id)
            self._registered_ids.discard(hotkey_id)

        ok = bool(user32.RegisterHotKey(None, hotkey_id, mods | MOD_NOREPEAT, vk))
        if not ok:
            # 某些系统/虚拟环境不接受 MOD_NOREPEAT 时降级尝试一次
            ok = bool(user32.RegisterHotKey(None, hotkey_id, mods, vk))
        if not ok:
            err = ctypes.GetLastError()
            msg = f"热键 {spec} 已被系统或其他程序占用 (Win32 error {err})"
            log.warning(msg)
            return False, msg

        self._registered_ids.add(hotkey_id)
        self._callbacks[hotkey_id] = callback
        return True, f"已注册 {spec}"

    def unregister_all(self) -> None:
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            for hid in list(self._registered_ids):
                try:
                    user32.UnregisterHotKey(None, hid)
                except Exception:  # noqa: BLE001
                    pass
        self._registered_ids.clear()
        self._callbacks.clear()

    def apply_config(
        self,
        cfg: Config,
        callbacks: dict[str, Callable[[], None]],
    ) -> dict[str, tuple[bool, str]]:
        self.unregister_all()
        if not cfg.get_path("hotkeys.enabled", True):
            return {}
        statuses: dict[str, tuple[bool, str]] = {}
        for idx, (key, cb) in enumerate(callbacks.items(), start=1):
            spec = str(cfg.get_path(f"hotkeys.{key}", "") or "").strip()
            if not spec:
                continue
            ok, msg = self.register(idx, spec, cb)
            statuses[key] = (ok, msg)
        return statuses

    def dispose(self) -> None:
        self.unregister_all()
        if self._filter is not None:
            app = QCoreApplication.instance()
            if app is not None:
                try:
                    app.removeNativeEventFilter(self._filter)
                except Exception:  # noqa: BLE001
                    pass
            self._filter = None
