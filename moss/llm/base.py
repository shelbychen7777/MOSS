"""Base abstractions and message types for unified LLM providers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..digest.llm import LLMError


@dataclass
class ChatAttachment:
    """Image or document attached to a chat turn."""

    path: Path
    kind: str                 # "image" | "document"
    name: str
    mime_type: str = ""
    data: bytes | None = None
    text: str = ""


@dataclass
class ToolCall:
    """Normalized function/tool call requested by a model."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatStepResult:
    """Single step response from a chat completion with optional tool calls."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_model_msg: Any = None


@dataclass
class ChatMessage:
    """Provider-neutral conversation turn."""

    role: str                 # "user" | "assistant" | "tool"
    content: str = ""
    attachments: list[ChatAttachment] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None
    raw: Any = None


class BaseLLMProvider(ABC):
    """Unified interface for Gemini and OpenAI-compatible providers."""

    profile_name: str = "default"
    provider_name: str = "base"
    model: str = ""
    supports_vision: bool = False

    @abstractmethod
    def generate(self, contents: Any, *, config: Any = None, retries: int = 3) -> str:
        """Generate plain text completion."""

    @abstractmethod
    def structured(
        self,
        prompt: str,
        schema: Any,
        *,
        system: str | None = None,
        temperature: float = 0.3,
        retries: int = 3,
    ) -> Any:
        """Generate output validated against a Pydantic schema."""

    @abstractmethod
    def chat_step(
        self,
        messages: list[ChatMessage],
        *,
        system: str,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.6,
    ) -> ChatStepResult:
        """Run one conversational step, optionally returning tool calls."""
