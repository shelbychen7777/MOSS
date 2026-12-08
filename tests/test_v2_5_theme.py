"""Tests for Cosmos Neon & Classic Light dual-theme system, vector icons, and live switching."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.app.bubble import SpeechBubble
from moss.app.controller import MossController
from moss.app.icons import get_icon
from moss.app.skin import load_skin
from moss.app.theme import (
    DEFAULT_THEME,
    VALID_THEMES,
    build_qss,
    get_theme_id,
    get_theme_tokens,
    normalize_theme,
    render_qt_html,
    render_theme_swatch,
)
from moss.config import Config, load_config, reload_config, save_config


class TestDualThemeSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_tokens_qss_icons_and_html(self) -> None:
        self.assertEqual(DEFAULT_THEME, "cosmos")
        self.assertEqual(normalize_theme("unknown"), "cosmos")
        self.assertEqual(normalize_theme("light"), "light")

        for tid in VALID_THEMES:
            t = get_theme_tokens(tid)
            self.assertIn("window_bg", t)
            qss = build_qss(tid)
            self.assertIn("QWidget#Sidebar", qss)
            self.assertIn("QLabel#PomoClock", qss)
            sw = render_theme_swatch(tid, 136, 58)
            self.assertFalse(sw.isNull())

        for icon_name in (
            "planet", "digest", "chat", "knowledge", "memory", "timer",
            "palette", "settings", "refresh", "chart", "volume", "stop",
            "globe", "file_text", "folder", "star", "star_filled", "plus",
            "edit", "trash", "save", "reset", "back", "chevron_left",
            "chevron_right", "external", "paperclip", "scissors", "search",
            "eye", "eye_off", "moon", "sun", "play", "pause", "send",
            "pin", "walk", "bell_off", "power", "sliders", "cpu", "rss",
            "upload", "download", "sparkle",
        ):
            ic = get_icon(icon_name, "#FFFFFF", 16)
            self.assertFalse(ic.isNull(), f"icon {icon_name} should not be null")

        sample_digest = {
            "date": "2026-12-01",
            "overview": "今日概览测试",
            "moss_comment": "MOSS 点评测试",
            "top": [
                {
                    "id": "e1",
                    "title_zh": "测试标题",
                    "url": "https://example.com",
                    "section_name": "模型发布",
                    "source": "arXiv",
                    "summary_zh": "摘要内容",
                    "interests": ["Agent"],
                }
            ],
            "sections": [],
            "stats": {"fetched": 10, "deduped": 8, "selected": 1, "sources_ok": 1, "sources_total": 1},
        }
        cosmos_html = render_qt_html(sample_digest, theme_id="cosmos")
        light_html = render_qt_html(sample_digest, theme_id="light")
        self.assertIn(get_theme_tokens("cosmos")["html_card_bg"], cosmos_html)
        self.assertIn(get_theme_tokens("light")["html_card_bg"], light_html)
        self.assertNotEqual(cosmos_html, light_html)

        bub = SpeechBubble(theme_id="cosmos")
        bub.set_theme("light")
        bub.set_theme("cosmos")
        bub.close()

    def test_live_theme_switch_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            tmp_cfg = root / "config.yaml"
            initial_cfg = Config(
                {
                    "persona": {"name": "MOSS", "user_title": "B0SS"},
                    "paths": {"data_dir": str(root / "data")},
                    "network": {"proxy": "", "timeout": 10},
                    "llm": {"provider": "gemini", "model": "gemini-3.8-flash", "api_key_env": "GEMINI_API_KEY"},
                    "pet": {"skin": "default", "scale": 1.0},
                    "hotkeys": {"enabled": False, "open_chat": "Alt+M", "snip_ask": "Alt+Shift+M"},
                    "schedule": {"auto_check_on_startup": False},
                    "reader": {"open_mode": "webview", "font_scale": 1.0},
                    "ui": {"theme": "cosmos"},
                }
            )
            save_config(initial_cfg, path=str(tmp_cfg))
            load_config.cache_clear()
            cfg = load_config(str(tmp_cfg))

            def _save_tmp(c: Config, path: str | None = None) -> None:
                save_config(c, path=path or str(tmp_cfg))

            def _reload_tmp(path: str | None = None) -> Config:
                return reload_config(path or str(tmp_cfg))

            def _cleanup(c: MossController) -> None:
                c.hotkeys.dispose()
                c.companion.dispose()
                c.audio_player.stop()
                c.snipper.close()
                c.main_win.force_close()
                c.bubble.close()
                c.pet.close()
                c.tray.hide()

            with (
                patch("moss.app.controller.save_config", side_effect=_save_tmp),
                patch("moss.app.controller.reload_config", side_effect=_reload_tmp),
                patch("moss.app.main_window.save_config", side_effect=_save_tmp),
                patch("moss.app.companion.save_config", side_effect=_save_tmp),
                patch("moss.app.article_viewer.save_config", side_effect=_save_tmp),
                patch("moss.app.controller.is_autostart_enabled", return_value=False),
                patch("moss.app.controller.set_autostart"),
                patch("moss.app.main_window.is_autostart_enabled", return_value=False),
                patch("moss.app.main_window.set_autostart"),
            ):
                ctrl = MossController(cfg, startup_check=False, start_minimized=True)
                try:
                    self.assertEqual(get_theme_id(ctrl.cfg), "cosmos")
                    self.assertEqual(ctrl.main_win._backdrop.theme_id, "cosmos")

                    # Switch from SkinsWidget -> live update & persistence
                    ctrl.main_win.skins_page.theme_selected.emit("light")
                    self.assertEqual(ctrl.main_win._backdrop.theme_id, "light")
                    self.assertEqual(ctrl.main_win.settings_page._theme_combo.currentData(), "light")
                    self.assertEqual(reload_config(str(tmp_cfg)).get_path("ui.theme"), "light")

                    # Switch back via SettingsPageWidget -> live update & persistence
                    idx_cos = ctrl.main_win.settings_page._theme_combo.findData("cosmos")
                    ctrl.main_win.settings_page._theme_combo.setCurrentIndex(idx_cos)
                    ctrl.main_win.settings_page._save()
                    self.assertEqual(ctrl.main_win._backdrop.theme_id, "cosmos")
                    self.assertEqual(ctrl.bubble._theme_id, "cosmos")
                    self.assertEqual(reload_config(str(tmp_cfg)).get_path("ui.theme"), "cosmos")
                finally:
                    _cleanup(ctrl)
            load_config.cache_clear()


if __name__ == "__main__":
    unittest.main(verbosity=2)
