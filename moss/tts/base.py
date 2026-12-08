"""Base abstractions and text preparation helpers for MOSS TTS."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Config

_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+\.)\s+", re.MULTILINE)


class TTSError(RuntimeError):
    """Raised when TTS synthesis fails or engine prerequisites are missing."""


@dataclass
class VoicePackInfo:
    """Descriptor for a locally imported ONNX voice pack under voices/."""

    id: str
    name: str
    path: Path
    engine_hint: str = "onnx"
    model_file: str = ""
    config_file: str = ""
    tokens_file: str = ""
    command: str = ""
    description: str = ""


def clean_text_for_tts(text: str, *, max_chars: int = 1200) -> str:
    """Strip Markdown/HTML/URLs and normalize whitespace for natural speech."""
    s = (text or "").strip()
    if not s:
        return ""
    s = _CODE_FENCE_RE.sub(" 代码片段略 ", s)
    s = _MD_IMAGE_RE.sub(r"\1", s)
    s = _MD_LINK_RE.sub(r"\1", s)
    s = _URL_RE.sub("", s)
    s = _HTML_TAG_RE.sub(" ", s)
    s = _HEADING_RE.sub("", s)
    s = _BULLET_RE.sub("", s)
    s = s.replace("**", "").replace("__", "").replace("`", "").replace(">", "")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    lines = [ln for ln in lines if ln]
    joined = "。".join(lines)
    joined = re.sub(r"([。！？!?；;])。+", r"\1", joined)
    joined = re.sub(r"\s{2,}", " ", joined).strip()
    if len(joined) > max_chars:
        cut = joined[:max_chars]
        for sep in ("。", "！", "？", "；", "\n"):
            pos = cut.rfind(sep)
            if pos >= max_chars // 2:
                cut = cut[: pos + 1]
                break
        joined = cut
    return joined


def build_digest_speech_text(digest: dict[str, Any], cfg: Config) -> str:
    """Build a spoken summary script from a daily or periodic digest dict."""
    user = cfg.get_path("persona.user_title", "B0SS")
    name = cfg.get_path("persona.name", "MOSS")
    kind = digest.get("kind")
    parts: list[str] = []

    if kind in ("weekly", "monthly", "custom"):
        label = digest.get("period_label") or digest.get("slug") or "周期复盘"
        title = digest.get("title") or label
        parts.append(f"{user} 好，我是 {name}，为你播报 {label}：{title}。")
        if digest.get("overview"):
            parts.append(str(digest["overview"]))
        trends = digest.get("trends") or []
        for idx, tr in enumerate(trends[:4], start=1):
            parts.append(f"第{idx}条趋势，{tr.get('theme', '')}：{tr.get('summary', '')}")
        if digest.get("outlook"):
            parts.append(f"下阶段展望：{digest['outlook']}")
    else:
        rep_date = digest.get("date") or "今日"
        parts.append(f"{user} 好，我是 {name}，为你播报 {rep_date} 的 AI 科技早报。")
        if digest.get("overview"):
            parts.append(str(digest["overview"]))
        top = digest.get("top") or []
        if top:
            parts.append("以下是今日重点头条：")
            for idx, item in enumerate(top[:4], start=1):
                t = item.get("title_zh") or item.get("title") or ""
                s = item.get("summary_zh") or item.get("analysis") or ""
                parts.append(f"第{idx}条，{t}。{s}")
        else:
            for sec in (digest.get("sections") or [])[:2]:
                entries = sec.get("entries") or []
                if entries:
                    parts.append(f"{sec.get('name', '')}：")
                    for e in entries[:2]:
                        parts.append(str(e.get("title_zh") or e.get("title") or ""))

    if digest.get("moss_comment"):
        comment = str(digest["moss_comment"])
        if user and user != "B0SS" and "B0SS" in comment:
            comment = comment.replace("B0SS", user)
        parts.append(f"{name} 简评：{comment}")

    return clean_text_for_tts("\n".join(parts), max_chars=1500)


class BaseTTSEngine(ABC):
    """Abstract interface implemented by all TTS engines."""

    name: str = "base"

    @abstractmethod
    def synthesize(self, text: str, out_dir: Path) -> Path:
        """Synthesize spoken audio for `text` and return the saved audio file path."""
