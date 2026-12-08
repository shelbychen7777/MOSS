"""配置加载与保存。"""
from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

IS_FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", ROOT))


def _read_windows_user_env(name: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as k:
            val, _ = winreg.QueryValueEx(k, name)
            return str(val).strip() or None
    except OSError:
        return None


class Config(dict):
    """dict 子类，支持 cfg.get_path("a.b.c", default) 与 set_path 访问嵌套项。"""

    def get_path(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set_path(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        cur: dict[str, Any] = self
        for part in parts[:-1]:
            nxt = cur.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                cur[part] = nxt
            cur = nxt
        cur[parts[-1]] = value

    @property
    def data_dir(self) -> Path:
        p = ROOT / self.get_path("paths.data_dir", "data")
        p.mkdir(parents=True, exist_ok=True)
        return p

    def get_env(self, env_name: str) -> str | None:
        if not env_name:
            return None
        return os.environ.get(env_name) or _read_windows_user_env(env_name) or None

    @property
    def api_key(self) -> str | None:
        env = self.get_path("llm.api_key_env", "GEMINI_API_KEY")
        return self.get_env(env)

    @property
    def proxy(self) -> str | None:
        return self.get_path("network.proxy") or None


@lru_cache(maxsize=1)
def load_config(path: str | None = None) -> Config:
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    if not cfg_path.exists():
        bundled = BUNDLE_DIR / "config.yaml"
        if bundled.exists() and bundled.resolve() != cfg_path.resolve():
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundled, cfg_path)
    with open(cfg_path, encoding="utf-8") as f:
        return Config(yaml.safe_load(f) or {})


def save_config(cfg: Config, path: str | None = None) -> None:
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    with open(cfg_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(dict(cfg), f, allow_unicode=True, sort_keys=False)
    load_config.cache_clear()


def reload_config(path: str | None = None) -> Config:
    load_config.cache_clear()
    return load_config(path)
