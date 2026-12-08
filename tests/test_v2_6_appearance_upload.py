"""Tests for custom window themes, custom pet skins one-click upload, deletion, and appearance guide."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.app.controller import MossController
from moss.app.main_window import UploadSkinDialog, UploadThemeDialog
from moss.app.skin import (
    BUILTIN_SKINS,
    delete_custom_skin,
    import_skin_pack,
    list_skins,
    load_skin,
)
from moss.app.theme import (
    BUILTIN_THEMES,
    CosmosBackdrop,
    build_qss,
    delete_custom_theme,
    get_theme_tokens,
    import_theme_pack,
    is_dark_theme,
    list_themes,
    normalize_theme,
    render_theme_swatch,
)
from moss.config import Config, load_config, reload_config, save_config


class TestAppearanceUploadAndGuide(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_guide_doc_exists_with_both_sections(self) -> None:
        guide = Path("D:/MyPet/docs/APPEARANCE_GUIDE.md")
        self.assertTrue(guide.is_file())
        content = guide.read_text(encoding="utf-8")
        self.assertIn("窗口外观（主题）", content)
        self.assertIn("桌面宠物外观（皮肤）", content)
        self.assertIn("theme.json", content)
        self.assertIn("skin.json", content)

    def test_custom_theme_import_render_zipslip_and_delete(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            themes_dir = root / "themes"
            src_dir = root / "src"
            src_dir.mkdir(parents=True, exist_ok=True)

            # 1) Dark single wallpaper -> auto detects cosmos base
            dark_img = src_dir / "night_city.png"
            Image.new("RGB", (640, 360), (18, 10, 44)).save(dark_img)
            spec_dark = import_theme_pack(dark_img, name="夜城壁纸", themes_dir=themes_dir)
            self.assertEqual(spec_dark["base"], "cosmos")
            self.assertTrue((themes_dir / spec_dark["id"] / "background.png").is_file())
            self.assertEqual(normalize_theme(spec_dark["id"], themes_dir=themes_dir), spec_dark["id"])
            self.assertTrue(is_dark_theme(spec_dark["id"], themes_dir=themes_dir))

            # 2) Bright single wallpaper -> auto detects light base
            light_img = src_dir / "day_paper.jpg"
            Image.new("RGB", (640, 360), (240, 244, 250)).save(light_img)
            spec_light = import_theme_pack(light_img, name="晴日纸感", themes_dir=themes_dir)
            self.assertEqual(spec_light["base"], "light")
            self.assertFalse(is_dark_theme(spec_light["id"], themes_dir=themes_dir))

            # 3) Nested .zip theme pack with custom tokens
            zip_path = src_dir / "cyber_pack.zip"
            pkg_bg = src_dir / "bg_src.webp"
            Image.new("RGB", (320, 180), (24, 16, 52)).save(pkg_bg)
            manifest = {
                "name": "霓虹自定义包",
                "subtitle": "测试包",
                "base": "cosmos",
                "background": "wall.webp",
                "overlay_alpha": 0.42,
                "tokens": {"accent_cyan": "#22D3EE"},
            }
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("nested_root/theme.json", json.dumps(manifest, ensure_ascii=False))
                zf.write(pkg_bg, "nested_root/wall.webp")

            spec_zip = import_theme_pack(zip_path, themes_dir=themes_dir)
            self.assertEqual(spec_zip["name"], "霓虹自定义包")
            merged_tokens = get_theme_tokens(spec_zip["id"], themes_dir=themes_dir)
            self.assertEqual(merged_tokens["accent_cyan"], "#22D3EE")
            qss = build_qss(spec_zip["id"], themes_dir=themes_dir)
            self.assertIn("#22D3EE", qss)

            # Render swatch & backdrop with custom theme
            with patch("moss.app.theme.THEMES_DIR", themes_dir):
                sw = render_theme_swatch(spec_zip["id"], 124, 54, themes_dir=themes_dir)
                self.assertFalse(sw.isNull())
                bd = CosmosBackdrop(spec_zip["id"])
                bd.resize(300, 200)
                pm = bd.grab()
                self.assertFalse(pm.isNull())
                bd.close()

            # 4) Zip-Slip protection
            evil_zip = src_dir / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.txt", "oops")
            with self.assertRaises(ValueError):
                import_theme_pack(evil_zip, themes_dir=themes_dir)

            # 5) Delete protection for built-ins vs custom
            for b_id in BUILTIN_THEMES:
                self.assertFalse(delete_custom_theme(b_id, themes_dir=themes_dir))
            self.assertTrue(delete_custom_theme(spec_dark["id"], themes_dir=themes_dir))
            remaining_ids = {t["id"] for t in list_themes(themes_dir=themes_dir)}
            self.assertNotIn(spec_dark["id"], remaining_ids)
            self.assertIn(spec_zip["id"], remaining_ids)

    def test_custom_skin_import_validation_and_delete(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            skins_dir = root / "skins"
            src_dir = root / "src"
            src_dir.mkdir(parents=True, exist_ok=True)

            # 1) Single portrait image -> auto idle + icon.png + skin.json
            portrait = src_dir / "neko_bot.png"
            Image.new("RGBA", (280, 280), (90, 180, 255, 255)).save(portrait)
            sid1, sname1 = import_skin_pack(portrait, name="蓝猫小助", skins_dir=skins_dir)
            self.assertEqual(sname1, "蓝猫小助")
            sk1 = load_skin(sid1, 1.0, skins_dir=skins_dir)
            self.assertIn("idle", sk1.actions)
            self.assertTrue((skins_dir / sid1 / "icon.png").is_file())

            # 2) Folder without skin.json containing idle & walk frames
            raw_dir = src_dir / "folder_pet"
            (raw_dir / "idle").mkdir(parents=True, exist_ok=True)
            (raw_dir / "walk").mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (200, 200), (255, 120, 180, 255)).save(raw_dir / "idle" / "01.png")
            Image.new("RGBA", (200, 200), (255, 140, 200, 255)).save(raw_dir / "walk" / "01.png")
            sid2, _ = import_skin_pack(raw_dir, name="目录宠", skins_dir=skins_dir)
            sk2 = load_skin(sid2, 1.0, skins_dir=skins_dir)
            self.assertIn("idle", sk2.actions)
            self.assertIn("walk", sk2.actions)

            # 3) Zip package with skin.json
            zip_skin = src_dir / "zip_pet.zip"
            skin_manifest = {
                "name": "Zip 机器人",
                "size": [140, 140],
                "anchor": [70, 128],
                "actions": {"idle": {"dir": "idle", "fps": 4, "loop": True, "flip_left": True}},
            }
            with zipfile.ZipFile(zip_skin, "w") as zf:
                zf.writestr("pkg/skin.json", json.dumps(skin_manifest, ensure_ascii=False))
                zf.write(portrait, "pkg/idle/01.png")
            sid3, sname3 = import_skin_pack(zip_skin, skins_dir=skins_dir)
            self.assertEqual(sname3, "Zip 机器人")
            self.assertIn((sid3, sname3), list_skins(skins_dir=skins_dir))

            # 4) Invalid empty dir & Zip-Slip rejection
            empty_dir = src_dir / "empty"
            empty_dir.mkdir()
            with self.assertRaises(ValueError):
                import_skin_pack(empty_dir, skins_dir=skins_dir)

            evil_zip = src_dir / "evil_skin.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../bad.png", "nope")
            with self.assertRaises(ValueError):
                import_skin_pack(evil_zip, skins_dir=skins_dir)

            # 5) Delete built-in protection vs custom delete
            for b_sid in BUILTIN_SKINS:
                self.assertFalse(delete_custom_skin(b_sid, skins_dir=skins_dir))
            self.assertTrue(delete_custom_skin(sid1, skins_dir=skins_dir))
            self.assertNotIn(sid1, [s[0] for s in list_skins(skins_dir=skins_dir)])

    def test_upload_dialogs_and_controller_custom_theme_switch(self) -> None:
        dlg_t = UploadThemeDialog()
        dlg_s = UploadSkinDialog()
        dlg_t.close()
        dlg_s.close()

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            themes_dir = root / "themes"
            img = root / "custom_bg.png"
            Image.new("RGB", (400, 240), (20, 12, 48)).save(img)
            spec = import_theme_pack(img, name="我的星云", themes_dir=themes_dir)

            tmp_cfg = root / "config.yaml"
            save_config(
                Config(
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
                ),
                path=str(tmp_cfg),
            )
            load_config.cache_clear()

            def _save_tmp(c: Config, path: str | None = None) -> None:
                save_config(c, path=path or str(tmp_cfg))

            def _reload_tmp(path: str | None = None) -> Config:
                return reload_config(path or str(tmp_cfg))

            with (
                patch("moss.app.theme.THEMES_DIR", themes_dir),
                patch("moss.app.main_window.THEMES_DIR", themes_dir),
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
                ctrl = MossController(load_config(str(tmp_cfg)), startup_check=False, start_minimized=True)
                try:
                    # Custom theme appears in both SkinsWidget and SettingsPageWidget
                    self.assertIn(spec["id"], ctrl.main_win.skins_page._theme_cards)
                    ctrl.switch_theme(spec["id"])
                    self.assertEqual(ctrl.main_win._backdrop.theme_id, spec["id"])
                    self.assertEqual(ctrl.main_win.settings_page._theme_combo.currentData(), spec["id"])
                    self.assertEqual(reload_config(str(tmp_cfg)).get_path("ui.theme"), spec["id"])
                finally:
                    ctrl.hotkeys.dispose()
                    ctrl.companion.dispose()
                    ctrl.audio_player.stop()
                    ctrl.snipper.close()
                    ctrl.main_win.force_close()
                    ctrl.bubble.close()
                    ctrl.pet.close()
                    ctrl.tray.hide()
            load_config.cache_clear()


if __name__ == "__main__":
    unittest.main(verbosity=2)
