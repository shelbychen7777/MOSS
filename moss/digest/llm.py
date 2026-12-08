"""Gemini 客户端封装（带代理与重试），供日报与后续对话模块共用。"""
from __future__ import annotations

import logging
import re
import time
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from ..config import Config

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class GeminiLLM:
    def __init__(self, cfg: Config, *, api_key: str | None = None):
        resolved_key = (api_key or "").strip() or cfg.api_key
        if not resolved_key:
            env = cfg.get_path("llm.api_key_env", "GEMINI_API_KEY")
            raise LLMError(f"未找到 Gemini API Key，请设置环境变量 {env}")
        self.model = cfg.get_path("llm.model", "gemini-3.8-flash")
        http = {"timeout": 180_000}
        if cfg.proxy:
            http["client_args"] = {"proxy": cfg.proxy}
            http["async_client_args"] = {"proxy": cfg.proxy}
        self.client = genai.Client(api_key=resolved_key, http_options=types.HttpOptions(**http))
        self._fell_back = False

    def pick_fallback_model(self) -> str | None:
        """从可用模型中选版本号最高的通用 Flash 模型（排除 lite/image/preview 等）。"""
        best: tuple[tuple[int, ...], str] | None = None
        for m in self.client.models.list():
            name = (m.name or "").removeprefix("models/")
            if "generateContent" not in (m.supported_actions or []):
                continue
            mt = re.fullmatch(r"gemini-(\d+(?:\.\d+)*)-flash", name)
            if not mt:
                continue
            ver = tuple(int(x) for x in mt.group(1).split("."))
            if best is None or ver > best[0]:
                best = (ver, name)
        return best[1] if best else None

    def generate(
        self,
        contents,
        *,
        config: types.GenerateContentConfig | None = None,
        retries: int = 3,
    ) -> types.GenerateContentResponse:
        last: Exception | None = None
        for attempt in range(retries):
            try:
                return self.client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
            except Exception as e:  # noqa: BLE001
                last = e
                code = getattr(e, "code", None)
                if code == 404 and not self._fell_back:
                    self._fell_back = True
                    alt = self.pick_fallback_model()
                    if alt and alt != self.model:
                        log.warning("模型 %s 不可用，自动改用 %s（可在 config.yaml 中修改 llm.model）", self.model, alt)
                        self.model = alt
                        continue
                if isinstance(code, int) and 400 <= code < 500 and code != 429:
                    break
                if attempt == retries - 1:
                    break
                wait = 5 * (2 ** attempt)
                log.warning("Gemini 调用失败(%d/%d): %s；%ds 后重试", attempt + 1, retries, e, wait)
                time.sleep(wait)
        raise LLMError(f"Gemini 调用失败: {last}")

    def structured(self, prompt: str, schema: type[T], *, system: str | None = None,
                   temperature: float = 0.3, retries: int = 3) -> T:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json",
            response_schema=schema,
        )
        resp = self.generate(prompt, config=config, retries=retries)
        if resp.parsed is not None:
            return resp.parsed  # type: ignore[return-value]
        return schema.model_validate_json(resp.text or "")
