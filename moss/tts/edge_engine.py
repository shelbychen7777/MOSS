"""Edge-TTS online neural voice synthesis engine."""
from __future__ import annotations

import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..config import Config
from .base import BaseTTSEngine, TTSError, clean_text_for_tts

EDGE_VOICES: list[tuple[str, str]] = [
    ("zh-CN-XiaoxiaoNeural", "晓晓 (女声 · 温柔自然)"),
    ("zh-CN-YunxiNeural", "云希 (男声 · 阳光清朗)"),
    ("zh-CN-XiaoyiNeural", "晓伊 (女声 · 活泼灵动)"),
    ("zh-CN-YunjianNeural", "云健 (男声 · 播音稳重)"),
    ("zh-TW-HsiaoChenNeural", "曉臻 (女声 · 台湾腔)"),
]

EDGE_RATES: list[str] = ["-20%", "-10%", "+0%", "+10%", "+20%", "+30%"]


def _run_coro(coro) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(coro)
        return
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(lambda: asyncio.run(coro)).result()


class EdgeTTSEngine(BaseTTSEngine):
    """Microsoft Edge neural TTS synthesizer using edge-tts."""

    name = "edge"

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def synthesize(self, text: str, out_dir: Path) -> Path:
        cleaned = clean_text_for_tts(text)
        if not cleaned:
            raise TTSError("没有可朗读的文本内容")

        try:
            import edge_tts
        except ImportError as e:
            raise TTSError("未安装 edge-tts，请运行 pip install edge-tts") from e

        voice = str(self.cfg.get_path("tts.edge_voice", "zh-CN-XiaoxiaoNeural") or "zh-CN-XiaoxiaoNeural").strip()
        rate = str(self.cfg.get_path("tts.edge_rate", "+0%") or "+0%").strip()
        proxy = self.cfg.proxy or None

        out_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(f"{voice}|{rate}|{cleaned}".encode("utf-8")).hexdigest()[:16]
        out_path = out_dir / f"edge_{digest}.mp3"
        if out_path.exists() and out_path.stat().st_size > 0:
            return out_path

        tmp_path = out_dir / f"edge_{digest}.tmp.mp3"

        async def _save() -> None:
            comm = edge_tts.Communicate(cleaned, voice=voice, rate=rate, proxy=proxy)
            await comm.save(str(tmp_path))

        try:
            _run_coro(_save())
            if not tmp_path.exists() or tmp_path.stat().st_size == 0:
                raise TTSError("Edge-TTS 未返回有效音频数据")
            tmp_path.replace(out_path)
            return out_path
        except TTSError:
            raise
        except Exception as e:  # noqa: BLE001
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise TTSError(f"Edge-TTS 合成失败: {e}") from e
