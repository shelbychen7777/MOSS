"""Factory and routing helpers for multi-LLM profiles."""
from __future__ import annotations

from typing import Any

from ..config import Config
from .base import BaseLLMProvider
from .gemini_provider import GeminiProvider
from .openai_compat import OpenAICompatProvider


def list_profiles(cfg: Config) -> dict[str, dict[str, Any]]:
    """Return configured LLM profiles, synthesizing a default gemini profile if needed."""
    raw = cfg.get_path("llm.profiles", {})
    if isinstance(raw, dict) and raw:
        return {str(k): dict(v or {}) for k, v in raw.items()}
    return {
        "gemini": {
            "provider": cfg.get_path("llm.provider", "gemini"),
            "model": cfg.get_path("llm.model", "gemini-3.8-flash"),
            "api_key_env": cfg.get_path("llm.api_key_env", "GEMINI_API_KEY"),
            "supports_vision": True,
        }
    }


def get_task_profile_name(cfg: Config, task: str = "chat") -> str:
    """Resolve the active profile name for a task ('digest' or 'chat')."""
    profiles = list_profiles(cfg)
    chosen = cfg.get_path(f"llm.routing.{task}")
    if chosen and chosen in profiles:
        return str(chosen)
    if "gemini" in profiles:
        return "gemini"
    return next(iter(profiles))


def get_profile_config(cfg: Config, profile_name: str) -> dict[str, Any]:
    profiles = list_profiles(cfg)
    if profile_name in profiles:
        return dict(profiles[profile_name])
    return dict(profiles[get_task_profile_name(cfg, "chat")])


def validate_profile_name(name: str) -> str:
    """Validate and normalize a profile ID (non-empty and free of '.' path separators)."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise ValueError("模型配置名称不能为空")
    if "." in cleaned:
        raise ValueError("模型配置名称不能包含 '.'")
    return cleaned


def _normalize_profile_dict(profile_cfg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "provider": str(profile_cfg.get("provider") or "openai_compat").strip(),
        "model": str(profile_cfg.get("model") or "").strip(),
        "base_url": str(profile_cfg.get("base_url") or "").strip(),
        "api_key_env": str(profile_cfg.get("api_key_env") or "").strip(),
        "supports_vision": bool(profile_cfg.get("supports_vision", False)),
    }
    direct_key = str(profile_cfg.get("api_key") or "").strip()
    if direct_key:
        out["api_key"] = direct_key
    return out


def upsert_profile(cfg: Config, name: str, profile_cfg: dict[str, Any]) -> None:
    """Insert or update a model profile in cfg."""
    clean_name = validate_profile_name(name)
    profiles = list_profiles(cfg)
    profiles[clean_name] = _normalize_profile_dict(profile_cfg)
    cfg.set_path("llm.profiles", profiles)


def delete_profile(cfg: Config, name: str) -> None:
    """Delete a model profile and reassign routing if needed (refuses deleting last profile)."""
    clean_name = validate_profile_name(name)
    profiles = list_profiles(cfg)
    if clean_name not in profiles:
        return
    if len(profiles) <= 1:
        raise ValueError("至少需要保留一个模型配置，无法删除最后一个配置")
    del profiles[clean_name]
    cfg.set_path("llm.profiles", profiles)
    fallback = "gemini" if "gemini" in profiles else next(iter(profiles))
    for task in ("digest", "chat"):
        if cfg.get_path(f"llm.routing.{task}") == clean_name:
            cfg.set_path(f"llm.routing.{task}", fallback)


def resolve_profile_api_key(cfg: Config, profile_cfg: dict[str, Any]) -> str | None:
    """Return direct profile api_key if present, otherwise resolve from api_key_env."""
    direct = str(profile_cfg.get("api_key") or "").strip()
    if direct:
        return direct
    env = str(profile_cfg.get("api_key_env") or "").strip()
    if not env:
        return None
    return cfg.get_env(env)


def has_profile_key(cfg: Config, task_or_profile: str = "digest", *, is_profile: bool = False) -> bool:
    """Return True if the selected profile does not need an API key or its key is configured."""
    name = task_or_profile if is_profile else get_task_profile_name(cfg, task_or_profile)
    pcfg = get_profile_config(cfg, name)
    if resolve_profile_api_key(cfg, pcfg):
        return True
    env = str(pcfg.get("api_key_env") or "").strip()
    if not env:
        # Local OpenAI-compatible servers (e.g. Ollama / vLLM) use empty api_key_env
        return bool(pcfg.get("base_url") or pcfg.get("provider") == "openai_compat")
    return False


def create_llm(
    cfg: Config,
    *,
    task: str = "chat",
    profile_name: str | None = None,
) -> BaseLLMProvider:
    """Instantiate the routed LLM provider for the given task or explicit profile."""
    name = profile_name or get_task_profile_name(cfg, task)
    pcfg = get_profile_config(cfg, name)
    provider = str(pcfg.get("provider") or "gemini").strip().lower()
    if provider == "gemini":
        return GeminiProvider(cfg, profile_name=name, profile_cfg=pcfg)
    if provider in ("openai", "openai_compat", "openai-compatible"):
        return OpenAICompatProvider(cfg, profile_name=name, profile_cfg=pcfg)
    raise ValueError(f"未知 LLM provider 类型: {provider}")


def create_gemini_search_llm(cfg: Config) -> GeminiProvider | None:
    """Return a GeminiProvider for Google Search Grounding if a Gemini API key is available."""
    profiles = list_profiles(cfg)
    g_cfg = profiles.get("gemini", {
        "provider": "gemini",
        "model": cfg.get_path("llm.model", "gemini-3.8-flash"),
        "api_key_env": cfg.get_path("llm.api_key_env", "GEMINI_API_KEY"),
        "supports_vision": True,
    })
    if not resolve_profile_api_key(cfg, g_cfg):
        return None
    try:
        return GeminiProvider(cfg, profile_name="gemini", profile_cfg=g_cfg)
    except Exception:
        return None
