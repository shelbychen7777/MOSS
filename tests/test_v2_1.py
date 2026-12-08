"""v2.1 自动化验证测试（关键词加权与屏蔽、收藏夹、信息源管理、手动周报/月报）。"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.agent.chat_agent import MossAgent
from moss.agent.memory import MemoryManager
from moss.agent.persona import PersonaManager
from moss.collect.collector import collect
from moss.collect.models import Item
from moss.config import Config, load_config
from moss.digest.bookmarks import BookmarkStore
from moss.digest.periodic import (
    PeriodicReportResult,
    TrendHighlight,
    load_daily_digests,
    run_periodic,
)
from moss.digest.pipeline import find_daily_report_paths, list_reports, needs_daily_report, report_paths
from moss.digest.summarize import filter_muted, match_interests, trim
from moss.app.main_window import MainWindow
from moss.app.skin import load_skin
from moss.app.theme import render_qt_html
from moss.knowledge.chroma_store import KnowledgeStore
from moss.utils import _normalize_browser_target, open_in_browser
from tests.test_phase3 import FakeEmbedder
from tests.test_phase4 import MockLLM

_APP = QApplication.instance() or QApplication([])


class MockPeriodicLLM:
    model = "mock-gemini"

    def structured(self, prompt, schema, *, system=None, temperature=0.3, retries=3):
        self.last_prompt = prompt
        assert schema is PeriodicReportResult
        return PeriodicReportResult(
            title="AI 端云开源与算力基建周报",
            overview="本周端侧多模态与开源模型持续爆发，硬件算力供应链受到高度关注。",
            moss_comment="B0SS，这周从端侧视觉到 PCIe Gen6 存储都很卷呢！",
            trends=[
                TrendHighlight(
                    theme="端侧多模态与开源模型加速落地",
                    summary="阿里通义与小米接连放出高性价比视觉语言开源权重，降低移动端智能体门槛。",
                    key_events=["Qwen3.8-27B 开源", "Xiaomi-Lens-0 开源"],
                )
            ],
            top_models_oss=["Qwen3.8-27B", "Xiaomi-Lens-0"],
            industry_shifts=["英伟达高管赴国会作证，三星加速 PCIe Gen6 SSD 量产"],
            outlook="下周预计将看到更多围绕端侧 UI Agent 与存储优化的开源方案。",
        )


class V21Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_config()

    def test_keywords_filter_and_priority_trim(self) -> None:
        items = [
            Item(source="arXiv", title="Embodied Agent Planning", url="https://a/1", summary="agentic control"),
            Item(source="Hacker News", title="Crypto Coin Mining AI", url="https://a/2", summary="crypto token"),
            Item(source="arXiv", title="Other Linear Paper", url="https://a/3", summary="matrix norm"),
        ]
        kept, muted = filter_muted(items, ["crypto", "广告"])
        self.assertEqual(muted, 1)
        self.assertEqual(len(kept), 2)

        self.assertEqual(match_interests("Embodied Agent Planning", ["agent", "多模态", "AGENT"]), ["agent"])
        ranked = trim(kept, 1, interest_keywords=["agent"])
        self.assertEqual(len(ranked), 1)
        self.assertIn("Agent", ranked[0].title)

    def test_bookmarks_crud_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bpath = Path(td) / "bookmarks.json"
            store = BookmarkStore(self.cfg, path=bpath)
            entry = {
                "id": "abc123",
                "title_zh": "小米开源 Xiaomi-Lens-0",
                "url": "https://example.com/lens",
                "source": "IT之家",
                "section_name": "开源项目",
                "summary_zh": "4B 端侧多模态模型",
            }
            self.assertTrue(store.toggle(entry, report_date="2026-11-30"))
            self.assertIn("abc123", store.saved_ids())
            self.assertEqual(len(store.list_all(filter_mode="unread")), 1)
            self.assertEqual(len(store.list_all(filter_mode="read")), 0)

            store.set_read("abc123", True)
            self.assertEqual(len(store.list_all(filter_mode="read")), 1)

            reloaded = BookmarkStore(self.cfg, path=bpath)
            self.assertTrue(reloaded.is_saved("abc123"))
            self.assertFalse(reloaded.toggle(entry))
            self.assertEqual(reloaded.list_all(), [])

    def test_periodic_report_and_listing(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = Config(dict(self.cfg))
            cfg["paths"] = {"data_dir": str(root / "data")}
            rep_dir = root / "data" / "reports" / "2026-11-30"
            rep_dir.mkdir(parents=True)
            shutil.copy2("D:/MyPet/data/reports/2026-11-30/2026-11-30.json", rep_dir / "2026-11-30.json")
            shutil.copy2("D:/MyPet/data/reports/2026-11-30/2026-11-30.html", rep_dir / "2026-11-30.html")
            shutil.copy2("D:/MyPet/data/reports/2026-11-30/2026-11-30.md", rep_dir / "2026-11-30.md")

            store = KnowledgeStore(cfg, embedder=FakeEmbedder(), persist_dir=root / "data" / "chroma")
            res = run_periodic(
                "weekly",
                date(2026, 11, 24),
                date(2026, 11, 30),
                cfg=cfg,
                llm=MockPeriodicLLM(),
                store=store,
            )
            self.assertTrue(res.md_path.exists())
            self.assertTrue(res.html_path.exists())
            self.assertTrue(res.json_path.exists())
            self.assertEqual(res.days_covered, 1)
            self.assertEqual(res.indexed_chunks, 1)

            # load_daily_digests 不应把刚生成的周报当成日报读进来
            dailies = load_daily_digests(cfg, date(2026, 11, 1), date(2026, 11, 30))
            self.assertEqual(len(dailies), 1)

            listed = list_reports(cfg)
            self.assertTrue(any(r["kind"] == "weekly" and r["slug"] == res.slug for r in listed))
            qhtml = render_qt_html(json.loads(res.json_path.read_text(encoding="utf-8")))
            self.assertIn("核心趋势脉络", qhtml)

    def test_collector_skips_disabled_rss_feeds(self) -> None:
        cfg = Config({
            "network": {"proxy": "", "timeout": 5, "direct_domains": []},
            "digest": {"lookback_hours": 30},
            "sources": {
                "rss": {
                    "enabled": True,
                    "feeds": [
                        {"name": "EnabledFeed", "url": "https://a.test/1", "enabled": True},
                        {"name": "DisabledFeed", "url": "https://a.test/2", "enabled": False},
                    ],
                }
            },
        })
        called: list[str] = []

        def fake_fetch(_net, name, _url, _since, _limit):
            called.append(name)
            return []

        with patch("moss.collect.collector._fetch_one_feed", side_effect=fake_fetch):
            _items, status = collect(cfg)
        self.assertEqual(called, ["EnabledFeed"])
        self.assertEqual(len(status), 1)

    def test_main_window_v21_bookmark_toggle_and_sources_ui(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = Config(dict(self.cfg))
            cfg["paths"] = {"data_dir": str(root / "data")}
            rep_dir = root / "data" / "reports" / "2026-11-30"
            rep_dir.mkdir(parents=True)
            shutil.copy2("D:/MyPet/data/reports/2026-11-30/2026-11-30.json", rep_dir / "2026-11-30.json")
            shutil.copy2("D:/MyPet/data/reports/2026-11-30/2026-11-30.html", rep_dir / "2026-11-30.html")
            shutil.copy2("D:/MyPet/data/reports/2026-11-30/2026-11-30.md", rep_dir / "2026-11-30.md")

            store = KnowledgeStore(cfg, embedder=FakeEmbedder(), persist_dir=root / "data" / "chroma")
            persona = PersonaManager(cfg, path=root / "persona.yaml")
            mem = MemoryManager(cfg, store, persona, logs_dir=root / "logs")
            agent = MossAgent(cfg, store=store, llm=MockLLM(), persona=persona, memory=mem)

            win = MainWindow(cfg, agent, load_skin("moss_ai"))
            # 验证日报链接点击 moss://bookmark/ 可切换收藏
            first_top_id = json.loads((rep_dir / "2026-11-30.json").read_text(encoding="utf-8"))["top"][0]["id"]
            win.report_page._on_anchor_clicked(QUrl(f"moss://bookmark/{first_top_id}"))
            self.assertEqual(len(win.report_page._bookmarks.list_all()), 1)

            # 验证信息源管理页与关键词字段存在
            self.assertGreater(win.settings_page.sources_page._rss_list.count(), 5)
            self.assertFalse(win.report_page._browser.openLinks())
            self.assertFalse(win.chat_widget._view.openLinks())
            win.open_page(6)
            win.force_close()

    def test_open_in_browser_preserves_http_url(self) -> None:
        url = "https://www.ithome.com/1/034/656.htm"
        self.assertEqual(_normalize_browser_target(url), url)
        with patch("moss.utils._default_browser_command", return_value=None), \
             patch("moss.utils.os.startfile", side_effect=OSError("no assoc")), \
             patch("moss.utils.os.path.exists", return_value=True), \
             patch("moss.utils.subprocess.Popen") as popen:
            self.assertTrue(open_in_browser(url))
            popen.assert_called_once()
            args = popen.call_args[0][0]
            self.assertEqual(args[1], url)

    def test_dated_report_folders_and_legacy_compat(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = Config(dict(self.cfg))
            cfg["paths"] = {"data_dir": str(root / "data")}
            base_rep = root / "data" / "reports"
            base_rep.mkdir(parents=True)

            # create=False 不应提前创建空日期目录
            target_md, target_html, target_json = report_paths(cfg, date(2026, 12, 5), create=False)
            self.assertEqual(target_md.parent, base_rep / "2026-12-05")
            self.assertFalse(target_md.parent.exists())
            self.assertTrue(needs_daily_report(cfg, date(2026, 12, 5)))
            self.assertFalse(target_md.parent.exists())

            # 旧版平铺文件（2026-11-28）+ 同名冲突时新子目录优先（2026-11-29）
            (base_rep / "2026-11-28.md").write_text("# legacy", encoding="utf-8")
            (base_rep / "2026-11-28.html").write_text("<html>legacy</html>", encoding="utf-8")
            (base_rep / "2026-11-28.json").write_text(
                json.dumps({"date": "2026-11-28", "overview": "legacy overview", "llm_used": True, "top": [], "sections": []}),
                encoding="utf-8",
            )

            (base_rep / "2026-11-29.html").write_text("<html>old flat</html>", encoding="utf-8")
            (base_rep / "2026-11-29.json").write_text(
                json.dumps({"date": "2026-11-29", "overview": "old flat", "llm_used": True, "top": [], "sections": []}),
                encoding="utf-8",
            )
            sub_md, sub_html, sub_json = report_paths(cfg, date(2026, 11, 29), create=True)
            sub_md.write_text("# dated", encoding="utf-8")
            sub_html.write_text("<html>dated</html>", encoding="utf-8")
            sub_json.write_text(
                json.dumps({"date": "2026-11-29", "overview": "dated preferred", "llm_used": True, "top": [], "sections": []}),
                encoding="utf-8",
            )

            self.assertFalse(needs_daily_report(cfg, date(2026, 11, 28)))
            self.assertEqual(find_daily_report_paths(cfg, date(2026, 11, 28))[1], base_rep / "2026-11-28.html")
            self.assertEqual(find_daily_report_paths(cfg, date(2026, 11, 29))[1], sub_html)

            listed = list_reports(cfg)
            self.assertEqual(len(listed), 2)
            by_date = {r["date"]: r for r in listed}
            self.assertEqual(by_date["2026-11-28"]["overview"], "legacy overview")
            self.assertEqual(by_date["2026-11-29"]["overview"], "dated preferred")

            dailies = load_daily_digests(cfg, date(2026, 11, 28), date(2026, 11, 29))
            self.assertEqual([d["overview"] for d in dailies], ["legacy overview", "dated preferred"])

            store = KnowledgeStore(cfg, embedder=FakeEmbedder(), persist_dir=root / "data" / "chroma")
            res = store.index_existing_reports()
            self.assertEqual(res["files"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
