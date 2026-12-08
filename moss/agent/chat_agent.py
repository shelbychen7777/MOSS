"""MOSS 对话智能体：多轮对话 + 多模型路由 + 多模态附件 + 工具调用循环 + 三层记忆接入。"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Sequence

from google.genai import types

from ..config import Config
from ..knowledge.chroma_store import KnowledgeStore
from ..llm import ChatAttachment, ChatMessage, create_llm
from .memory import MemoryManager
from .persona import PersonaManager
from .reader import load_attachment
from .tools import TOOL_LABELS, AgentToolbox

log = logging.getLogger(__name__)


@dataclass
class AgentReply:
    text: str
    tools_used: list[str] = field(default_factory=list)
    sources: list[dict[str, str]] = field(default_factory=list)


class MossAgent:
    def __init__(
        self,
        cfg: Config,
        *,
        store: KnowledgeStore | None = None,
        llm: Any = None,
        persona: PersonaManager | None = None,
        memory: MemoryManager | None = None,
    ):
        self.cfg = cfg
        self.store = store or KnowledgeStore(cfg)
        self._llm = llm
        self._explicit_llm = llm is not None
        self.persona = persona or PersonaManager(cfg)
        self.memory = memory or MemoryManager(cfg, self.store, self.persona)
        self.toolbox = AgentToolbox(cfg, self.store, self._get_llm)

    def _get_llm(self) -> Any:
        if self._llm is None:
            self._llm = create_llm(self.cfg, task="chat")
        return self._llm

    def reset_llm(self) -> None:
        if not self._explicit_llm:
            self._llm = None

    def _recall_for_prompt(self, user_text: str) -> str:
        try:
            if self.store.memories.count() == 0:
                return ""
            hits = self.store.search_memories(user_text, top_k=4)
            lines = [f"- {h['text']}" for h in hits if h["score"] >= 0.45]
            return "\n".join(lines)
        except Exception as e:  # noqa: BLE001
            log.debug("预检索长期记忆跳过: %s", e)
            return ""

    def _normalize_attachments(self, attachments: Sequence[Path | str | ChatAttachment] | None) -> list[ChatAttachment]:
        out: list[ChatAttachment] = []
        for item in attachments or []:
            if isinstance(item, ChatAttachment):
                out.append(item)
            else:
                out.append(load_attachment(item))
        return out

    def chat(
        self,
        user_text: str,
        *,
        attachments: Sequence[Path | str | ChatAttachment] | None = None,
        progress: Callable[[str], None] = lambda s: None,
        persist: bool = True,
    ) -> AgentReply:
        user_title = str(self.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        user_text = (user_text or "").strip()
        try:
            loaded_atts = self._normalize_attachments(attachments)
        except Exception as e:  # noqa: BLE001
            return AgentReply(text=f"{user_title}，附件读取失败：{e}")

        if not user_text and not loaded_atts:
            return AgentReply(text=f"{user_title}，你好像什么都没输入呀？")

        effective_text = user_text or "请阅读并分析我发来的附件内容。"
        llm = self._get_llm()

        has_images = any(a.kind == "image" for a in loaded_atts)
        if has_images and not getattr(llm, "supports_vision", True):
            prof = getattr(llm, "profile_name", None) or getattr(llm, "model", "当前模型")
            return AgentReply(
                text=(
                    f"{user_title}，当前对话模型「{prof}」暂不支持图片理解，没法直接看图哦。\n"
                    "你可以到「应用设置 → 模型与快捷键」将对话模型切换为 Gemini 或开启支持视觉的模型后再试。"
                )
            )

        memories_text = self._recall_for_prompt(effective_text)
        sys_prompt = self.persona.build_system_prompt(date.today().isoformat(), memories_text)
        max_steps = max(1, int(self.cfg.get_path("agent.max_tool_steps", 5)))
        tools_used: list[str] = []
        sources: list[dict[str, str]] = []
        seen_urls: set[str] = set()

        if hasattr(llm, "chat_step"):
            reply_text = self._chat_with_provider(
                llm,
                effective_text,
                loaded_atts,
                sys_prompt,
                max_steps=max_steps,
                progress=progress,
                tools_used=tools_used,
                sources=sources,
                seen_urls=seen_urls,
            )
        else:
            reply_text = self._chat_legacy_mock(
                llm,
                effective_text,
                loaded_atts,
                sys_prompt,
                max_steps=max_steps,
                progress=progress,
                tools_used=tools_used,
                sources=sources,
                seen_urls=seen_urls,
            )

        if not reply_text:
            reply_text = f"{user_title}，我刚才走神了一下，没能组织好回答，可以再问一次吗？"

        saved_user = effective_text
        if loaded_atts:
            names = ", ".join(a.name for a in loaded_atts)
            saved_user = f"[附件: {names}] {effective_text}"
        self.memory.append_turn(saved_user, reply_text, tools_used=tools_used, persist=persist)
        return AgentReply(text=reply_text, tools_used=tools_used, sources=sources)

    def _chat_with_provider(
        self,
        llm: Any,
        user_text: str,
        loaded_atts: list[ChatAttachment],
        sys_prompt: str,
        *,
        max_steps: int,
        progress: Callable[[str], None],
        tools_used: list[str],
        sources: list[dict[str, str]],
        seen_urls: set[str],
    ) -> str:
        messages: list[ChatMessage] = []
        for msg in self.memory.recent_messages():
            role = "user" if msg["role"] == "user" else "assistant"
            messages.append(ChatMessage(role=role, content=msg["text"]))
        messages.append(ChatMessage(role="user", content=user_text, attachments=loaded_atts))

        tool_defs = self.toolbox.tool_specs()
        reply_text = ""
        for _step in range(max_steps):
            step = llm.chat_step(messages, system=sys_prompt, tools=tool_defs, temperature=0.7)
            if not step.tool_calls:
                reply_text = (step.text or "").strip()
                break

            messages.append(
                ChatMessage(
                    role="assistant",
                    content=step.text,
                    tool_calls=step.tool_calls,
                    raw=step.raw_model_msg,
                )
            )
            for tc in step.tool_calls:
                fname = tc.name or ""
                fargs = dict(tc.arguments or {})
                progress(TOOL_LABELS.get(fname, f"正在调用 {fname}…"))
                if fname not in tools_used:
                    tools_used.append(fname)
                res_dict, new_sources = self.toolbox.dispatch(fname, fargs)
                for s in new_sources:
                    u = s.get("url") or ""
                    if u and u not in seen_urls:
                        seen_urls.add(u)
                        sources.append(s)
                messages.append(
                    ChatMessage(
                        role="tool",
                        content=json.dumps(res_dict, ensure_ascii=False),
                        tool_call_id=tc.id,
                        tool_name=fname,
                    )
                )
        else:
            final_step = llm.chat_step(messages, system=sys_prompt, tools=None, temperature=0.7)
            reply_text = (final_step.text or "").strip()

        return reply_text

    def _chat_legacy_mock(
        self,
        llm: Any,
        user_text: str,
        loaded_atts: list[ChatAttachment],
        sys_prompt: str,
        *,
        max_steps: int,
        progress: Callable[[str], None],
        tools_used: list[str],
        sources: list[dict[str, str]],
        seen_urls: set[str],
    ) -> str:
        contents: list[types.Content] = []
        for msg in self.memory.recent_messages():
            contents.append(
                types.Content(
                    role="user" if msg["role"] == "user" else "model",
                    parts=[types.Part.from_text(text=msg["text"])],
                )
            )
        doc_blocks = [
            f"--- 附件文档：{a.name} ---\n{a.text}\n--- 附件结束 ---"
            for a in loaded_atts
            if a.kind == "document" and a.text
        ]
        full_text = "\n\n".join(doc_blocks + [user_text]) if doc_blocks else user_text
        user_parts: list[types.Part] = [types.Part.from_text(text=full_text)]
        for a in loaded_atts:
            if a.kind == "image" and a.data:
                user_parts.append(types.Part.from_bytes(data=a.data, mime_type=a.mime_type or "image/png"))
        contents.append(types.Content(role="user", parts=user_parts))

        tool_cfg = types.GenerateContentConfig(
            system_instruction=sys_prompt,
            tools=[self.toolbox.tool_spec()],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.7,
        )
        reply_text = ""
        for _step in range(max_steps):
            resp = llm.generate(contents, config=tool_cfg)
            fcalls = list(getattr(resp, "function_calls", None) or [])
            if not fcalls:
                reply_text = (resp.text or "").strip()
                break

            if resp.candidates and resp.candidates[0].content:
                contents.append(resp.candidates[0].content)

            resp_parts: list[types.Part] = []
            for fc in fcalls:
                fname = fc.name or ""
                fargs = dict(fc.args or {})
                progress(TOOL_LABELS.get(fname, f"正在调用 {fname}…"))
                if fname not in tools_used:
                    tools_used.append(fname)
                res_dict, new_sources = self.toolbox.dispatch(fname, fargs)
                for s in new_sources:
                    u = s.get("url") or ""
                    if u and u not in seen_urls:
                        seen_urls.add(u)
                        sources.append(s)
                resp_parts.append(
                    types.Part.from_function_response(
                        name=fname,
                        response={"result": res_dict},
                    )
                )
            contents.append(types.Content(role="user", parts=resp_parts))
        else:
            final_cfg = types.GenerateContentConfig(system_instruction=sys_prompt, temperature=0.7)
            resp = llm.generate(contents, config=final_cfg)
            reply_text = (resp.text or "").strip()

        return reply_text

    def end_session(self) -> dict[str, Any]:
        if not self.memory.has_unsummarized():
            return {"added": 0, "updated": 0, "evolved": False}
        return self.memory.consolidate_session(self._get_llm())
