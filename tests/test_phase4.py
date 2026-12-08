"""阶段 4 自动化验证测试（人设演化、三层记忆、工具调用、对话面板与记忆管理 UI）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.agent.chat_agent import MossAgent
from moss.agent.memory import ExtractedMemory, MemoryExtractResult, MemoryManager
from moss.agent.persona import ImpressionUpdate, PersonaManager
from moss.agent.tools import AgentToolbox
from moss.app.chat_panel import ChatPanel
from moss.app.memory_dialog import MemoryDialog
from moss.config import Config, load_config
from moss.knowledge.chroma_store import KnowledgeStore
from tests.test_phase3 import FakeEmbedder

_APP = QApplication.instance() or QApplication([])


class MockLLM:
    """模拟 GeminiLLM：支持按轮次返回 function_call + 文本，以及 structured 输出。"""

    def __init__(self, *, tool_sequence=None, text_reply="收到 B0SS，已经整理好啦！"):
        self.tool_sequence = list(tool_sequence or [])
        self.text_reply = text_reply
        self.calls = 0

    def generate(self, contents, *, config=None, retries=3):
        self.calls += 1
        if self.tool_sequence:
            name, args = self.tool_sequence.pop(0)
            fc = SimpleNamespace(name=name, args=args)
            cand = SimpleNamespace(content=SimpleNamespace(role="model", parts=[]))
            return SimpleNamespace(function_calls=[fc], candidates=[cand], text="")
        return SimpleNamespace(function_calls=[], candidates=[], text=self.text_reply)

    def structured(self, prompt, schema, *, system=None, temperature=0.3, retries=3):
        if schema is MemoryExtractResult:
            return MemoryExtractResult(
                memories=[
                    ExtractedMemory(fact="B0SS 关注端侧多模态与开源 Agent", kind="preference", importance=8)
                ]
            )
        if schema is ImpressionUpdate:
            return ImpressionUpdate(relationship_impression="B0SS 很看重端侧与开源前沿，我越来越了解 B0SS 的口味了！")
        raise AssertionError(f"未预期的 schema: {schema}")


class Phase4Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_config()

    def test_persona_and_memory_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = Config(dict(self.cfg))
            cfg.set_path("agent.persona_evolve_every", 2)

            store = KnowledgeStore(cfg, embedder=FakeEmbedder(), persist_dir=root / "chroma")
            persona = PersonaManager(cfg, path=root / "persona.yaml")
            mem = MemoryManager(cfg, store, persona, logs_dir=root / "logs")

            # 默认人设创建
            p0 = persona.load()
            self.assertEqual(p0["user_title"], "B0SS")
            orig_core = p0["core_personality"]

            llm = MockLLM()

            # 第 1 次会话：提炼长期记忆
            mem.append_turn("我最近很关注端侧多模态和开源 Agent", "明白 B0SS，我记在心上啦！")
            self.assertTrue(mem.has_unsummarized())
            r1 = mem.consolidate_session(llm)
            self.assertEqual(r1["added"], 1)
            self.assertFalse(r1["evolved"])
            self.assertFalse(mem.has_unsummarized())

            # 第 2 次会话：相似记忆去重更新 + 触发关系印象演化（每 2 次）
            mem.append_turn("继续多推点开源 Agent 消息", "收到 B0SS！")
            r2 = mem.consolidate_session(llm)
            self.assertEqual(r2["added"], 0)
            self.assertEqual(r2["updated"], 1)
            self.assertTrue(r2["evolved"])

            p1 = persona.load()
            self.assertEqual(p1["core_personality"], orig_core)  # 核心性格不被修改
            self.assertIn("B0SS", p1["relationship_impression"])

            # 手动 CRUD + JSONL 短期重载
            mid = mem.add_manual("B0SS 偏好简洁中文总结", kind="habit", importance=9)
            all_m = mem.list_all()
            self.assertEqual(len(all_m), 2)
            mem.update(mid, "B0SS 偏好超简洁中文总结", kind="habit", importance=10)
            mem.delete(mid)
            self.assertEqual(len(mem.list_all()), 1)

            mem_reloaded = MemoryManager(cfg, store, persona, logs_dir=root / "logs")
            self.assertEqual(len(mem_reloaded.recent_messages()), 4)

    def test_toolbox_and_agent_loop(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = Config(dict(self.cfg))
            cfg.set_path("agent.web_search_enabled", False)

            store = KnowledgeStore(cfg, embedder=FakeEmbedder(), persist_dir=root / "chroma")
            # 入库 2026-11-30 真实日报进临时测试库
            digest = json.loads(Path("D:/MyPet/data/reports/2026-11-30/2026-11-30.json").read_text(encoding="utf-8"))
            store.index_digest(digest)

            persona = PersonaManager(cfg, path=root / "persona.yaml")
            mem = MemoryManager(cfg, store, persona, logs_dir=root / "logs")
            mock_llm = MockLLM(
                tool_sequence=[("get_today_report", {"include_raw": False, "keyword": ""})],
                text_reply="B0SS，今天小米开源了 Xiaomi-Lens-0 端侧多模态模型！",
            )

            agent = MossAgent(cfg, store=store, llm=mock_llm, persona=persona, memory=mem)
            statuses: list[str] = []
            reply = agent.chat("今天日报里小米开源了什么？", progress=statuses.append, persist=True)
            self.assertIn("Xiaomi-Lens-0", reply.text)
            self.assertEqual(reply.tools_used, ["get_today_report"])
            self.assertGreater(len(reply.sources), 0)
            self.assertTrue(any("日报" in s for s in statuses))

            # 关闭联网搜索时的降级返回
            toolbox = AgentToolbox(cfg, store, lambda: mock_llm)
            ws_res, _ = toolbox.dispatch("web_search", {"query": "test"})
            self.assertFalse(ws_res["enabled"])

            # 历史检索工具
            hist_res, _ = toolbox.dispatch("search_history", {"query": "英伟达 芯片", "top_k": 3})
            self.assertGreater(hist_res["count"], 0)

    def test_ui_dialogs_instantiate(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            store = KnowledgeStore(self.cfg, embedder=FakeEmbedder(), persist_dir=root / "chroma")
            persona = PersonaManager(self.cfg, path=root / "persona.yaml")
            mem = MemoryManager(self.cfg, store, persona, logs_dir=root / "logs")
            agent = MossAgent(self.cfg, store=store, llm=MockLLM(), persona=persona, memory=mem)

            chat = ChatPanel(agent)
            mdlg = MemoryDialog(mem, persona)
            chat.close()
            mdlg.close()

    def test_user_title_sync_across_ui_persona_and_tts(self) -> None:
        from unittest.mock import patch

        from moss.app.main_window import MainWindow
        from moss.app.skin import load_skin
        from moss.app.state_machine import PetStateMachine
        from moss.config import Config, reload_config, save_config
        from moss.tts.base import build_digest_speech_text

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            tmp_cfg_path = root / "config.yaml"
            cfg = Config(
                {
                    "persona": {"name": "MOSS", "user_title": "B0SS"},
                    "paths": {"data_dir": str(root / "data")},
                    "network": {"proxy": "", "timeout": 10},
                    "llm": {"provider": "gemini", "model": "gemini-3.8-flash", "api_key_env": "GEMINI_API_KEY"},
                    "pet": {"skin": "default", "scale": 1.0},
                    "ui": {"theme": "cosmos"},
                    "reader": {"open_mode": "webview", "font_scale": 1.0},
                }
            )
            save_config(cfg, path=str(tmp_cfg_path))
            store = KnowledgeStore(cfg, embedder=FakeEmbedder(), persist_dir=root / "data" / "chroma")
            persona = PersonaManager(cfg, path=root / "data" / "persona.yaml")
            mem = MemoryManager(cfg, store, persona, logs_dir=root / "data" / "logs")
            agent = MossAgent(cfg, store=store, llm=MockLLM(), persona=persona, memory=mem)

            def _save_tmp(c: Config, path: str | None = None) -> None:
                save_config(c, path=path or str(tmp_cfg_path))

            with (
                patch("moss.app.memory_dialog.save_config", side_effect=_save_tmp),
                patch("moss.app.memory_dialog.QMessageBox.information"),
                patch("moss.app.main_window.is_autostart_enabled", return_value=False),
            ):
                win = MainWindow(cfg, agent, load_skin("default", 1.0))
                try:
                    # 1) Change user_title via dedicated field in MemoryWidget
                    mw = win.memory_widget
                    mw._user_title_edit.setText("指挥官")
                    mw._save_persona()

                    self.assertEqual(cfg.get_path("persona.user_title"), "指挥官")
                    self.assertEqual(reload_config(str(tmp_cfg_path)).get_path("persona.user_title"), "指挥官")
                    self.assertEqual(persona.load().get("user_title"), "指挥官")
                    self.assertIn("指挥官", win._brand_sub.text())
                    self.assertIn("对 指挥官 的关系与印象", mw._rel_label.text())
                    self.assertIn("称呼用户为“指挥官”", persona.load().get("core_personality", ""))

                    # Voice TTS digest script & test speak text both reflect new title
                    spoken = build_digest_speech_text(
                        {"date": "2026-12-06", "overview": "概览", "moss_comment": "B0SS 快来看！"},
                        cfg,
                    )
                    self.assertIn("指挥官 好，我是 MOSS", spoken)
                    self.assertIn("指挥官 快来看", spoken)
                    self.assertNotIn("B0SS", spoken)

                    captured_test: list[str] = []
                    win.settings_page.voice_page.test_speak_requested.connect(captured_test.append)
                    win.settings_page.voice_page._on_test()
                    self.assertTrue(captured_test and "指挥官" in captured_test[0])

                    # 2) Editing '称呼用户为“船长”' directly in core_personality also syncs user_title
                    mw._core_edit.setPlainText("你是 MOSS。\n- 始终称呼用户为“船长”。")
                    mw._save_persona()
                    self.assertEqual(cfg.get_path("persona.user_title"), "船长")
                    self.assertEqual(mw._user_title_edit.text(), "船长")
                    self.assertIn("船长", win._brand_sub.text())
                    self.assertIn("对 船长 的关系与印象", mw._rel_label.text())

                    # State machine quip formatting uses updated title
                    sm = PetStateMachine(user_title="船长")
                    self.assertEqual(sm._user_title, "船长")
                    sm.set_user_title("指挥官")
                    self.assertEqual(sm._user_title, "指挥官")
                finally:
                    win.companion.dispose()
                    win.force_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
