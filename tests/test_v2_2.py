"""v2.2 tests: multi-LLM routing, OpenAICompat, reader/fetch_webpage, snipper, hotkeys, drag-drop UI."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from pydantic import BaseModel

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from moss.agent.chat_agent import MossAgent
from moss.agent.reader import fallback_ddg_search, fetch_webpage, is_supported_attachment, load_attachment
from moss.agent.tools import AgentToolbox
from moss.app.chat_panel import ChatWidget
from moss.app.hotkey import MOD_ALT, MOD_SHIFT, parse_hotkey
from moss.app.main_window import SettingsPageWidget
from moss.app.pet_window import PetWindow
from moss.app.skin import load_skin
from moss.app.snipper import ScreenSnipper
from moss.config import Config
from moss.knowledge.chroma_store import KnowledgeStore
from moss.llm import (
    BaseLLMProvider,
    ChatMessage,
    ChatStepResult,
    GeminiProvider,
    OpenAICompatProvider,
    ToolCall,
    create_llm,
    delete_profile,
    get_task_profile_name,
    has_profile_key,
    list_profiles,
    resolve_profile_api_key,
    upsert_profile,
    validate_profile_name,
)


class _DummySchema(BaseModel):
    title: str
    score: int


def _make_cfg(tmp: Path, extra_llm: dict | None = None) -> Config:
    data = {
        "persona": {"name": "MOSS", "user_title": "B0SS"},
        "paths": {"data_dir": str(tmp / "data")},
        "network": {"proxy": "", "timeout": 10},
        "llm": extra_llm
        or {
            "provider": "gemini",
            "model": "gemini-3.8-flash",
            "api_key_env": "GEMINI_API_KEY",
            "routing": {"digest": "gemini", "chat": "deepseek"},
            "profiles": {
                "gemini": {
                    "provider": "gemini",
                    "model": "gemini-3.8-flash",
                    "api_key_env": "GEMINI_API_KEY",
                    "supports_vision": True,
                },
                "deepseek": {
                    "provider": "openai_compat",
                    "model": "deepseek-chat",
                    "base_url": "https://api.deepseek.com/v1",
                    "api_key_env": "DEEPSEEK_API_KEY",
                    "supports_vision": False,
                },
                "ollama": {
                    "provider": "openai_compat",
                    "model": "qwen2.5:14b",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "api_key_env": "",
                    "supports_vision": False,
                },
            },
        },
        "hotkeys": {"enabled": True, "open_chat": "Alt+M", "snip_ask": "Alt+Shift+M"},
    }
    return Config(data)


class TestMultiLLMRouting(unittest.TestCase):
    def test_routing_and_has_profile_key(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            cfg = _make_cfg(Path(td))
            self.assertEqual(get_task_profile_name(cfg, "digest"), "gemini")
            self.assertEqual(get_task_profile_name(cfg, "chat"), "deepseek")
            self.assertIn("ollama", list_profiles(cfg))

            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test-ds"}, clear=False):
                self.assertTrue(has_profile_key(cfg, "chat"))
                llm = create_llm(cfg, task="chat")
                self.assertIsInstance(llm, OpenAICompatProvider)
                self.assertEqual(llm.model, "deepseek-chat")
                self.assertFalse(llm.supports_vision)

            self.assertTrue(has_profile_key(cfg, "ollama", is_profile=True))
            ol = create_llm(cfg, profile_name="ollama")
            self.assertIsInstance(ol, OpenAICompatProvider)
            self.assertEqual(ol.model, "qwen2.5:14b")

    def test_custom_profiles_direct_key_and_delete(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            cfg = _make_cfg(Path(td))
            with self.assertRaises(ValueError):
                validate_profile_name("")
            with self.assertRaises(ValueError):
                validate_profile_name("bad.name")

            upsert_profile(
                cfg,
                "my_relay",
                {
                    "provider": "openai_compat",
                    "model": "gpt-4o-mini",
                    "base_url": "https://relay.invalid/v1",
                    "api_key": "sk-direct-123",
                    "api_key_env": "MISSING_ENV_SHOULD_NOT_BLOCK",
                    "supports_vision": True,
                },
            )
            self.assertIn("my_relay", list_profiles(cfg))
            self.assertEqual(resolve_profile_api_key(cfg, list_profiles(cfg)["my_relay"]), "sk-direct-123")
            self.assertTrue(has_profile_key(cfg, "my_relay", is_profile=True))

            prov = create_llm(cfg, profile_name="my_relay")
            self.assertIsInstance(prov, OpenAICompatProvider)
            self.assertEqual(prov.client.api_key, "sk-direct-123")

            upsert_profile(
                cfg,
                "my_gemini",
                {
                    "provider": "gemini",
                    "model": "gemini-3.8-flash",
                    "api_key": "AIza-direct-test",
                    "api_key_env": "NON_EXISTENT_GEM_ENV",
                    "supports_vision": True,
                },
            )
            with patch("moss.digest.llm.genai.Client") as mock_client:
                gprov = GeminiProvider(cfg, profile_name="my_gemini", profile_cfg=list_profiles(cfg)["my_gemini"])
                self.assertEqual(gprov.model, "gemini-3.8-flash")
                self.assertEqual(mock_client.call_args.kwargs["api_key"], "AIza-direct-test")

            cfg.set_path("llm.routing.chat", "my_relay")
            delete_profile(cfg, "my_relay")
            self.assertNotIn("my_relay", list_profiles(cfg))
            self.assertEqual(get_task_profile_name(cfg, "chat"), "gemini")

            # Cannot delete the last remaining profile
            for name in list(list_profiles(cfg).keys())[1:]:
                delete_profile(cfg, name)
            last_name = next(iter(list_profiles(cfg).keys()))
            with self.assertRaises(ValueError):
                delete_profile(cfg, last_name)

    def test_openai_compat_structured_and_chat_step(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            cfg = _make_cfg(Path(td))
            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test-ds"}, clear=False):
                prov = OpenAICompatProvider(
                    cfg,
                    profile_name="vision_oai",
                    profile_cfg={
                        "provider": "openai_compat",
                        "model": "gpt-4o-mini",
                        "base_url": "https://example.invalid/v1",
                        "api_key_env": "DEEPSEEK_API_KEY",
                        "supports_vision": True,
                    },
                )

            calls: list[dict] = []

            def fake_create(**kwargs):
                calls.append(kwargs)
                if kwargs.get("response_format"):
                    raise RuntimeError("400 response_format not supported")
                if len(calls) == 2:
                    content = '```json\n{"title": "OK", "score": 9}\n```'
                    msg = SimpleNamespace(content=content, tool_calls=[])
                else:
                    tc = SimpleNamespace(
                        id="call_1",
                        function=SimpleNamespace(name="fetch_webpage", arguments='{"url": "https://example.com"}'),
                    )
                    msg = SimpleNamespace(content="", tool_calls=[tc])
                return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

            prov.client = SimpleNamespace(
                chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
            )

            res = prov.structured("prompt", _DummySchema)
            self.assertEqual(res.title, "OK")
            self.assertEqual(res.score, 9)
            self.assertEqual(len(calls), 2)

            img_path = Path(td) / "tiny.png"
            Image.new("RGB", (32, 32), "blue").save(img_path)
            att = load_attachment(img_path)
            step = prov.chat_step(
                [ChatMessage(role="user", content="看看图", attachments=[att])],
                system="sys",
                tools=[{"name": "fetch_webpage", "description": "get", "parameters": {"type": "object"}}],
            )
            self.assertEqual(len(step.tool_calls), 1)
            self.assertEqual(step.tool_calls[0].name, "fetch_webpage")
            user_content = calls[-1]["messages"][1]["content"]
            self.assertIsInstance(user_content, list)
            self.assertEqual(user_content[1]["type"], "image_url")


class TestReaderAndTools(unittest.TestCase):
    def test_load_attachment_image_and_docs(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            self.assertTrue(is_supported_attachment("a.png"))
            self.assertTrue(is_supported_attachment("b.pdf"))
            self.assertFalse(is_supported_attachment("bad.exe"))

            big_img = root / "big.png"
            Image.new("RGB", (2400, 1200), "red").save(big_img)
            img_att = load_attachment(big_img, max_image_side=800)
            self.assertEqual(img_att.kind, "image")
            self.assertEqual(img_att.mime_type, "image/png")
            self.assertTrue(img_att.data)

            py_file = root / "sample.py"
            py_file.write_text("print('hello moss')\n" * 40, encoding="utf-8")
            doc_att = load_attachment(py_file, max_doc_chars=80)
            self.assertEqual(doc_att.kind, "document")
            self.assertIn("文档已截断", doc_att.text)

    def test_fetch_webpage_and_ddg_search(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            cfg = _make_cfg(Path(td))
            bad = fetch_webpage("ftp://example.com", cfg)
            self.assertIn("error", bad)

            html_doc = (
                "<html><head><title>MOSS Test Page</title>"
                "<script>console.log('ignore')</script></head>"
                "<body><nav>menu</nav><main><h1>Hello AI</h1><p>Body paragraph.</p></main></body></html>"
            )
            fake_resp = SimpleNamespace(
                url="https://example.com/post",
                headers={"content-type": "text/html; charset=utf-8"},
                text=html_doc,
            )
            with patch("moss.agent.reader.Net") as mock_net_cls:
                mock_net = mock_net_cls.return_value
                mock_net.get.return_value = fake_resp
                out = fetch_webpage("https://example.com/post", cfg)
                mock_net.close.assert_called_once()
            self.assertEqual(out["title"], "MOSS Test Page")
            self.assertIn("Hello AI", out["content"])
            self.assertNotIn("console.log", out["content"])
            self.assertNotIn("menu", out["content"])

            ddg_html = (
                '<div class="result">'
                '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fnews">AI News</a>'
                '<a class="result__snippet">Fresh release details</a>'
                "</div>"
            )
            ddg_resp = SimpleNamespace(text=ddg_html)
            with patch("moss.agent.reader.Net") as mock_net_cls:
                mock_net = mock_net_cls.return_value
                mock_net.get.return_value = ddg_resp
                res = fallback_ddg_search("AI news", cfg)
                mock_net.close.assert_called_once()
            self.assertEqual(len(res["results"]), 1)
            self.assertEqual(res["results"][0]["url"], "https://example.org/news")


class _StubProvider(BaseLLMProvider):
    profile_name = "stub_chat"
    provider_name = "openai_compat"
    model = "stub-1"

    def __init__(self, *, supports_vision: bool = False):
        self.supports_vision = supports_vision
        self.step = 0

    def generate(self, contents, *, config=None, retries: int = 3):
        return ""

    def structured(self, prompt, schema, *, system=None, temperature=0.3, retries=3):
        return None

    def chat_step(self, messages, *, system, tools=None, temperature=0.6) -> ChatStepResult:
        self.step += 1
        if self.step == 1:
            return ChatStepResult(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="fetch_webpage",
                        arguments={"url": "https://example.com"},
                    )
                ]
            )
        return ChatStepResult(text="已帮你总结该网页内容，B0SS。")


class TestAgentVisionGuardAndToolLoop(unittest.TestCase):
    def test_vision_guard_and_fetch_webpage_loop(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = _make_cfg(root)
            store = KnowledgeStore(cfg)
            prov = _StubProvider(supports_vision=False)
            agent = MossAgent(cfg, store=store, llm=prov)

            img_path = root / "shot.png"
            Image.new("RGB", (40, 40), "green").save(img_path)
            guard_reply = agent.chat("这张图写了啥？", attachments=[img_path], persist=False)
            self.assertIn("暂不支持图片理解", guard_reply.text)
            self.assertEqual(prov.step, 0)

            fake_resp = SimpleNamespace(
                url="https://example.com/",
                headers={"content-type": "text/html"},
                text="<html><head><title>Example</title></head><body><p>Example text</p></body></html>",
            )
            with patch("moss.agent.reader.Net") as mock_net_cls:
                mock_net_cls.return_value.get.return_value = fake_resp
                reply = agent.chat("请读一下 https://example.com", persist=False)
            self.assertIn("fetch_webpage", reply.tools_used)
            self.assertEqual(reply.sources[0]["url"], "https://example.com/")
            self.assertIn("B0SS", reply.text)

    def test_toolbox_web_search_non_gemini_fallback(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            cfg = _make_cfg(Path(td))
            store = KnowledgeStore(cfg)
            prov = _StubProvider(supports_vision=False)
            tb = AgentToolbox(cfg, store, lambda: prov)

            ddg_html = '<div class="result"><a class="result__a" href="https://example.net">Net</a></div>'
            with patch("moss.llm.create_gemini_search_llm", return_value=None):
                with patch("moss.agent.reader.Net") as mock_net_cls:
                    mock_net_cls.return_value.get.return_value = SimpleNamespace(text=ddg_html)
                    res, sources = tb.dispatch("web_search", {"query": "test"})
            self.assertEqual(res["provider"], "duckduckgo")
            self.assertEqual(sources[0]["url"], "https://example.net")


class TestHotkeysAndWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_parse_hotkey(self) -> None:
        self.assertEqual(parse_hotkey("Alt+M"), (MOD_ALT, ord("M")))
        self.assertEqual(parse_hotkey("Alt+Shift+M"), (MOD_ALT | MOD_SHIFT, ord("M")))
        self.assertEqual(parse_hotkey("F9"), (0, 0x78))
        with self.assertRaises(ValueError):
            parse_hotkey("M")
        with self.assertRaises(ValueError):
            parse_hotkey("")

    def test_pet_chat_snipper_and_settings_widgets(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = _make_cfg(root)
            skin = load_skin("default", 1.0)
            pet = PetWindow(skin)
            self.assertTrue(pet.acceptDrops())

            img_path = root / "drop.png"
            Image.new("RGB", (24, 24), "white").save(img_path)

            dropped_pet: list[list[Path]] = []
            pet.files_dropped.connect(dropped_pet.append)
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(img_path))])
            drop_evt = QDropEvent(
                QPointF(10, 10),
                Qt.CopyAction,
                mime,
                Qt.LeftButton,
                Qt.NoModifier,
            )
            pet.dropEvent(drop_evt)
            self.assertEqual(len(dropped_pet), 1)
            self.assertEqual(dropped_pet[0][0], img_path)
            pet.close()

            store = KnowledgeStore(cfg)
            agent = MossAgent(cfg, store=store, llm=_StubProvider())
            chat = ChatWidget(agent)
            self.assertTrue(chat.acceptDrops())
            added = chat.add_attachments([img_path, img_path])
            self.assertEqual(len(added), 1)
            self.assertEqual(len(chat._pending_attachments), 1)
            chat.close()

            snipper = ScreenSnipper(root / "snips")
            self.assertEqual(snipper.save_dir, root / "snips")
            snipper.close()

            settings = SettingsPageWidget(cfg)
            self.assertTrue(hasattr(settings, "models_page"))
            mp = settings.models_page
            self.assertEqual(mp._digest_combo.currentText(), "gemini")
            self.assertEqual(mp._chat_combo.currentText(), "deepseek")
            self.assertFalse(mp._profiles_section.is_expanded())
            self.assertFalse(mp._hotkeys_section.is_expanded())

            mp._hotkeys_section.set_expanded(True)
            self.assertTrue(mp._hotkeys_section.is_expanded())
            mp._hotkeys_section.set_expanded(False)
            self.assertFalse(mp._hotkeys_section.is_expanded())

            mp.add_custom_profile(
                "my_custom",
                {
                    "provider": "openai_compat",
                    "model": "claude-3-5-sonnet",
                    "base_url": "https://relay.invalid/v1",
                    "api_key": "sk-ui-test",
                    "supports_vision": True,
                },
                set_as_chat=True,
            )
            self.assertTrue(mp._profiles_section.is_expanded())
            self.assertEqual(mp._chat_combo.currentText(), "my_custom")
            self.assertEqual(mp._edit_profile.currentText(), "my_custom")
            self.assertEqual(mp._prof_api_key.text(), "sk-ui-test")
            self.assertGreaterEqual(mp._digest_combo.findText("my_custom"), 0)

            self.assertTrue(mp.delete_profile_by_name("my_custom"))
            self.assertEqual(mp._digest_combo.findText("my_custom"), -1)
            self.assertEqual(mp._chat_combo.currentText(), "gemini")
            settings.close()


if __name__ == "__main__":
    unittest.main()
