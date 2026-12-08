"""桌面应用升级验证测试（主窗口 6 页面、Qt HTML 渲染、快捷方式创建）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.agent.chat_agent import MossAgent
from moss.agent.memory import MemoryManager
from moss.agent.persona import PersonaManager
from moss.app.main_window import MainWindow
from moss.app.shortcuts import create_shortcut
from moss.app.skin import load_skin
from moss.app.theme import render_qt_html
from moss.config import load_config
from moss.knowledge.chroma_store import KnowledgeStore
from tests.test_phase3 import FakeEmbedder
from tests.test_phase4 import MockLLM

_APP = QApplication.instance() or QApplication([])


class Phase6DesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_config()

    def test_render_qt_html(self) -> None:
        digest = json.loads(Path("D:/MyPet/data/reports/2026-11-30/2026-11-30.json").read_text(encoding="utf-8"))
        out = render_qt_html(digest, name="MOSS", user="B0SS")
        self.assertIn("今日速览", out)
        self.assertIn("今日头条 Top5", out)
        self.assertIn("Xiaomi-Lens-0", out)
        self.assertNotIn("var(--", out)

    def test_main_window_pages_and_hide_on_close(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            store = KnowledgeStore(self.cfg, embedder=FakeEmbedder(), persist_dir=root / "chroma")
            persona = PersonaManager(self.cfg, path=root / "persona.yaml")
            mem = MemoryManager(self.cfg, store, persona, logs_dir=root / "logs")
            agent = MossAgent(self.cfg, store=store, llm=MockLLM(), persona=persona, memory=mem)
            skin_ai = load_skin("moss_ai")
            skin_def = load_skin("default")

            win = MainWindow(self.cfg, agent, skin_ai)
            self.assertEqual(win._stack.count(), 7)
            for idx in range(7):
                win.open_page(idx)
                self.assertEqual(win._stack.currentIndex(), idx)

            win.set_status("正在抓取…", busy=True)
            win.set_status("待命中", busy=False)
            win.update_skin_preview(skin_def)
            win.sync_pet_toggles(True, True, True, 1.0)

            win.show()
            win.close()  # 默认收起而不是销毁
            self.assertFalse(win.isVisible())
            win.force_close()

    def test_create_shortcut(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lnk = Path(td) / "MOSS.lnk"
            out = create_shortcut(
                lnk,
                Path("D:/MyPet/main.py"),
                workdir=Path("D:/MyPet"),
                icon=Path("D:/MyPet/skins/moss_ai/icon.ico"),
            )
            self.assertTrue(out.exists())
            self.assertGreater(out.stat().st_size, 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
