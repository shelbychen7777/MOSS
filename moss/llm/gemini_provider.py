"""Gemini provider wrapping GeminiLLM with multimodal & tool-calling chat_step."""
from __future__ import annotations

import copy
import logging
import time
from typing import Any

from google.genai import types

from ..config import Config
from ..digest.llm import GeminiLLM, LLMError
from .base import BaseLLMProvider, ChatMessage, ChatStepResult, ToolCall

log = logging.getLogger(__name__)


def _effective_gemini_config(cfg: Config, profile_cfg: dict[str, Any] | None) -> Config:
    if not profile_cfg:
        return cfg
    eff = Config(copy.deepcopy(dict(cfg)))
    if profile_cfg.get("model"):
        eff.set_path("llm.model", profile_cfg["model"])
    if profile_cfg.get("api_key_env"):
        eff.set_path("llm.api_key_env", profile_cfg["api_key_env"])
    return eff


def _format_user_text(msg: ChatMessage) -> str:
    docs = [att for att in msg.attachments if att.kind == "document" and att.text]
    if not docs:
        return msg.content
    blocks = [
        f"--- 附件文档：{att.name} ---\n{att.text}\n--- 附件结束 ---"
        for att in docs
    ]
    base = msg.content.strip() or "请阅读以上附件文档并给出要点总结。"
    return "\n\n".join(blocks) + "\n\n" + base


class GeminiProvider(BaseLLMProvider):
    """Google Gemini provider supporting text, structured JSON, vision, and tool calls."""

    provider_name = "gemini"

    def __init__(
        self,
        cfg: Config,
        *,
        profile_name: str = "gemini",
        profile_cfg: dict[str, Any] | None = None,
    ):
        self.cfg = cfg
        self.profile_name = profile_name
        pcfg = profile_cfg or {}
        eff = _effective_gemini_config(cfg, profile_cfg)
        direct_key = str(pcfg.get("api_key") or "").strip() or None
        self._inner = GeminiLLM(eff, api_key=direct_key)
        self.model = self._inner.model
        self.client = self._inner.client
        self.supports_vision = bool(pcfg.get("supports_vision", True))

    def generate(self, contents: Any, *, config: Any = None, retries: int = 3) -> str:
        return self._inner.generate(contents, config=config, retries=retries)

    def structured(
        self,
        prompt: str,
        schema: Any,
        *,
        system: str | None = None,
        temperature: float = 0.3,
        retries: int = 3,
    ) -> Any:
        return self._inner.structured(
            prompt, schema, system=system, temperature=temperature, retries=retries
        )

    def chat_step(
        self,
        messages: list[ChatMessage],
        *,
        system: str,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.6,
    ) -> ChatStepResult:
        contents: list[types.Content] = []
        pending_tool_parts: list[types.Part] = []

        def flush_tool_parts() -> None:
            nonlocal pending_tool_parts
            if pending_tool_parts:
                contents.append(types.Content(role="user", parts=pending_tool_parts))
                pending_tool_parts = []

        for msg in messages:
            if msg.role == "tool":
                pending_tool_parts.append(
                    types.Part.from_function_response(
                        name=msg.tool_name or "tool",
                        response={"result": msg.content},
                    )
                )
                continue

            flush_tool_parts()
            if msg.role == "assistant":
                if isinstance(msg.raw, types.Content):
                    contents.append(msg.raw)
                else:
                    contents.append(
                        types.Content(role="model", parts=[types.Part.from_text(text=msg.content or "")])
                    )
                continue

            # role == "user"
            parts: list[types.Part] = [types.Part.from_text(text=_format_user_text(msg))]
            for att in msg.attachments:
                if att.kind == "image" and att.data:
                    parts.append(
                        types.Part.from_bytes(
                            data=att.data,
                            mime_type=att.mime_type or "image/png",
                        )
                    )
            contents.append(types.Content(role="user", parts=parts))

        flush_tool_parts()

        gemini_tools = None
        if tools:
            decls = [
                types.FunctionDeclaration(
                    name=t["name"],
                    description=t.get("description", ""),
                    parameters_json_schema=t.get("parameters", {"type": "object", "properties": {}}),
                )
                for t in tools
            ]
            gemini_tools = [types.Tool(function_declarations=decls)]

        cfg = types.GenerateContentConfig(
            system_instruction=system,
            tools=gemini_tools,
            temperature=temperature,
        )

        last_err: Exception | None = None
        model_to_use = self.model
        for attempt in range(3):
            try:
                resp = self.client.models.generate_content(
                    model=model_to_use,
                    contents=contents,
                    config=cfg,
                )
                self.model = model_to_use
                self._inner.model = model_to_use

                raw_content = None
                text_parts: list[str] = []
                if getattr(resp, "candidates", None):
                    raw_content = resp.candidates[0].content
                    for part in getattr(raw_content, "parts", None) or []:
                        pt = getattr(part, "text", None)
                        if pt:
                            text_parts.append(pt)

                calls: list[ToolCall] = []
                for idx, fc in enumerate(getattr(resp, "function_calls", None) or []):
                    calls.append(
                        ToolCall(
                            id=f"call_{idx}_{fc.name}",
                            name=fc.name,
                            arguments=dict(fc.args or {}),
                        )
                    )
                text = "\n".join(text_parts).strip() if text_parts else ""
                return ChatStepResult(text=text, tool_calls=calls, raw_model_msg=raw_content)
            except Exception as e:  # noqa: BLE001
                last_err = e
                msg_str = str(e)
                if "NOT_FOUND" in msg_str or "404" in msg_str:
                    alt = self._inner.pick_fallback_model()
                    if alt and alt != model_to_use:
                        log.warning("模型 %s 不可用，自动切换到 %s", model_to_use, alt)
                        model_to_use = alt
                        continue
                transient = any(
                    k in msg_str.lower()
                    for k in ("timeout", "timed out", "429", "503", "502", "connection", "unavailable", "reset")
                )
                if attempt < 2 and transient:
                    wait = 2 * (attempt + 1)
                    log.warning("Gemini 调用失败 (%s), %ds 后重试", e, wait)
                    time.sleep(wait)
                    continue
                break

        raise LLMError(f"Gemini 对话调用失败: {last_err}")
