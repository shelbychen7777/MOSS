"""OpenAI-compatible LLM provider (DeepSeek, Qwen/DashScope, Ollama, custom)."""
from __future__ import annotations

import base64
import json
import logging
import re
import time
from typing import Any

import httpx
from openai import OpenAI

from ..config import Config
from ..digest.llm import LLMError
from .base import BaseLLMProvider, ChatMessage, ChatStepResult, ToolCall

log = logging.getLogger(__name__)


def _strip_json_fences(raw: str) -> str:
    txt = (raw or "").strip()
    m = re.match(r"^```(?:json)?\s*\n?(.*?)\n?```$", txt, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return txt


def _is_local_url(url: str) -> bool:
    low = (url or "").lower()
    return "127.0.0.1" in low or "localhost" in low or "[::1]" in low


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


class OpenAICompatProvider(BaseLLMProvider):
    """OpenAI Chat Completions compatible provider."""

    provider_name = "openai_compat"

    def __init__(
        self,
        cfg: Config,
        *,
        profile_name: str = "openai_compat",
        profile_cfg: dict[str, Any] | None = None,
    ):
        self.cfg = cfg
        self.profile_name = profile_name
        pcfg = profile_cfg or {}
        self.model = str(pcfg.get("model") or cfg.get_path("llm.model", "gpt-4o-mini")).strip()
        self.base_url = str(pcfg.get("base_url") or "").strip()
        self.api_key_env = str(pcfg.get("api_key_env") or "").strip()
        self.supports_vision = bool(pcfg.get("supports_vision", False))

        if self.api_key_env or pcfg.get("api_key"):
            direct = str(pcfg.get("api_key") or "").strip()
            key = direct or cfg.get_env(self.api_key_env)
            if not key:
                raise LLMError(
                    f"未检测到模型配置「{profile_name}」所需的环境变量 {self.api_key_env}"
                )
        else:
            key = "ollama"

        timeout = float(cfg.get_path("network.timeout", 30))
        proxy = cfg.proxy
        if proxy and not _is_local_url(self.base_url):
            http_client = httpx.Client(proxy=proxy, timeout=timeout)
        else:
            http_client = httpx.Client(timeout=timeout)

        self.client = OpenAI(
            api_key=key,
            base_url=self.base_url or None,
            http_client=http_client,
        )

    def _call_completions(self, retries: int = 3, **kwargs: Any) -> Any:
        last_err: Exception | None = None
        for attempt in range(max(1, retries)):
            try:
                return self.client.chat.completions.create(**kwargs)
            except Exception as e:  # noqa: BLE001
                last_err = e
                msg_str = str(e).lower()
                transient = any(
                    k in msg_str
                    for k in ("timeout", "timed out", "429", "503", "502", "connection", "unavailable", "reset")
                )
                if attempt < retries - 1 and transient:
                    wait = 2 * (attempt + 1)
                    log.warning("OpenAI 兼容接口调用失败 (%s), %ds 后重试", e, wait)
                    time.sleep(wait)
                    continue
                break
        raise LLMError(f"模型 {self.profile_name} ({self.model}) 调用失败: {last_err}")

    def generate(self, contents: Any, *, config: Any = None, retries: int = 3) -> str:
        if isinstance(contents, list):
            prompt = "\n".join(str(x) for x in contents)
        else:
            prompt = str(contents)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
        }
        if isinstance(config, dict) and "temperature" in config:
            kwargs["temperature"] = config["temperature"]
        resp = self._call_completions(retries=retries, **kwargs)
        return (resp.choices[0].message.content or "").strip()

    def structured(
        self,
        prompt: str,
        schema: Any,
        *,
        system: str | None = None,
        temperature: float = 0.3,
        retries: int = 3,
    ) -> Any:
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        sys_parts = [system.strip()] if system else []
        sys_parts.append(
            "请严格按照以下 JSON Schema 输出单个合法 JSON 对象，不要输出任何 Markdown 代码块、解释或多余文字：\n"
            f"{schema_json}"
        )
        messages = [
            {"role": "system", "content": "\n\n".join(sys_parts)},
            {"role": "user", "content": prompt},
        ]

        try:
            resp = self._call_completions(
                retries=retries,
                model=self.model,
                messages=messages,
                temperature=temperature,
                response_format={"type": "json_object"},
            )
        except LLMError as err:
            if "response_format" in str(err).lower() or "400" in str(err):
                resp = self._call_completions(
                    retries=retries,
                    model=self.model,
                    messages=messages,
                    temperature=temperature,
                )
            else:
                raise

        raw = _strip_json_fences(resp.choices[0].message.content or "")
        try:
            return schema.model_validate_json(raw)
        except Exception as e:
            raise LLMError(f"模型 {self.model} 返回的 JSON 未通过校验: {e}\n原始输出: {raw[:400]}") from e

    def chat_step(
        self,
        messages: list[ChatMessage],
        *,
        system: str,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.6,
    ) -> ChatStepResult:
        oai_msgs: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for msg in messages:
            if msg.role == "tool":
                oai_msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id or "call_0",
                        "content": msg.content,
                    }
                )
            elif msg.role == "assistant":
                entry: dict[str, Any] = {"role": "assistant", "content": msg.content or None}
                if msg.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in msg.tool_calls
                    ]
                oai_msgs.append(entry)
            else:
                text = _format_user_text(msg)
                images = [a for a in msg.attachments if a.kind == "image" and a.data]
                if images and self.supports_vision:
                    parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
                    for img in images:
                        b64 = base64.b64encode(img.data or b"").decode("ascii")
                        mime = img.mime_type or "image/png"
                        parts.append(
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime};base64,{b64}"},
                            }
                        )
                    oai_msgs.append({"role": "user", "content": parts})
                else:
                    oai_msgs.append({"role": "user", "content": text})

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": oai_msgs,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t.get("description", ""),
                        "parameters": t.get("parameters", {"type": "object", "properties": {}}),
                    },
                }
                for t in tools
            ]

        resp = self._call_completions(retries=3, **kwargs)
        choice_msg = resp.choices[0].message
        calls: list[ToolCall] = []
        for idx, tc in enumerate(getattr(choice_msg, "tool_calls", None) or []):
            fn = tc.function
            try:
                args = json.loads(fn.arguments or "{}")
                if not isinstance(args, dict):
                    args = {}
            except Exception:
                args = {}
            calls.append(
                ToolCall(
                    id=tc.id or f"call_{idx}_{fn.name}",
                    name=fn.name,
                    arguments=args,
                )
            )
        return ChatStepResult(
            text=(choice_msg.content or "").strip(),
            tool_calls=calls,
            raw_model_msg=choice_msg,
        )
