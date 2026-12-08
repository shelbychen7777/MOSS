"""Tests for simplified in-app WebView ArticleViewerWidget (2 modes, zoom clarity, companion bar)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from moss.agent.chat_agent import MossAgent
from moss.app.article_viewer import has_webengine
from moss.app.main_window import MainWindow
from moss.app.skin import load_skin
from moss.config import Config
from moss.digest.bookmarks import BookmarkStore
from moss.knowledge.chroma_store import KnowledgeStore
from tests.test_phase3 import FakeEmbedder
from tests.test_phase4 import MockLLM


def _make_cfg(root: Path, *, mode: str = "webview") -> Config:
    return Config(
        {
            "persona": {"name": "MOSS", "user_title": "B0SS"},
            "paths": {"data_dir": str(root / "data")},
            "network": {"proxy": "", "timeout": 10},
            "llm": {"provider": "gemini", "model": "gemini-3.8-flash", "api_key_env": "GEMINI_API_KEY"},
            "reader": {"open_mode": mode, "font_scale": 1.0},
        }
    )


class TestArticleViewerAndMainWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_global_links_two_modes_zoom_and_companion_bar(self) -> None:
        self.assertTrue(has_webengine())
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = _make_cfg(root, mode="external")
            store = KnowledgeStore(cfg, embedder=FakeEmbedder(), persist_dir=root / "data" / "chroma")
            agent = MossAgent(cfg, store=store, llm=MockLLM())
            win = MainWindow(cfg, agent, load_skin("default", 1.0))

            self.assertEqual(win._stack.count(), 7)

            # 1) external mode calls open_in_browser
            with patch("moss.app.main_window.open_in_browser") as mock_ext:
                win.report_page._on_anchor_clicked(QUrl("https://example.com/ext"))
                mock_ext.assert_called_once_with("https://example.com/ext")
            self.assertEqual(win._outer_stack.currentIndex(), 0)

            # 2) webview mode (and legacy 'hybrid') opens ArticleViewerWidget in-place
            cfg.set_path("reader.open_mode", "webview")
            av = win.article_viewer
            with patch.object(av, "_show_webview") as mock_show:
                win.chat_widget.link_clicked.emit("https://example.com/chat-ref")
                mock_show.assert_called_once_with("https://example.com/chat-ref")
            self.assertEqual(win._outer_stack.currentIndex(), 1)
            self.assertEqual(av._title_lbl.text(), "https://example.com/chat-ref")

            # Zoom controls display clear labels and update scale/reset
            self.assertEqual(av._btn_zoom_out.text(), "－ 缩小")
            self.assertEqual(av._btn_zoom_reset.text(), "100%")
            self.assertEqual(av._btn_zoom_in.text(), "＋ 放大")
            av._btn_zoom_in.click()
            self.assertEqual(round(av._font_scale, 2), 1.1)
            self.assertEqual(av._btn_zoom_reset.text(), "110%")
            av._btn_zoom_out.click()
            self.assertEqual(round(av._font_scale, 2), 1.0)
            self.assertEqual(av._btn_zoom_reset.text(), "100%")
            av._btn_zoom_in.click()
            av._btn_zoom_reset.click()
            self.assertEqual(round(av._font_scale, 2), 1.0)
            self.assertEqual(av._btn_zoom_reset.text(), "100%")

            # Bookmark companion button
            av._on_web_title_changed("Sample Paper")
            av._btn_fav.click()
            self.assertEqual(len(BookmarkStore(cfg).list_all()), 1)
            self.assertIn("已收藏", av._btn_fav.text())

            # Ask MOSS companion button routes back to ChatWidget
            av._btn_ask.click()
            self.assertEqual(win._outer_stack.currentIndex(), 0)
            self.assertEqual(win._stack.currentIndex(), 1)
            self.assertIn("Sample Paper", win.chat_widget._input.toPlainText())

            # Back button from viewer returns to outer_stack=0
            cfg.set_path("reader.open_mode", "hybrid")
            with patch.object(av, "_show_webview"):
                win.knowledge_widget.link_clicked.emit("https://example.com/kb")
            self.assertEqual(win._outer_stack.currentIndex(), 1)
            av._btn_back.click()
            self.assertEqual(win._outer_stack.currentIndex(), 0)

            # Settings reader mode selector (2 options, legacy 'hybrid' maps to 'webview')
            sp = win.settings_page
            sp.reload()
            self.assertEqual(sp._reader_mode.count(), 2)
            self.assertEqual(sp._reader_mode.currentData(), "webview")
            idx_ext = sp._reader_mode.findData("external")
            sp._reader_mode.setCurrentIndex(idx_ext)
            with patch("moss.app.main_window.save_config"), patch("moss.app.main_window.set_autostart"):
                sp._save()
            self.assertEqual(cfg.get_path("reader.open_mode"), "external")

            win.companion.dispose()
            win.force_close()


if __name__ == "__main__":
    unittest.main()
