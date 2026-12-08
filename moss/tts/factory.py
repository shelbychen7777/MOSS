"""Factory for pluggable TTS engines."""
from __future__ import annotations

from ..config import Config
from .base import BaseTTSEngine
from .edge_engine import EdgeTTSEngine
from .http_engine import HttpTTSEngine
from .local_onnx_engine import LocalOnnxTTSEngine


def create_tts_engine(cfg: Config) -> BaseTTSEngine:
    engine = str(cfg.get_path("tts.engine", "edge") or "edge").strip().lower()
    if engine == "edge":
        return EdgeTTSEngine(cfg)
    if engine in ("local_onnx", "onnx", "local"):
        return LocalOnnxTTSEngine(cfg)
    if engine == "http":
        return HttpTTSEngine(cfg)
    raise ValueError(f"未知 TTS 引擎: {engine}")
