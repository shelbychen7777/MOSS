"""Unified multi-LLM provider layer (Gemini + OpenAI-compatible)."""
from .base import BaseLLMProvider, ChatAttachment, ChatMessage, ChatStepResult, LLMError, ToolCall
from .factory import (
    create_gemini_search_llm,
    create_llm,
    delete_profile,
    get_profile_config,
    get_task_profile_name,
    has_profile_key,
    list_profiles,
    resolve_profile_api_key,
    upsert_profile,
    validate_profile_name,
)
from .gemini_provider import GeminiProvider
from .openai_compat import OpenAICompatProvider

__all__ = [
    "BaseLLMProvider",
    "ChatAttachment",
    "ChatMessage",
    "ChatStepResult",
    "GeminiProvider",
    "LLMError",
    "OpenAICompatProvider",
    "ToolCall",
    "create_gemini_search_llm",
    "create_llm",
    "delete_profile",
    "get_profile_config",
    "get_task_profile_name",
    "has_profile_key",
    "list_profiles",
    "resolve_profile_api_key",
    "upsert_profile",
    "validate_profile_name",
]
