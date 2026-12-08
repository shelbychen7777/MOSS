"""Lightweight audio player using Windows MCI (supports MP3 and WAV without extra Qt plugins)."""
from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)


def _mci_send(command: str) -> tuple[int, str]:
    if sys.platform != "win32":
        return 0, ""
    buf = ctypes.create_unicode_buffer(256)
    err = ctypes.windll.winmm.mciSendStringW(command, buf, 255, 0)
    return int(err), buf.value


class AudioPlayer(QObject):
    """Non-blocking audio clip player with start/finish/error Qt signals."""

    started = Signal(Path)
    finished = Signal()
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._alias = f"moss_tts_{id(self)}"
        self._playing = False
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(250)
        self._poll_timer.timeout.connect(self._poll_status)

    def is_playing(self) -> bool:
        return self._playing

    def play(self, path: Path) -> None:
        p = Path(path)
        if not p.exists():
            self.failed.emit(f"音频文件不存在: {p}")
            return

        self.stop()
        if sys.platform != "win32":
            self.started.emit(p)
            self._playing = False
            self.finished.emit()
            return

        abs_path = str(p.resolve())
        _mci_send(f"close {self._alias}")
        err, _ = _mci_send(f'open "{abs_path}" type mpegvideo alias {self._alias}')
        if err != 0:
            # 某些 WAV 驱动不接受 mpegvideo，降级自动识别
            err, _ = _mci_send(f'open "{abs_path}" alias {self._alias}')
        if err != 0:
            self.failed.emit(f"无法打开音频设备播放 {p.name} (MCI error {err})")
            return

        err, _ = _mci_send(f"play {self._alias}")
        if err != 0:
            _mci_send(f"close {self._alias}")
            self.failed.emit(f"音频播放失败 (MCI error {err})")
            return

        self._playing = True
        self._poll_timer.start()
        self.started.emit(p)

    def stop(self) -> None:
        was_playing = self._playing
        self._poll_timer.stop()
        self._playing = False
        if sys.platform == "win32":
            _mci_send(f"stop {self._alias}")
            _mci_send(f"close {self._alias}")
        if was_playing:
            self.finished.emit()

    def _poll_status(self) -> None:
        if not self._playing:
            self._poll_timer.stop()
            return
        err, mode = _mci_send(f"status {self._alias} mode")
        if err != 0 or mode.strip().lower() not in ("playing", "seeking"):
            self._poll_timer.stop()
            self._playing = False
            if sys.platform == "win32":
                _mci_send(f"close {self._alias}")
            self.finished.emit()
