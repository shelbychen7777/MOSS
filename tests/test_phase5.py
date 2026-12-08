"""阶段 5 自动化验证测试（AI 皮肤包、抠图函数、即时换肤、打包配置）。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.app.controller import MossController
from moss.app.pet_window import PetWindow
from moss.app.skin import list_skins, load_skin
from moss.app.skin_builder import remove_chroma_bg
from moss.config import Config, load_config, reload_config, save_config

_APP = QApplication.instance() or QApplication([])


class Phase5Test(unittest.TestCase):
    def test_moss_ai_skin_pack(self) -> None:
        skins = dict(list_skins())
        self.assertIn("default", skins)
        self.assertIn("moss_ai", skins)

        skin = load_skin("moss_ai", scale=1.0)
        for act in ("idle", "walk", "sleep", "work", "done", "error", "drag", "talk"):
            self.assertIn(act, skin.actions)
            clip = skin.get_action(act)
            self.assertGreater(len(clip.frames), 0)
            self.assertFalse(clip.frames[0].isNull())

        # 检查实际 PNG 既有透明背景又有不透明前景
        frame_png = Path("D:/MyPet/skins/moss_ai/idle/01.png")
        img = Image.open(frame_png).convert("RGBA")
        alpha = img.getchannel("A")
        extrema = alpha.getextrema()
        self.assertEqual(extrema[0], 0)
        self.assertGreater(extrema[1], 240)
        self.assertTrue(Path("D:/MyPet/skins/moss_ai/icon.ico").exists())

    def test_remove_chroma_bg(self) -> None:
        img = Image.new("RGB", (60, 60), (255, 0, 255))
        for y in range(18, 42):
            for x in range(18, 42):
                img.putpixel((x, y), (245, 248, 255))
        out = remove_chroma_bg(img)
        self.assertEqual(out.getpixel((2, 2))[3], 0)
        self.assertEqual(out.getpixel((30, 30))[3], 255)

    def test_instant_skin_switch_on_pet_window(self) -> None:
        s_ai = load_skin("moss_ai")
        s_def = load_skin("default")
        win = PetWindow(s_ai)
        win.set_action("work", False)
        win.set_skin(s_def)
        win.set_action("done", True)
        win.close()

    def test_skin_persists_across_settings_reload_and_restart(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            tmp_cfg = root / "config.yaml"
            initial_cfg = Config(
                {
                    "persona": {"name": "MOSS", "user_title": "B0SS"},
                    "paths": {"data_dir": str(root / "data")},
                    "network": {"proxy": "", "timeout": 10},
                    "llm": {"provider": "gemini", "model": "gemini-3.8-flash", "api_key_env": "GEMINI_API_KEY"},
                    "pet": {
                        "skin": "moss_ai",
                        "scale": 1.0,
                        "always_on_top": True,
                        "autonomous_walk": True,
                        "sleep_after_sec": 180,
                    },
                    "hotkeys": {"enabled": False, "open_chat": "Alt+M", "snip_ask": "Alt+Shift+M"},
                    "schedule": {"auto_check_on_startup": False},
                    "reader": {"open_mode": "webview", "font_scale": 1.0},
                }
            )
            save_config(initial_cfg, path=str(tmp_cfg))
            load_config.cache_clear()
            cfg = load_config(str(tmp_cfg))

            def _save_tmp(c: Config, path: str | None = None) -> None:
                save_config(c, path=path or str(tmp_cfg))

            def _reload_tmp(path: str | None = None) -> Config:
                return reload_config(path or str(tmp_cfg))

            def _cleanup_ctrl(c: MossController) -> None:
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
                    # 1) Save settings first (triggers _apply_reloaded_settings)
                    ctrl.main_win.settings_page._save()

                    # Controller and every child page must still share the exact same Config object
                    self.assertIs(ctrl.cfg, ctrl.main_win.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.skins_page.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.settings_page.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.settings_page.sources_page.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.settings_page.models_page.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.settings_page.voice_page.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.companion_page.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.report_page.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.knowledge_widget.cfg)
                    self.assertIs(ctrl.cfg, ctrl.main_win.article_viewer.cfg)

                    # 2) Switch skin from moss_ai -> default
                    ctrl.switch_skin("default")
                    self.assertEqual(ctrl.skin.id, "default")
                    self.assertEqual(ctrl.main_win.skins_page.cfg.get_path("pet.skin"), "default")

                    # 3) Save settings from SettingsPageWidget & CompanionWidget again
                    ctrl.main_win.settings_page._save()
                    ctrl.main_win.companion_page._save()

                    # Persisted config must still keep pet.skin == "default"
                    reloaded_disk = reload_config(str(tmp_cfg))
                    self.assertEqual(reloaded_disk.get_path("pet.skin"), "default")
                finally:
                    _cleanup_ctrl(ctrl)

                # 4) Simulate restarting MOSS from disk config
                ctrl2 = MossController(reload_config(str(tmp_cfg)), startup_check=False, start_minimized=True)
                try:
                    self.assertEqual(ctrl2.skin.id, "default")
                finally:
                    _cleanup_ctrl(ctrl2)
            load_config.cache_clear()


if __name__ == "__main__":
    unittest.main(verbosity=2)
