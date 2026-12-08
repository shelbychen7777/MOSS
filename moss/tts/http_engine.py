"""Custom HTTP TTS engine (compatible with GPT-SoVITS, CosyVoice, Fish-Speech, etc.)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx

from ..config import Config
from .base import BaseTTSEngine, TTSError, clean_text_for_tts


def _is_local_url(url: str) -> bool:
    low = (url or "").lower()
    return "127.0.0.1" in low or "localhost" in low or "[::1]" in low


def _ext_from_content_type(ct: str, fallback: str) -> str:
    low = (ct or "").lower()
    if "mpeg" in low or "mp3" in low:
        return "mp3"
    if "ogg" in low:
        return "ogg"
    if "wav" in low:
        return "wav"
    if "flac" in low:
        return "flac"
    fmt = (fallback or "wav").strip().lstrip(".").lower()
    return fmt or "wav"


class HttpTTSEngine(BaseTTSEngine):
    """Generic HTTP TTS endpoint client."""

    name = "http"

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def synthesize(self, text: str, out_dir: Path) -> Path:
        cleaned = clean_text_for_tts(text)
        if not cleaned:
            raise TTSError("没有可朗读的文本内容")

        url = str(self.cfg.get_path("tts.http_url", "") or "").strip()
        if not url:
            raise TTSError("未配置 HTTP TTS 接口地址 (tts.http_url)")

        method = str(self.cfg.get_path("tts.http_method", "POST") or "POST").strip().upper()
        headers = dict(self.cfg.get_path("tts.http_headers", {}) or {})
        template = str(
            self.cfg.get_path("tts.http_body_template", '{"text": "{text}", "text_lang": "zh"}')
            or '{"text": "{text}"}'
        )
        fmt = str(self.cfg.get_path("tts.http_response_format", "wav") or "wav")

        out_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(f"{method}|{url}|{template}|{cleaned}".encode("utf-8")).hexdigest()[:16]
        for cand_ext in (fmt, "wav", "mp3", "ogg"):
            cached = out_dir / f"http_{digest}.{cand_ext}"
            if cached.exists() and cached.stat().st_size > 0:
                return cached

        timeout = float(self.cfg.get_path("network.timeout", 30))
        proxy = None if _is_local_url(url) else (self.cfg.proxy or None)

        try:
            with httpx.Client(proxy=proxy, timeout=timeout, follow_redirects=True) as client:
                if method == "GET":
                    resp = client.get(url, params={"text": cleaned}, headers=headers)
                else:
                    escaped_text = json.dumps(cleaned, ensure_ascii=False)[1:-1]
                    body_str = template.replace("{text}", escaped_text)
                    try:
                        payload: Any = json.loads(body_str)
                        resp = client.post(url, json=payload, headers=headers)
                    except json.JSONDecodeError:
                        resp = client.post(url, content=body_str.encode("utf-8"), headers=headers)
                resp.raise_for_status()
                audio_bytes = resp.content
                if not audio_bytes:
                    raise TTSError("HTTP TTS 接口返回空音频数据")
                ext = _ext_from_content_type(resp.headers.get("content-type", ""), fmt)
        except TTSError:
            raise
        except Exception as e:  # noqa: BLE001
            raise TTSError(f"HTTP TTS 请求失败: {e}") from e

        out_path = out_dir / f"http_{digest}.{ext}"
        out_path.write_bytes(audio_bytes)
        return out_path
