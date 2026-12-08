"""阶段 3 自动化验证测试（离线确定性假向量 + 真实 ChromaDB + 多格式导入 + UI）。"""
from __future__ import annotations

import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication
from pypdf import PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.app.dialogs import KnowledgeDialog
from moss.config import load_config
from moss.knowledge.chroma_store import KnowledgeStore, build_where, date_to_int
from moss.knowledge.importer import chunk_text, extract_date, import_path

_APP = QApplication.instance() or QApplication([])


class FakeEmbedder:
    """确定性关键词+哈希伪向量器，保证离线单元测试稳定、快速且语义可测。"""

    DIM = 64
    KEYWORDS = ("小米", "lens", "多模态", "英伟达", "芯片", "出口", "qwen", "开源", "论文", "测试", "pdf", "html")

    def _vec(self, text: str) -> list[float]:
        low = (text or "").lower()
        v = [0.0] * self.DIM
        for idx, kw in enumerate(self.KEYWORDS):
            if kw in low:
                v[idx] += 3.0
        for token in low.split():
            h = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16)
            v[16 + (h % (self.DIM - 16))] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class Phase3Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_config()

    def test_extract_date_and_chunking(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "2026-10-15.md"
            p1.write_text("# 标题\n内容", encoding="utf-8")
            self.assertEqual(extract_date(p1), "2026-10-15")

            p2 = Path(td) / "ai_report_20260901.pdf"
            p2.write_bytes(b"")
            self.assertEqual(extract_date(p2), "2026-09-01")

            p3 = Path(td) / "notes.txt"
            p3.write_text("发布日期: 2025-12-31\n正文", encoding="utf-8")
            self.assertEqual(extract_date(p3, p3.read_text(encoding="utf-8")), "2025-12-31")

        self.assertEqual(date_to_int("2026-11-30"), 20261130)
        self.assertEqual(date_to_int("bad"), 0)

        long_text = "\n\n".join(f"第{i}段：" + ("人工智能前沿进展 " * 20) for i in range(6))
        chunks = chunk_text(long_text, chunk_size=300, overlap=60)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(c) <= 300 for c in chunks))

    def test_where_builder(self) -> None:
        self.assertIsNone(build_where())
        self.assertEqual(build_where(section="model"), {"section": "model"})
        w = build_where(date_from="2026-11-01", date_to="2026-11-30", section="paper")
        self.assertIn("$and", w)
        self.assertEqual(len(w["$and"]), 3)

    def test_import_formats_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            docs = root / "hist"
            docs.mkdir()
            (docs / "2026-11-01-qwen.md").write_text(
                "# Qwen 开源笔记\n\n## 模型细节\n阿里通义开源了 Qwen 多模态视觉语言模型。",
                encoding="utf-8",
            )
            (docs / "2026-11-05-chip.html").write_text(
                "<html><head><title>芯片资讯</title></head><body><p>英伟达芯片出口管制新动态。</p></body></html>",
                encoding="utf-8",
            )
            (docs / "2026-11-10-notes.txt").write_text("小米开源端侧模型 Xiaomi-Lens-0 测试笔记。", encoding="utf-8")

            # 生成真实可读 PDF（英文 ASCII 确保 pypdf 内置字体可提取）
            pdf_path = docs / "2026-11-12-paper.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=300, height=300)
            from pypdf.generic import ContentStream, NameObject
            stream = ContentStream(None, writer)
            stream.set_data(b"BT /F1 12 Tf 20 260 Td (Xiaomi Lens multimodal PDF test report) Tj ET")
            writer.pages[0][NameObject("/Contents")] = writer._add_object(stream)
            from pypdf.generic import DictionaryObject
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            writer.pages[0][NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
            })
            with open(pdf_path, "wb") as f:
                writer.write(f)

            store = KnowledgeStore(self.cfg, embedder=FakeEmbedder(), persist_dir=root / "chroma")
            res1 = import_path(store, docs, cfg=self.cfg)
            self.assertEqual(res1.files_scanned, 4)
            self.assertEqual(res1.files_imported, 4)
            self.assertEqual(res1.errors, [])
            self.assertGreaterEqual(res1.chunks_added, 4)
            count1 = store.stats()["reports"]

            # 重复导入不应产生重复切片
            res2 = import_path(store, docs, cfg=self.cfg)
            self.assertEqual(res2.files_imported, 4)
            self.assertEqual(store.stats()["reports"], count1)
            self.assertEqual(store.stats()["imported_files"], 4)

            # 检索与日期范围过滤
            hits = store.search("小米 lens 多模态", collections=("reports",), date_from="2026-11-08", date_to="2026-11-15")
            self.assertGreater(len(hits), 0)
            self.assertTrue(all("2026-11-01" != h["metadata"]["date"] for h in hits))

            # 删除单文件测试
            removed = store.delete_imported_file(str((docs / "2026-11-10-notes.txt").resolve()))
            self.assertGreaterEqual(removed, 1)
            self.assertEqual(store.stats()["imported_files"], 3)

    def test_index_digest_and_search(self) -> None:
        report_json = Path("D:/MyPet/data/reports/2026-11-30/2026-11-30.json")
        self.assertTrue(report_json.exists())
        digest = json.loads(report_json.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            store = KnowledgeStore(self.cfg, embedder=FakeEmbedder(), persist_dir=Path(td) / "chroma")
            counts = store.index_digest(digest, report_path=report_json.with_suffix(".html"))
            self.assertGreater(counts["news"], 10)
            self.assertGreater(counts["reports"], 1)

            hits = store.search("英伟达 芯片 出口", date_from="2026-11-30", date_to="2026-11-30")
            self.assertGreater(len(hits), 0)

            empty_hits = store.search("英伟达 芯片", date_from="2026-12-01", date_to="2026-12-31")
            self.assertEqual(empty_hits, [])

            # 长期记忆基础 CRUD
            store.add_memory("mem:1", "B0SS 喜欢开源多模态模型", kind="preference", importance=8)
            self.assertEqual(store.stats()["memories"], 1)
            mems = store.search_memories("多模态")
            self.assertEqual(len(mems), 1)
            store.delete_memory("mem:1")
            self.assertEqual(store.stats()["memories"], 0)

    def test_knowledge_dialog_instantiates(self) -> None:
        dlg = KnowledgeDialog(self.cfg)
        dlg.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
