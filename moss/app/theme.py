"""Dual-theme design system (Cosmos Neon + Classic Light), cosmic painter backdrop, DWM titlebar, and Qt digest HTML."""
from __future__ import annotations

import ctypes
import html
import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from ..config import ROOT

THEMES_DIR = ROOT / "themes"
DEFAULT_THEME = "cosmos"
BUILTIN_THEMES = ("cosmos", "light")
VALID_THEMES = BUILTIN_THEMES
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")

THEME_META: dict[str, dict[str, str]] = {
    "cosmos": {
        "name": "深空霓虹",
        "subtitle": "靛紫星云 · 轻玻璃拟态 · 电光蓝高亮",
    },
    "light": {
        "name": "经典浅色",
        "subtitle": "清透浅灰 · 亮白卡片 · 日间护眼",
    },
}

THEME_TOKENS: dict[str, dict[str, str]] = {
    "cosmos": {
        "window_bg": "#140732",
        "sidebar_bg": "rgba(18, 7, 44, 0.80)",
        "sidebar_border": "rgba(216, 132, 232, 0.20)",
        "card_bg": "rgba(31, 13, 64, 0.72)",
        "card_border": "rgba(216, 132, 232, 0.24)",
        "nested_bg": "rgba(20, 8, 46, 0.62)",
        "nested_border": "rgba(167, 139, 250, 0.22)",
        "glass_hover": "rgba(217, 26, 140, 0.16)",
        "text_primary": "#F8FAFC",
        "text_secondary": "#E2D4F0",
        "text_muted": "#B89CD0",
        "accent_cyan": "#38BDF8",
        "accent_magenta": "#EC4899",
        "primary_grad_start": "#D91A8C",
        "primary_grad_end": "#7C2AE8",
        "primary_hover_start": "#EC289D",
        "primary_hover_end": "#8B3DF5",
        "nav_hover_bg": "rgba(255, 255, 255, 0.08)",
        "nav_checked_start": "rgba(217, 26, 140, 0.88)",
        "nav_checked_end": "rgba(124, 42, 232, 0.82)",
        "btn_bg": "rgba(44, 18, 86, 0.78)",
        "btn_border": "rgba(216, 132, 232, 0.30)",
        "btn_hover_bg": "rgba(64, 26, 118, 0.88)",
        "btn_hover_border": "#38BDF8",
        "input_bg": "rgba(17, 7, 42, 0.82)",
        "input_border": "rgba(192, 132, 252, 0.32)",
        "input_focus": "#38BDF8",
        "popup_bg": "#1D0B40",
        "popup_sel": "#A21CAF",
        "tab_bg": "rgba(25, 10, 56, 0.65)",
        "tab_selected_bg": "rgba(48, 19, 96, 0.88)",
        "badge_bg": "rgba(56, 189, 248, 0.14)",
        "badge_text": "#BAE6FD",
        "badge_border": "rgba(56, 189, 248, 0.36)",
        "busy_bg": "rgba(236, 72, 153, 0.18)",
        "busy_text": "#FBCFE8",
        "busy_border": "rgba(244, 114, 182, 0.45)",
        "chip_bg": "rgba(56, 189, 248, 0.14)",
        "chip_text": "#BAE6FD",
        "chip_border": "rgba(56, 189, 248, 0.32)",
        "chip_hover": "rgba(56, 189, 248, 0.24)",
        "accent_chip_bg": "rgba(217, 26, 140, 0.18)",
        "accent_chip_text": "#FBCFE8",
        "accent_chip_border": "rgba(244, 114, 182, 0.38)",
        "accent_chip_hover": "rgba(217, 26, 140, 0.28)",
        "state_ok": "#34D399",
        "state_warn": "#FB7185",
        "state_info": "#38BDF8",
        "state_muted": "#B89CD0",
        "browser_bg": "rgba(21, 8, 48, 0.72)",
        "clock_bg": "rgba(18, 7, 44, 0.72)",
        "menu_bg": "#1D0B42",
        "menu_border": "rgba(216, 132, 232, 0.34)",
        "menu_hover": "rgba(217, 26, 140, 0.32)",
        "scrollbar_thumb": "rgba(216, 132, 232, 0.32)",
        "scrollbar_hover": "rgba(56, 189, 248, 0.55)",
        # Bubble & HTML colors
        "bubble_bg_r": "26",
        "bubble_bg_g": "10",
        "bubble_bg_b": "58",
        "bubble_bg_a": "242",
        "bubble_border": "#C048B8",
        "bubble_text": "#F8FAFC",
        "bubble_hint": "#38BDF8",
        "bubble_close": "#C9ABD9",
        "bubble_close_hover": "#FFFFFF",
        "html_text": "#EDE5FA",
        "html_sub": "#BFA8DA",
        "html_heading": "#FFFFFF",
        "html_link": "#5CE1FF",
        "html_card_bg": "#240E4D",
        "html_card_border": "#4D2584",
        "html_overview_bg": "#2E115E",
        "html_overview_border": "#A838A8",
        "html_quote_border": "#6F2D9E",
        "html_quote_text": "#F5D0FE",
        "html_tag_bg": "#1D3566",
        "html_tag_text": "#7DD3FC",
        "html_star_bg": "#4F174E",
        "html_star_text": "#F9A8D4",
        "html_fav_saved": "#FBBF24",
        "html_fav_idle": "#A78BFA",
        "html_rank": "#F472B6",
        "html_divider": "#3B1C6E",
        "html_code_bg": "#351968",
        "user_bubble_bg": "#B81D8A",
        "user_bubble_text": "#FFFFFF",
        "bot_bubble_bg": "#271054",
        "bot_bubble_border": "#522A8E",
        "bot_bubble_text": "#F3EEFA",
    },
    "light": {
        "window_bg": "#F4F6FB",
        "sidebar_bg": "#FFFFFF",
        "sidebar_border": "#E2E8F0",
        "card_bg": "#FFFFFF",
        "card_border": "#E2E8F0",
        "nested_bg": "#F8FAFC",
        "nested_border": "#E2E8F0",
        "glass_hover": "#EEF2FF",
        "text_primary": "#0F172A",
        "text_secondary": "#334155",
        "text_muted": "#64748B",
        "accent_cyan": "#2563EB",
        "accent_magenta": "#3B5BFF",
        "primary_grad_start": "#3B5BFF",
        "primary_grad_end": "#2563EB",
        "primary_hover_start": "#2F49D8",
        "primary_hover_end": "#1D4ED8",
        "nav_hover_bg": "#F1F5F9",
        "nav_checked_start": "#EEF2FF",
        "nav_checked_end": "#E0E7FF",
        "btn_bg": "#FFFFFF",
        "btn_border": "#CBD5E1",
        "btn_hover_bg": "#F8FAFC",
        "btn_hover_border": "#94A3B8",
        "input_bg": "#FFFFFF",
        "input_border": "#CBD5E1",
        "input_focus": "#3B5BFF",
        "popup_bg": "#FFFFFF",
        "popup_sel": "#EEF2FF",
        "tab_bg": "#E2E8F0",
        "tab_selected_bg": "#FFFFFF",
        "badge_bg": "#EEF2FF",
        "badge_text": "#3730A3",
        "badge_border": "#C7D2FE",
        "busy_bg": "#FEF3C7",
        "busy_text": "#92400E",
        "busy_border": "#FDE68A",
        "chip_bg": "#EEF2FF",
        "chip_text": "#3730A3",
        "chip_border": "#C7D2FE",
        "chip_hover": "#E0E7FF",
        "accent_chip_bg": "#ECFDF5",
        "accent_chip_text": "#065F46",
        "accent_chip_border": "#A7F3D0",
        "accent_chip_hover": "#D1FAE5",
        "state_ok": "#16A34A",
        "state_warn": "#DC2626",
        "state_info": "#2563EB",
        "state_muted": "#64748B",
        "browser_bg": "#FFFFFF",
        "clock_bg": "#F8FAFC",
        "menu_bg": "#FFFFFF",
        "menu_border": "#E2E8F0",
        "menu_hover": "#EEF2FF",
        "scrollbar_thumb": "rgba(148, 163, 184, 0.45)",
        "scrollbar_hover": "rgba(100, 116, 139, 0.7)",
        "bubble_bg_r": "255",
        "bubble_bg_g": "255",
        "bubble_bg_b": "255",
        "bubble_bg_a": "246",
        "bubble_border": "#CBD5E1",
        "bubble_text": "#1E293B",
        "bubble_hint": "#2563EB",
        "bubble_close": "#94A3B8",
        "bubble_close_hover": "#334155",
        "html_text": "#1E293B",
        "html_sub": "#64748B",
        "html_heading": "#0F172A",
        "html_link": "#2563EB",
        "html_card_bg": "#FFFFFF",
        "html_card_border": "#E2E8F0",
        "html_overview_bg": "#EEF2FF",
        "html_overview_border": "#C7D2FE",
        "html_quote_border": "#C7D2FE",
        "html_quote_text": "#312E81",
        "html_tag_bg": "#EEF2FF",
        "html_tag_text": "#3B5BFF",
        "html_star_bg": "#FEF3C7",
        "html_star_text": "#B45309",
        "html_fav_saved": "#D97706",
        "html_fav_idle": "#94A3B8",
        "html_rank": "#F97316",
        "html_divider": "#F1F5F9",
        "html_code_bg": "#E2E8F0",
        "user_bubble_bg": "#2563EB",
        "user_bubble_text": "#FFFFFF",
        "bot_bubble_bg": "#FFFFFF",
        "bot_bubble_border": "#E2E8F0",
        "bot_bubble_text": "#1E293B",
    },
}


def _slugify_id(raw: str, fallback: str = "custom_theme") -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip()).strip("_").lower()
    return s or fallback


def _safe_extract_zip(zip_path: Path, extract_dir: Path) -> Path:
    """Safely extract a .zip archive into extract_dir and unwrap a single root folder."""
    base = extract_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member_name = info.filename.replace("\\", "/")
            if not member_name or member_name.startswith("/"):
                raise ValueError(f"压缩包包含非法路径: {info.filename}")
            target = (base / member_name).resolve()
            if target != base and not target.is_relative_to(base):
                raise ValueError(f"压缩包包含越界路径: {info.filename}")
        zf.extractall(base)
    entries = [p for p in base.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return base


def _find_background_file(folder: Path, preferred: str = "") -> Path | None:
    if preferred:
        cand = (folder / preferred).resolve()
        if cand.is_file() and cand.is_relative_to(folder.resolve()) and cand.suffix.lower() in IMAGE_EXTS:
            return cand
    for ext in IMAGE_EXTS:
        cand = folder / f"background{ext}"
        if cand.is_file():
            return cand
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            return p
    return None


def _read_custom_theme(folder: Path) -> dict[str, Any] | None:
    manifest = folder / "theme.json"
    if not folder.is_dir() or not manifest.is_file():
        return None
    try:
        meta = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            return None
    except Exception:  # noqa: BLE001
        return None

    base = str(meta.get("base") or DEFAULT_THEME).strip().lower()
    if base not in BUILTIN_THEMES:
        base = DEFAULT_THEME
    bg_path = _find_background_file(folder, str(meta.get("background") or ""))
    raw_alpha = meta.get("overlay_alpha")
    try:
        alpha = float(raw_alpha) if raw_alpha is not None else (0.36 if base == "cosmos" else 0.56)
    except (TypeError, ValueError):
        alpha = 0.36 if base == "cosmos" else 0.56
    alpha = max(0.0, min(0.9, alpha))

    raw_tokens = meta.get("tokens")
    tokens = {str(k): str(v) for k, v in raw_tokens.items()} if isinstance(raw_tokens, dict) else {}
    return {
        "id": folder.name,
        "name": str(meta.get("name") or folder.name),
        "subtitle": str(meta.get("subtitle") or f"自定义主题（基于{'深空霓虹' if base == 'cosmos' else '经典浅色'}）"),
        "base": base,
        "is_builtin": False,
        "path": folder,
        "background_path": bg_path,
        "overlay_alpha": alpha,
        "tokens": tokens,
    }


def list_themes(themes_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return built-in and user-installed custom themes."""
    items: list[dict[str, Any]] = [
        {
            "id": tid,
            "name": THEME_META[tid]["name"],
            "subtitle": THEME_META[tid]["subtitle"],
            "base": tid,
            "is_builtin": True,
            "path": None,
            "background_path": None,
            "overlay_alpha": 0.0,
            "tokens": {},
        }
        for tid in BUILTIN_THEMES
    ]
    base_dir = Path(themes_dir) if themes_dir is not None else THEMES_DIR
    if base_dir.is_dir():
        for sub in sorted(base_dir.iterdir()):
            if sub.name in BUILTIN_THEMES:
                continue
            spec = _read_custom_theme(sub)
            if spec is not None:
                items.append(spec)
    return items


def normalize_theme(theme_id: str | None, themes_dir: Path | None = None) -> str:
    val = str(theme_id or DEFAULT_THEME).strip()
    low = val.lower()
    if low in BUILTIN_THEMES:
        return low
    if val and "/" not in val and "\\" not in val and ".." not in val:
        base_dir = Path(themes_dir) if themes_dir is not None else THEMES_DIR
        if _read_custom_theme(base_dir / val) is not None:
            return val
    return DEFAULT_THEME


def get_theme_spec(theme_id: str | None, themes_dir: Path | None = None) -> dict[str, Any]:
    tid = normalize_theme(theme_id, themes_dir=themes_dir)
    if tid in BUILTIN_THEMES:
        return {
            "id": tid,
            "name": THEME_META[tid]["name"],
            "subtitle": THEME_META[tid]["subtitle"],
            "base": tid,
            "is_builtin": True,
            "path": None,
            "background_path": None,
            "overlay_alpha": 0.0,
            "tokens": {},
        }
    base_dir = Path(themes_dir) if themes_dir is not None else THEMES_DIR
    spec = _read_custom_theme(base_dir / tid)
    return spec if spec is not None else get_theme_spec(DEFAULT_THEME)


def get_theme_meta(theme_id: str | None, themes_dir: Path | None = None) -> dict[str, str]:
    spec = get_theme_spec(theme_id, themes_dir=themes_dir)
    return {"name": spec["name"], "subtitle": spec["subtitle"]}


def get_theme_base(theme_id: str | None, themes_dir: Path | None = None) -> str:
    return str(get_theme_spec(theme_id, themes_dir=themes_dir)["base"])


def is_dark_theme(theme_id: str | None, themes_dir: Path | None = None) -> bool:
    return get_theme_base(theme_id, themes_dir=themes_dir) == "cosmos"


def get_theme_id(cfg: Any, themes_dir: Path | None = None) -> str:
    if cfg is None:
        return DEFAULT_THEME
    getter = getattr(cfg, "get_path", None)
    raw = getter("ui.theme", DEFAULT_THEME) if callable(getter) else DEFAULT_THEME
    return normalize_theme(raw, themes_dir=themes_dir)


def get_theme_tokens(theme_id: str = DEFAULT_THEME, themes_dir: Path | None = None) -> dict[str, str]:
    spec = get_theme_spec(theme_id, themes_dir=themes_dir)
    merged = dict(THEME_TOKENS[spec["base"]])
    for k, v in (spec.get("tokens") or {}).items():
        if k in merged and v:
            merged[k] = v
    return merged


def _detect_image_base(img_path: Path) -> str:
    try:
        from PIL import Image

        with Image.open(img_path) as im:
            gray = im.convert("L").resize((64, 64))
            raw = gray.tobytes()
            avg = sum(raw) / max(1, len(raw))
            return "cosmos" if avg < 145 else "light"
    except Exception:  # noqa: BLE001
        return "cosmos"


def import_theme_pack(
    src_path: str | Path,
    *,
    name: str = "",
    base: str = "auto",
    themes_dir: Path | None = None,
) -> dict[str, Any]:
    """Import a background image, theme directory, or .zip theme pack into themes/<id>/."""
    src = Path(src_path)
    if not src.exists():
        raise FileNotFoundError(f"主题素材不存在: {src}")

    dest_root = Path(themes_dir) if themes_dir is not None else THEMES_DIR
    dest_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tmp_dir = Path(td)
        bg_src: Path | None = None
        src_folder: Path | None = None
        meta: dict[str, Any] = {}

        if src.is_file() and src.suffix.lower() in IMAGE_EXTS:
            bg_src = src
            raw_id = src.stem
        elif src.is_file() and src.suffix.lower() == ".zip":
            src_folder = _safe_extract_zip(src, tmp_dir / "unzipped")
            raw_id = src.stem
        elif src.is_dir():
            src_folder = src
            raw_id = src.name
        else:
            raise ValueError("仅支持上传背景图片 (.png/.jpg/.jpeg/.webp)、主题文件夹或 .zip 主题包")

        if src_folder is not None:
            manifest_src = src_folder / "theme.json"
            if manifest_src.is_file():
                try:
                    parsed = json.loads(manifest_src.read_text(encoding="utf-8"))
                except Exception as e:  # noqa: BLE001
                    raise ValueError(f"theme.json 解析失败: {e}") from e
                if not isinstance(parsed, dict):
                    raise ValueError("theme.json 必须是 JSON 对象")
                meta = parsed
            bg_src = _find_background_file(src_folder, str(meta.get("background") or ""))
            if not meta and bg_src is None:
                raise ValueError("所选目录或压缩包内既无 theme.json，也未找到背景图片")

        resolved_base = str(base or "auto").strip().lower()
        if resolved_base not in BUILTIN_THEMES:
            meta_base = str(meta.get("base") or "").strip().lower()
            if meta_base in BUILTIN_THEMES:
                resolved_base = meta_base
            elif bg_src is not None:
                resolved_base = _detect_image_base(bg_src)
            else:
                resolved_base = DEFAULT_THEME

        display_name = (name or str(meta.get("name") or "") or raw_id).strip()
        slug = _slugify_id(str(meta.get("id") or raw_id), fallback="custom_theme")
        if slug in BUILTIN_THEMES:
            slug = f"custom_{slug}"
        candidate = slug
        idx = 2
        while (dest_root / candidate).exists():
            candidate = f"{slug}_{idx}"
            idx += 1

        final_dir = dest_root / candidate
        final_dir.mkdir(parents=True, exist_ok=True)
        try:
            bg_filename = ""
            if bg_src is not None and bg_src.is_file():
                bg_filename = f"background{bg_src.suffix.lower()}"
                shutil.copy2(bg_src, final_dir / bg_filename)

            subtitle = str(
                meta.get("subtitle")
                or f"自定义背景 · {'深空玻璃' if resolved_base == 'cosmos' else '经典浅色'}卡片"
            )
            alpha = meta.get("overlay_alpha")
            if alpha is None:
                alpha = 0.34 if resolved_base == "cosmos" else 0.52

            out_meta: dict[str, Any] = {
                "id": candidate,
                "name": display_name,
                "subtitle": subtitle,
                "base": resolved_base,
                "overlay_alpha": float(alpha),
            }
            if bg_filename:
                out_meta["background"] = bg_filename
            if isinstance(meta.get("tokens"), dict) and meta["tokens"]:
                out_meta["tokens"] = {str(k): str(v) for k, v in meta["tokens"].items()}

            (final_dir / "theme.json").write_text(
                json.dumps(out_meta, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            spec = _read_custom_theme(final_dir)
            if spec is None:
                raise ValueError("写入自定义主题配置失败")
            return spec
        except Exception:
            shutil.rmtree(final_dir, ignore_errors=True)
            raise


def delete_custom_theme(theme_id: str, themes_dir: Path | None = None) -> bool:
    """Delete a user-installed custom theme directory; built-in themes cannot be removed."""
    tid = str(theme_id or "").strip()
    if not tid or tid.lower() in BUILTIN_THEMES or "/" in tid or "\\" in tid or ".." in tid:
        return False
    base_dir = Path(themes_dir) if themes_dir is not None else THEMES_DIR
    target = (base_dir / tid).resolve()
    if not target.is_dir() or not target.is_relative_to(base_dir.resolve()):
        return False
    shutil.rmtree(target)
    return True


def build_qss(theme_id: str = DEFAULT_THEME, themes_dir: Path | None = None) -> str:
    tid = normalize_theme(theme_id, themes_dir=themes_dir)
    is_dark = is_dark_theme(tid, themes_dir=themes_dir)
    t = get_theme_tokens(tid, themes_dir=themes_dir)
    nav_checked_text = "#FFFFFF" if is_dark else "#2563EB"
    nav_checked_border = "1px solid rgba(255, 255, 255, 0.22)" if is_dark else "none"
    tab_selected_text = "#FFFFFF" if is_dark else "#2563EB"
    popup_sel_text = "#FFFFFF" if is_dark else "#1E40AF"
    disabled_bg = "rgba(255, 255, 255, 0.05)" if is_dark else "#F8FAFC"
    disabled_fg = "rgba(226, 212, 240, 0.42)" if is_dark else "#94A3B8"
    primary_disabled = "rgba(216, 132, 232, 0.25)" if is_dark else "#94A3B8"
    splitter_bg = "rgba(216, 132, 232, 0.14)" if is_dark else "#E2E8F0"
    active_theme_border = "#EC4899" if is_dark else "#3B5BFF"
    active_theme_bg = "rgba(217, 26, 140, 0.18)" if is_dark else "#EEF2FF"

    return f"""
QMainWindow, QDialog, QMessageBox {{
    background-color: {t["window_bg"]};
    color: {t["text_primary"]};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QLabel, QCheckBox, QRadioButton, QGroupBox {{
    background: transparent;
    color: {t["text_primary"]};
}}

QWidget#TransparentHost {{
    background: transparent;
}}

QScrollArea {{
    background: transparent;
    border: none;
}}

QWidget#Sidebar {{
    background-color: {t["sidebar_bg"]};
    border-right: 1px solid {t["sidebar_border"]};
}}

QLabel#AvatarFrame {{
    background-color: {t["nested_bg"]};
    border: 1px solid {t["card_border"]};
    border-radius: 14px;
}}

QLabel#BrandTitle {{
    font-size: 18px;
    font-weight: 800;
    letter-spacing: 1px;
    color: {t["text_primary"]};
}}

QLabel#BrandSub {{
    font-size: 11.5px;
    color: {t["text_muted"]};
}}

QLabel#PageTitle {{
    font-size: 17px;
    font-weight: 700;
    color: {t["text_primary"]};
}}

QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 700;
    color: {t["text_primary"]};
}}

QLabel#MutedLabel {{
    font-size: 12px;
    color: {t["text_muted"]};
}}

QLabel#BodyLabel {{
    font-size: 12.5px;
    color: {t["text_secondary"]};
}}

QLabel#AccentLabel {{
    font-size: 12.5px;
    font-weight: 600;
    color: {t["accent_cyan"]};
}}

QLabel#PomoClock {{
    font-family: "Cascadia Mono", "Consolas", "Segoe UI", monospace;
    font-size: 48px;
    font-weight: 800;
    letter-spacing: 3px;
    color: {t["text_primary"]};
    background-color: {t["clock_bg"]};
    border: 1px solid {t["card_border"]};
    border-radius: 14px;
    padding: 18px 14px;
}}

QLabel[state="ok"] {{
    color: {t["state_ok"]};
    font-weight: 600;
}}

QLabel[state="warn"] {{
    color: {t["state_warn"]};
    font-weight: 600;
}}

QLabel[state="info"] {{
    color: {t["state_info"]};
    font-weight: 600;
}}

QLabel[state="muted"] {{
    color: {t["state_muted"]};
    font-size: 12px;
}}

QLabel#StatusBadge {{
    background-color: {t["badge_bg"]};
    color: {t["badge_text"]};
    border: 1px solid {t["badge_border"]};
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}

QLabel#StatusBadge[busy="true"] {{
    background-color: {t["busy_bg"]};
    color: {t["busy_text"]};
    border-color: {t["busy_border"]};
}}

QLabel#StatsBanner {{
    padding: 8px 12px;
    background-color: {t["badge_bg"]};
    color: {t["badge_text"]};
    border: 1px solid {t["badge_border"]};
    border-radius: 10px;
    font-weight: 600;
}}

QLabel#ProgressBanner {{
    background-color: {t["busy_bg"]};
    color: {t["busy_text"]};
    border: 1px solid {t["busy_border"]};
    border-radius: 10px;
    padding: 7px 12px;
    font-weight: 600;
}}

QLabel#PreviewBox {{
    color: {t["text_secondary"]};
    padding: 10px;
    background-color: {t["nested_bg"]};
    border: 1px solid {t["nested_border"]};
    border-radius: 10px;
}}

QLabel#SkinPreview {{
    background-color: {t["nested_bg"]};
    border: 1px solid {t["nested_border"]};
    border-radius: 12px;
}}

QPushButton#NavButton {{
    text-align: left;
    padding: 10px 14px;
    border: 1px solid transparent;
    border-radius: 10px;
    background-color: transparent;
    color: {t["text_secondary"]};
    font-size: 13.5px;
    font-weight: 500;
}}

QPushButton#NavButton:hover {{
    background-color: {t["nav_hover_bg"]};
    color: {t["text_primary"]};
}}

QPushButton#NavButton:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {t["nav_checked_start"]}, stop:1 {t["nav_checked_end"]});
    color: {nav_checked_text};
    border: {nav_checked_border};
    font-weight: 700;
}}

QFrame#Card, QWidget#Card {{
    background-color: {t["card_bg"]};
    border: 1px solid {t["card_border"]};
    border-radius: 14px;
}}

QFrame#NestedCard {{
    background-color: {t["nested_bg"]};
    border: 1px solid {t["nested_border"]};
    border-radius: 10px;
}}

QFrame#ThemeCard {{
    background-color: {t["card_bg"]};
    border: 1px solid {t["card_border"]};
    border-radius: 14px;
}}

QFrame#ThemeCard[active="true"] {{
    background-color: {active_theme_bg};
    border: 2px solid {active_theme_border};
}}

QPushButton {{
    background-color: {t["btn_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["btn_border"]};
    border-radius: 9px;
    padding: 6px 12px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {t["btn_hover_bg"]};
    border-color: {t["btn_hover_border"]};
}}

QPushButton:pressed {{
    background-color: {t["glass_hover"]};
}}

QPushButton:disabled {{
    color: {disabled_fg};
    background-color: {disabled_bg};
    border-color: transparent;
}}

QPushButton#PrimaryBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {t["primary_grad_start"]}, stop:1 {t["primary_grad_end"]});
    color: #FFFFFF;
    border: none;
    font-weight: 600;
}}

QPushButton#PrimaryBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {t["primary_hover_start"]}, stop:1 {t["primary_hover_end"]});
}}

QPushButton#PrimaryBtn:disabled {{
    background: {primary_disabled};
    color: rgba(255, 255, 255, 0.65);
}}

QPushButton#CompactBtn {{
    padding: 5px 10px;
    font-size: 12.5px;
}}

QPushButton#ZoomResetBtn {{
    padding: 5px 10px;
    font-size: 12px;
    color: {t["text_secondary"]};
    background-color: {t["nested_bg"]};
}}

QPushButton#ChipBtn {{
    background-color: {t["chip_bg"]};
    color: {t["chip_text"]};
    border: 1px solid {t["chip_border"]};
    border-radius: 12px;
    padding: 4px 11px;
    font-size: 12px;
}}

QPushButton#ChipBtn:hover {{
    background-color: {t["chip_hover"]};
}}

QPushButton#AccentChipBtn {{
    background-color: {t["accent_chip_bg"]};
    color: {t["accent_chip_text"]};
    border: 1px solid {t["accent_chip_border"]};
    border-radius: 12px;
    padding: 4px 11px;
    font-size: 12px;
}}

QPushButton#AccentChipBtn:hover {{
    background-color: {t["accent_chip_hover"]};
}}

QPushButton#AttachmentChip {{
    background-color: {t["nested_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["nested_border"]};
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 11.5px;
}}

QPushButton#AttachmentChip:hover {{
    background-color: {t["busy_bg"]};
    border-color: {t["accent_magenta"]};
    color: {t["text_primary"]};
}}

QPushButton#SectionToggleBtn {{
    text-align: left;
    font-weight: 700;
    font-size: 13px;
    color: {t["text_primary"]};
    border: none;
    padding: 2px 0;
    background: transparent;
}}

QPushButton#SectionToggleBtn:hover {{
    color: {t["accent_cyan"]};
    background: transparent;
}}

QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit {{
    background-color: {t["input_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["input_border"]};
    border-radius: 8px;
    padding: 5px 8px;
    selection-background-color: {t["accent_magenta"]};
    selection-color: #FFFFFF;
}}

QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateEdit:focus {{
    border-color: {t["input_focus"]};
}}

QComboBox QAbstractItemView {{
    background-color: {t["popup_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["card_border"]};
    selection-background-color: {t["popup_sel"]};
    selection-color: #FFFFFF;
    outline: none;
}}

QTextBrowser#ContentBrowser, QTextBrowser#ChatView {{
    background-color: {t["browser_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["card_border"]};
    border-radius: 12px;
    padding: 10px;
}}

QListWidget {{
    background-color: {t["browser_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["card_border"]};
    border-radius: 12px;
    padding: 5px;
    outline: none;
}}

QListWidget::item {{
    padding: 8px 10px;
    border-radius: 8px;
    margin: 2px 0;
    color: {t["text_secondary"]};
}}

QListWidget::item:selected {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {t["nav_checked_start"]}, stop:1 {t["nav_checked_end"]});
    color: {popup_sel_text};
    font-weight: 600;
}}

QListWidget::item:hover:!selected {{
    background-color: {t["nav_hover_bg"]};
    color: {t["text_primary"]};
}}

QTabWidget::pane {{
    border: 1px solid {t["card_border"]};
    border-radius: 12px;
    background-color: {t["card_bg"]};
    padding: 8px;
}}

QTabBar::tab {{
    background-color: {t["tab_bg"]};
    color: {t["text_muted"]};
    padding: 7px 16px;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    margin-right: 4px;
    font-weight: 600;
}}

QTabBar::tab:selected {{
    background-color: {t["tab_selected_bg"]};
    color: {tab_selected_text};
}}

QTabBar::tab:hover:!selected {{
    color: {t["text_primary"]};
}}

QCheckBox {{
    spacing: 8px;
}}

QSplitter::handle {{
    background-color: {splitter_bg};
    border-radius: 3px;
}}

QMenu {{
    background-color: {t["menu_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["menu_border"]};
    border-radius: 10px;
    padding: 5px;
}}

QMenu::item {{
    padding: 6px 24px 6px 12px;
    border-radius: 6px;
}}

QMenu::item:selected {{
    background-color: {t["menu_hover"]};
    color: {t["text_primary"]};
}}

QMenu::separator {{
    height: 1px;
    background: {t["card_border"]};
    margin: 4px 8px;
}}

QToolTip {{
    background-color: {t["popup_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["card_border"]};
    border-radius: 6px;
    padding: 4px 8px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 4px 0;
}}

QScrollBar::handle:vertical {{
    background: {t["scrollbar_thumb"]};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t["scrollbar_hover"]};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}
"""


APP_QSS = build_qss(DEFAULT_THEME)


def build_palette(theme_id: str = DEFAULT_THEME, themes_dir: Path | None = None) -> QPalette:
    """Build a matching QPalette so native indicators (checkboxes, spin/combo arrows) stay crisp."""
    is_dark = is_dark_theme(theme_id, themes_dir=themes_dir)
    pal = QPalette()
    if is_dark:
        pal.setColor(QPalette.Window, QColor("#140732"))
        pal.setColor(QPalette.WindowText, QColor("#F8FAFC"))
        pal.setColor(QPalette.Base, QColor("#150832"))
        pal.setColor(QPalette.AlternateBase, QColor("#1F0D40"))
        pal.setColor(QPalette.ToolTipBase, QColor("#1D0B40"))
        pal.setColor(QPalette.ToolTipText, QColor("#F8FAFC"))
        pal.setColor(QPalette.Text, QColor("#F8FAFC"))
        pal.setColor(QPalette.Button, QColor("#2C1256"))
        pal.setColor(QPalette.ButtonText, QColor("#F8FAFC"))
        pal.setColor(QPalette.BrightText, QColor("#FFFFFF"))
        pal.setColor(QPalette.Highlight, QColor("#D91A8C"))
        pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
        pal.setColor(QPalette.Light, QColor("#7E4AB8"))
        pal.setColor(QPalette.Midlight, QColor("#5B3491"))
        pal.setColor(QPalette.Mid, QColor("#4A2678"))
        pal.setColor(QPalette.Dark, QColor("#1E0B42"))
    else:
        pal.setColor(QPalette.Window, QColor("#F4F6FB"))
        pal.setColor(QPalette.WindowText, QColor("#0F172A"))
        pal.setColor(QPalette.Base, QColor("#FFFFFF"))
        pal.setColor(QPalette.AlternateBase, QColor("#F8FAFC"))
        pal.setColor(QPalette.Text, QColor("#0F172A"))
        pal.setColor(QPalette.Button, QColor("#FFFFFF"))
        pal.setColor(QPalette.ButtonText, QColor("#1E293B"))
        pal.setColor(QPalette.Highlight, QColor("#3B5BFF"))
        pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    return pal


def apply_window_titlebar_theme(widget: QWidget, theme_id: str, themes_dir: Path | None = None) -> None:
    """Apply Windows DWM titlebar coloring so the native frame blends into the active theme."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
    except Exception:  # noqa: BLE001
        return
    if not hwnd:
        return
    is_dark = is_dark_theme(theme_id, themes_dir=themes_dir)
    try:
        dwm = ctypes.windll.dwmapi
        dark_val = ctypes.c_int(1 if is_dark else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        # DWM COLORREF is 0x00BBGGRR; 0xFFFFFFFF restores system default
        cap_color = 0x00320714
        if is_dark:
            win_bg = get_theme_tokens(theme_id, themes_dir=themes_dir).get("window_bg", "")
            qc = QColor(win_bg)
            if qc.isValid():
                cap_color = (qc.blue() << 16) | (qc.green() << 8) | qc.red()
        caption = ctypes.c_uint32(cap_color if is_dark else 0xFFFFFFFF)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        text = ctypes.c_uint32(0x00FCFAF8 if is_dark else 0xFFFFFFFF)
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), ctypes.sizeof(text))
    except Exception:  # noqa: BLE001
        pass


def _paint_cosmos_scene(p: QPainter, w: float, h: float, *, subtle: bool = True) -> None:
    """Paint the cosmic indigo-to-magenta atmosphere, soft halo, minimalist skyline, and horizon grid."""
    # 1. Sky gradient (deep indigo -> cosmic violet -> glowing magenta)
    sky = QLinearGradient(0, 0, w * 0.25, h)
    sky.setColorAt(0.0, QColor("#120630"))
    sky.setColorAt(0.45, QColor("#2D0B54"))
    sky.setColorAt(0.80, QColor("#6C0C62"))
    sky.setColorAt(1.0, QColor("#9C116D"))
    p.fillRect(QRectF(0, 0, w, h), sky)

    # Subtle radial glow behind skyline
    orb_x, orb_y = w * 0.34, h * 0.56
    glow = QRadialGradient(orb_x, orb_y, max(w, h) * 0.42)
    glow.setColorAt(0.0, QColor(244, 114, 182, 72 if subtle else 105))
    glow.setColorAt(0.35, QColor(192, 38, 211, 34 if subtle else 52))
    glow.setColorAt(1.0, QColor(18, 6, 48, 0))
    p.fillRect(QRectF(0, 0, w, h), glow)

    # 2. Concentric orb rings & small luminous moon
    p.setPen(Qt.NoPen)
    ring_alpha = 18 if subtle else 30
    for r in (h * 0.14, h * 0.22, h * 0.31):
        p.setBrush(QColor(244, 114, 182, ring_alpha))
        p.drawEllipse(QPointF(orb_x, orb_y), r, r)
    p.setBrush(QColor(255, 244, 252, 165 if subtle else 235))
    p.drawEllipse(QPointF(orb_x, orb_y), max(10.0, h * 0.026), max(10.0, h * 0.026))

    # 3. Ringed planet silhouette on right-back
    px, py = w * 0.72, h * 0.54
    pr = max(24.0, h * 0.08)
    p.setBrush(QColor(46, 12, 72, 110 if subtle else 145))
    p.drawEllipse(QPointF(px, py), pr, pr)
    p.save()
    p.translate(px, py)
    p.rotate(-22)
    p.setPen(QPen(QColor(236, 72, 153, 55 if subtle else 85), 5.0))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(-pr * 1.9, -pr * 0.35, pr * 3.8, pr * 0.70))
    p.restore()

    # 4. Sparse crisp stars
    star_pts = (
        (0.11, 0.10, 1.3), (0.24, 0.17, 1.0), (0.37, 0.08, 1.5), (0.48, 0.22, 1.1),
        (0.58, 0.12, 1.2), (0.69, 0.18, 1.6), (0.81, 0.09, 1.2), (0.91, 0.24, 1.4),
        (0.16, 0.31, 1.1), (0.29, 0.27, 1.4), (0.44, 0.34, 1.0), (0.63, 0.29, 1.3),
        (0.76, 0.36, 1.0), (0.87, 0.39, 1.2), (0.07, 0.44, 1.1), (0.53, 0.42, 1.4),
    )
    p.setPen(Qt.NoPen)
    for sx, sy, sr in star_pts:
        p.setBrush(QColor(248, 250, 252, 120 if subtle else 185))
        p.drawEllipse(QPointF(w * sx, h * sy), sr, sr)

    # 5. Low-contrast minimalist geometric skyline in lower 30%
    horizon_y = h * 0.84
    buildings = (
        (0.18, 0.045, 0.14, "flat"),
        (0.24, 0.055, 0.22, "flat"),
        (0.31, 0.052, 0.26, "slope_l"),
        (0.38, 0.042, 0.31, "spire"),
        (0.45, 0.062, 0.23, "flat"),
        (0.53, 0.056, 0.30, "step"),
        (0.60, 0.050, 0.24, "flat"),
        (0.67, 0.058, 0.27, "slope_r"),
        (0.76, 0.048, 0.19, "tower"),
        (0.84, 0.042, 0.13, "flat"),
    )
    b_fill = QColor(14, 5, 38, 165 if subtle else 210)
    trim_pen = QPen(QColor(56, 189, 248, 120 if subtle else 190), 1.6)
    win_blue = QColor(56, 189, 248, 130 if subtle else 200)
    win_pink = QColor(236, 72, 153, 125 if subtle else 195)

    for bx_r, bw_r, bh_r, kind in buildings:
        bx = w * bx_r
        bw = max(14.0, w * bw_r)
        bh = h * bh_r
        by = horizon_y - bh
        path = QPainterPath()
        if kind == "slope_l":
            path.moveTo(bx, by + bh * 0.14)
            path.lineTo(bx + bw, by)
            path.lineTo(bx + bw, horizon_y)
            path.lineTo(bx, horizon_y)
            path.closeSubpath()
        elif kind == "slope_r":
            path.moveTo(bx, by)
            path.lineTo(bx + bw, by + bh * 0.14)
            path.lineTo(bx + bw, horizon_y)
            path.lineTo(bx, horizon_y)
            path.closeSubpath()
        elif kind == "spire":
            path.moveTo(bx + bw * 0.5, by)
            path.lineTo(bx + bw, horizon_y)
            path.lineTo(bx, horizon_y)
            path.closeSubpath()
        else:
            path.addRect(QRectF(bx, by, bw, bh))
        p.setPen(Qt.NoPen)
        p.setBrush(b_fill)
        p.drawPath(path)

        # Roof cyan edge highlight
        p.setPen(trim_pen)
        if kind == "slope_l":
            p.drawLine(QPointF(bx, by + bh * 0.14), QPointF(bx + bw, by))
        elif kind == "slope_r":
            p.drawLine(QPointF(bx, by), QPointF(bx + bw, by + bh * 0.14))
        elif kind == "spire":
            p.drawLine(QPointF(bx + bw * 0.5, by - h * 0.04), QPointF(bx + bw * 0.5, by + bh * 0.2))
        else:
            p.drawLine(QPointF(bx, by), QPointF(bx + bw, by))
            if kind == "tower":
                p.drawEllipse(QPointF(bx + bw * 0.5, by + bh * 0.18), bw * 0.36, bw * 0.36)

        # Minimal window slits
        if kind not in ("spire", "tower"):
            p.setPen(Qt.NoPen)
            rows = max(3, int(bh // 18))
            for r_i in range(1, rows):
                wy = by + bh * 0.18 + r_i * ((bh * 0.72) / rows)
                if wy >= horizon_y - 6:
                    break
                p.setBrush(win_blue if (r_i + int(bx_r * 100)) % 3 else win_pink)
                p.drawRect(QRectF(bx + bw * 0.22, wy, max(4.0, bw * 0.18), 2.0))
                if (r_i % 2) == 0:
                    p.setBrush(win_pink if r_i % 4 == 0 else win_blue)
                    p.drawRect(QRectF(bx + bw * 0.56, wy, max(4.0, bw * 0.18), 2.0))

    # 6. Bottom horizon mist + subtle perspective grid
    mist = QLinearGradient(0, horizon_y - h * 0.08, 0, h)
    mist.setColorAt(0.0, QColor(156, 17, 109, 0))
    mist.setColorAt(0.45, QColor(156, 17, 109, 100 if subtle else 140))
    mist.setColorAt(1.0, QColor(180, 20, 126, 170 if subtle else 210))
    p.fillRect(QRectF(0, horizon_y - h * 0.08, w, h - horizon_y + h * 0.08), mist)

    grid_pen = QPen(QColor(244, 114, 182, 42 if subtle else 70), 1.0)
    p.setPen(grid_pen)
    vp_x, vp_y = w * 0.5, horizon_y - h * 0.06
    for i in range(-8, 9):
        p.drawLine(QPointF(vp_x + i * (w * 0.045), horizon_y), QPointF(vp_x + i * (w * 0.14), h))
    for frac in (0.0, 0.25, 0.55, 0.85):
        gy = horizon_y + (h - horizon_y) * frac
        p.drawLine(QPointF(0, gy), QPointF(w, gy))


def _draw_cover_image(p: QPainter, img_path: Path, w: float, h: float, *, overlay_alpha: float, is_dark: bool) -> bool:
    pm = QPixmap(str(img_path))
    if pm.isNull():
        return False
    iw, ih = float(pm.width()), float(pm.height())
    if iw <= 0 or ih <= 0:
        return False
    scale = max(w / iw, h / ih)
    tw, th = iw * scale, ih * scale
    dx = (w - tw) * 0.5
    dy = (h - th) * 0.5
    p.drawPixmap(QRectF(dx, dy, tw, th), pm, QRectF(0, 0, iw, ih))
    alpha_int = max(0, min(230, int(round(overlay_alpha * 255))))
    if alpha_int > 0:
        tint = QColor(16, 6, 40, alpha_int) if is_dark else QColor(244, 246, 251, alpha_int)
        p.fillRect(QRectF(0, 0, w, h), tint)
    return True


def render_theme_swatch(theme_id: str, width: int = 220, height: int = 92, themes_dir: Path | None = None) -> QPixmap:
    """Render a crisp preview thumbnail for the theme selection cards."""
    spec = get_theme_spec(theme_id, themes_dir=themes_dir)
    tid = spec["id"]
    is_dark = spec["base"] == "cosmos"
    pm = QPixmap(width * 2, height * 2)
    pm.setDevicePixelRatio(2.0)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    bg_path = spec.get("background_path")
    drawn = bool(
        bg_path
        and _draw_cover_image(
            p,
            bg_path,
            float(width),
            float(height),
            overlay_alpha=float(spec.get("overlay_alpha", 0.25)) * 0.7,
            is_dark=is_dark,
        )
    )
    if not drawn and tid == "cosmos":
        _paint_cosmos_scene(p, float(width), float(height), subtle=False)
    elif not drawn:
        t = get_theme_tokens(tid, themes_dir=themes_dir)
        p.fillRect(QRectF(0, 0, width, height), QColor(t["window_bg"]))

    t = get_theme_tokens(tid, themes_dir=themes_dir)
    if is_dark:
        p.setPen(QPen(QColor(216, 132, 232, 110), 1.0))
        p.setBrush(QColor(30, 12, 62, 165))
        p.drawRoundedRect(QRectF(12, 14, 54, height - 28), 6, 6)
        p.setBrush(QColor(t["primary_grad_start"]))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(18, 22, 42, 12), 4, 4)
        p.setBrush(QColor(30, 12, 62, 165))
        p.setPen(QPen(QColor(t["accent_cyan"]), 1.0))
        p.drawRoundedRect(QRectF(74, 14, width - 86, height - 28), 6, 6)
    else:
        p.setPen(QPen(QColor("#E2E8F0"), 1.0))
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawRoundedRect(QRectF(12, 14, 54, height - 28), 6, 6)
        p.drawRoundedRect(QRectF(74, 14, width - 86, height - 28), 6, 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["primary_grad_start"]))
        p.drawRoundedRect(QRectF(18, 22, 42, 12), 4, 4)
    p.end()
    return pm


class CosmosBackdrop(QWidget):
    """Main window background canvas that renders the active theme backdrop smoothly."""

    def __init__(self, theme_id: str = DEFAULT_THEME, parent: QWidget | None = None):
        super().__init__(parent)
        self._theme_id = normalize_theme(theme_id)
        self._cache_key: tuple[str, int, int, float, int] | None = None
        self._cache_pm: QPixmap | None = None
        self.setAttribute(Qt.WA_StyledBackground, False)

    @property
    def theme_id(self) -> str:
        return self._theme_id

    def set_theme(self, theme_id: str) -> None:
        tid = normalize_theme(theme_id)
        if tid == self._theme_id:
            self._cache_key = None
            self._cache_pm = None
            self.update()
            return
        self._theme_id = tid
        self._cache_key = None
        self._cache_pm = None
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        spec = get_theme_spec(self._theme_id)
        bg_path: Path | None = spec.get("background_path")
        mtime_ns = bg_path.stat().st_mtime_ns if (bg_path and bg_path.is_file()) else 0
        dpr = float(self.devicePixelRatioF() or 1.0)
        key = (spec["id"], w, h, round(dpr, 2), mtime_ns)
        if self._cache_key != key or self._cache_pm is None:
            pm = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
            pm.setDevicePixelRatio(dpr)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            drawn = bool(
                bg_path
                and _draw_cover_image(
                    p,
                    bg_path,
                    float(w),
                    float(h),
                    overlay_alpha=float(spec.get("overlay_alpha", 0.36)),
                    is_dark=(spec["base"] == "cosmos"),
                )
            )
            if not drawn:
                if spec["id"] == "cosmos":
                    _paint_cosmos_scene(p, float(w), float(h), subtle=True)
                else:
                    t = get_theme_tokens(spec["id"])
                    p.fillRect(QRectF(0, 0, w, h), QColor(t["window_bg"]))
            p.end()
            self._cache_key = key
            self._cache_pm = pm

        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._cache_pm)
        painter.end()


def _render_periodic_qt_html(
    report: dict,
    *,
    name: str = "MOSS",
    user: str = "B0SS",
    theme_id: str = DEFAULT_THEME,
) -> str:
    t = get_theme_tokens(theme_id)
    esc = html.escape
    parts: list[str] = [
        f"<html><body style=\"font-family:'Microsoft YaHei UI','Segoe UI'; color:{t['html_text']}; "
        "font-size:13.5px; line-height:1.68; margin:6px 10px;\">"
    ]
    title = esc(str(report.get("title") or report.get("period_label") or "周期趋势复盘"))
    label = esc(str(report.get("period_label") or ""))
    days = int(report.get("days_covered") or 0)
    parts.append(
        f"<h2 style='color:{t['html_heading']}; font-size:18px; margin:4px 0 2px;'>{title}</h2>"
        f"<div style='color:{t['html_sub']}; font-size:12px; margin-bottom:12px;'>{label} · 汇总 {days} 天日报 · 为 {esc(user)} 整理</div>"
    )
    overview = esc(str(report.get("overview") or ""))
    comment = esc(str(report.get("moss_comment") or ""))
    parts.append(
        f"<div style='background:{t['html_overview_bg']}; border:1px solid {t['html_overview_border']}; padding:12px 16px; "
        f"border-radius:10px; margin-bottom:14px;'><b>本期速览</b>　{overview}"
        + (
            f"<div style='margin-top:8px; padding-top:8px; border-top:1px dashed {t['html_quote_border']}; color:{t['html_quote_text']};'>"
            f"<b>{esc(name)}</b>：{comment}</div>"
            if comment
            else ""
        )
        + "</div>"
    )
    trends = report.get("trends") or []
    if trends:
        parts.append(f"<h2 style='color:{t['html_heading']}; font-size:15.5px; margin:14px 0 8px;'>核心趋势脉络</h2>")
        for idx, tr in enumerate(trends, start=1):
            evs = "".join(f"<li style='margin:2px 0;'>{esc(str(ev))}</li>" for ev in (tr.get("key_events") or []))
            parts.append(
                "<table width='100%' cellspacing='0' cellpadding='10' "
                f"style='background:{t['html_card_bg']}; border:1px solid {t['html_card_border']}; border-radius:10px; margin-bottom:10px;'><tr><td>"
                f"<div style='font-size:14.5px; font-weight:700; color:{t['html_link']}; margin-bottom:4px;'>{idx}. {esc(str(tr.get('theme') or ''))}</div>"
                f"<div style='color:{t['html_text']};'>{esc(str(tr.get('summary') or ''))}</div>"
                + (f"<ul style='margin:6px 0 0 18px; padding:0; color:{t['html_sub']};'>{evs}</ul>" if evs else "")
                + "</td></tr></table>"
            )
    for sec_title, items in (
        ("重点模型与开源盘点", report.get("top_models_oss") or []),
        ("行业与算力风向", report.get("industry_shifts") or []),
    ):
        if not items:
            continue
        lis = "".join(f"<li style='margin:4px 0;'>{esc(str(x))}</li>" for x in items)
        parts.append(
            f"<h2 style='color:{t['html_heading']}; font-size:15.5px; margin:14px 0 6px;'>{sec_title}</h2>"
            "<table width='100%' cellspacing='0' cellpadding='8' "
            f"style='background:{t['html_card_bg']}; border:1px solid {t['html_card_border']}; border-radius:10px; margin-bottom:10px;'>"
            f"<tr><td><ul style='margin:0 0 0 18px; padding:0;'>{lis}</ul></td></tr></table>"
        )
    if report.get("outlook"):
        parts.append(
            f"<h2 style='color:{t['html_heading']}; font-size:15.5px; margin:14px 0 6px;'>下阶段展望</h2>"
            "<table width='100%' cellspacing='0' cellpadding='10' "
            f"style='background:{t['html_card_bg']}; border:1px solid {t['html_card_border']}; border-radius:10px;'>"
            f"<tr><td>{esc(str(report['outlook']))}</td></tr></table>"
        )
    parts.append("</body></html>")
    return "".join(parts)


def render_qt_html(
    digest: dict,
    *,
    name: str = "MOSS",
    user: str = "B0SS",
    bookmarked_ids: set[str] | None = None,
    theme_id: str = DEFAULT_THEME,
) -> str:
    """Render a daily or periodic digest dict into theme-aware QTextBrowser HTML."""
    if digest.get("kind") in ("weekly", "monthly", "custom"):
        return _render_periodic_qt_html(digest, name=name, user=user, theme_id=theme_id)

    t = get_theme_tokens(theme_id)
    esc = html.escape
    day = esc(str(digest.get("date") or ""))
    err = digest.get("error")
    overview = digest.get("overview") or ""
    moss_comment = digest.get("moss_comment") or ""
    top = digest.get("top") or []
    sections = digest.get("sections") or []
    stats = digest.get("stats") or {}

    def _fav_link(e: dict) -> str:
        if bookmarked_ids is None:
            return ""
        eid = esc(str(e.get("id") or ""))
        if not eid:
            return ""
        saved = eid in bookmarked_ids
        lbl = "★ 已收藏" if saved else "☆ 收藏"
        col = t["html_fav_saved"] if saved else t["html_fav_idle"]
        return f"&nbsp;&nbsp;<a href='moss://bookmark/{eid}' style='color:{col}; text-decoration:none; font-size:12px;'>{lbl}</a>"

    def _interest_tag(e: dict) -> str:
        if not e.get("interests"):
            return ""
        return (
            f"<span style='background:{t['html_star_bg']}; color:{t['html_star_text']}; "
            "padding:1px 6px;'>★ 关注</span>&nbsp;"
        )

    parts: list[str] = [
        f"<html><body style=\"font-family:'Microsoft YaHei UI','Segoe UI'; color:{t['html_text']}; "
        "font-size:13.5px; line-height:1.68; margin:6px 10px;\">"
    ]

    if err:
        parts.append(
            f"<div style='background:{t['busy_bg']}; border:1px solid {t['accent_magenta']}; color:{t['state_warn']}; "
            f"padding:10px 14px; border-radius:8px; margin-bottom:12px;'>{esc(str(err))}</div>"
        )

    if overview:
        comment_html = (
            f"<div style='margin-top:8px; padding-top:8px; border-top:1px dashed {t['html_quote_border']}; color:{t['html_quote_text']};'>"
            f"<b>{esc(name)}</b>：{esc(moss_comment)}</div>"
            if moss_comment
            else ""
        )
        parts.append(
            f"<div style='background:{t['html_overview_bg']}; border:1px solid {t['html_overview_border']}; padding:12px 16px; "
            f"border-radius:10px; margin-bottom:14px;'><b>今日速览</b>　{esc(overview)}{comment_html}</div>"
        )

    if top:
        parts.append(f"<h2 style='color:{t['html_heading']}; font-size:16px; margin:14px 0 8px;'>今日头条 Top{len(top)}</h2>")
        for idx, e in enumerate(top, start=1):
            title = esc(str(e.get("title_zh") or e.get("title") or ""))
            url = esc(str(e.get("url") or ""))
            sec_name = esc(str(e.get("section_name") or ""))
            src = esc(str(e.get("source") or ""))
            sig = esc(str(e.get("signals") or ""))
            meta = f"{src}" + (f" · {sig}" if sig else "")
            body = esc(str(e.get("analysis") or e.get("summary_zh") or ""))
            parts.append(
                "<table width='100%' cellspacing='0' cellpadding='10' "
                f"style='background:{t['html_card_bg']}; border:1px solid {t['html_card_border']}; border-radius:10px; margin-bottom:10px;'>"
                "<tr>"
                f"<td width='34' valign='top' align='center' style='font-size:20px; font-weight:800; color:{t['html_rank']};'>{idx}</td>"
                "<td>"
                f"<div style='font-size:14.5px; font-weight:700; margin-bottom:3px;'>"
                f"<a href='{url}' style='color:{t['html_link']}; text-decoration:none;'>{title}</a>{_fav_link(e)}</div>"
                f"<div style='font-size:12px; color:{t['html_sub']}; margin-bottom:5px;'>"
                f"<span style='background:{t['html_tag_bg']}; color:{t['html_tag_text']}; padding:1px 6px;'>{sec_name}</span>　{_interest_tag(e)}{meta}</div>"
                f"<div style='color:{t['html_text']};'>{body}</div>"
                "</td></tr></table>"
            )

    for sec in sections:
        entries = sec.get("entries") or []
        if not entries:
            continue
        sec_title = esc(str(sec.get("name") or ""))
        parts.append(f"<h2 style='color:{t['html_heading']}; font-size:15.5px; margin:18px 0 6px;'>{sec_title}</h2>")
        parts.append(
            "<table width='100%' cellspacing='0' cellpadding='8' "
            f"style='background:{t['html_card_bg']}; border:1px solid {t['html_card_border']}; border-radius:10px; margin-bottom:10px;'><tr><td>"
        )
        for i, e in enumerate(entries):
            title = esc(str(e.get("title_zh") or e.get("title") or ""))
            url = esc(str(e.get("url") or ""))
            src = esc(str(e.get("source") or ""))
            sig = esc(str(e.get("signals") or ""))
            meta = f"{src}" + (f" · {sig}" if sig else "")
            summary = esc(str(e.get("summary_zh") or ""))
            border = f"border-bottom:1px solid {t['html_divider']};" if i < len(entries) - 1 else ""
            parts.append(
                f"<div style='padding:6px 2px; {border}'>"
                f"<a href='{url}' style='color:{t['html_link']}; font-weight:600; text-decoration:none;'>{title}</a>"
                f"　{_interest_tag(e)}<span style='color:{t['html_sub']}; font-size:12px;'>{meta}</span>{_fav_link(e)}"
                + (f"<div style='color:{t['html_text']}; margin-top:2px;'>{summary}</div>" if summary else "")
                + "</div>"
            )
        parts.append("</td></tr></table>")

    parts.append(
        f"<div style='color:{t['html_sub']}; font-size:11.5px; text-align:center; margin-top:18px;'>"
        f"{day} · 为 {esc(user)} 整理 · 抓取 {stats.get('fetched', 0)} → 去重 {stats.get('deduped', 0)} → "
        f"入选 {stats.get('selected', 0)} 条 · 信息源 {stats.get('sources_ok', 0)}/{stats.get('sources_total', 0)} 正常 · "
        f"模型 {esc(str(digest.get('model') or '无'))}"
        "</div></body></html>"
    )
    return "".join(parts)
