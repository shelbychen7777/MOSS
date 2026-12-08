"""本地 ChromaDB 向量存储：管理 news / reports / memories 三个集合。"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import chromadb
from chromadb.config import Settings

from ..config import Config
from .embed import GeminiEmbedder

log = logging.getLogger(__name__)

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def date_to_int(day_str: str | None) -> int:
    if not day_str:
        return 0
    m = _DATE_RE.match(day_str.strip())
    if not m:
        return 0
    return int(f"{m.group(1)}{m.group(2)}{m.group(3)}")


def clean_metadata(meta: dict[str, Any]) -> dict[str, str | int | float | bool]:
    """确保所有元数据值均为 ChromaDB 允许的基本类型，不含 None。"""
    out: dict[str, str | int | float | bool] = {}
    for k, v in meta.items():
        if v is None:
            continue
        if isinstance(v, (bool, int, float, str)):
            out[k] = v
        else:
            out[k] = str(v)
    return out


def build_where(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    section: str | None = None,
    source: str | None = None,
) -> dict[str, Any] | None:
    clauses: list[dict[str, Any]] = []
    df = date_to_int(date_from)
    dt = date_to_int(date_to)
    if df > 0:
        clauses.append({"date_int": {"$gte": df}})
    if dt > 0:
        clauses.append({"date_int": {"$lte": dt}})
    if section and section != "all":
        clauses.append({"section": section})
    if source:
        clauses.append({"source": source})
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


class KnowledgeStore:
    def __init__(
        self,
        cfg: Config,
        *,
        embedder: Any = None,
        persist_dir: Path | None = None,
    ):
        self.cfg = cfg
        self._embedder = embedder
        self.persist_dir = persist_dir or (cfg.data_dir / "chroma")
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(
            path=str(self.persist_dir),
            settings=Settings(anonymized_telemetry=False),
        )
        col_meta = {"hnsw:space": "cosine"}
        self.news = self.client.get_or_create_collection("news", metadata=col_meta)
        self.reports = self.client.get_or_create_collection("reports", metadata=col_meta)
        self.memories = self.client.get_or_create_collection("memories", metadata=col_meta)
        self._collections = {
            "news": self.news,
            "reports": self.reports,
            "memories": self.memories,
        }

    @property
    def embedder(self) -> GeminiEmbedder:
        if self._embedder is None:
            self._embedder = GeminiEmbedder(self.cfg)
        return self._embedder

    def _upsert(
        self,
        collection_name: str,
        ids: list[str],
        texts: list[str],
        metadatas: list[dict[str, Any]],
    ) -> int:
        if not ids:
            return 0
        col = self._collections[collection_name]
        vectors = self.embedder.embed_documents(texts)
        cleaned_meta = [clean_metadata(m) for m in metadatas]
        col.upsert(ids=ids, documents=texts, metadatas=cleaned_meta, embeddings=vectors)
        return len(ids)

    # ---------------------------------------------------------------- 日报入库
    def index_digest(self, digest: dict, *, report_path: Path | None = None) -> dict[str, int]:
        day = str(digest.get("date") or datetime.now().date().isoformat())
        d_int = date_to_int(day)

        news_ids: list[str] = []
        news_texts: list[str] = []
        news_metas: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        def add_entry(e: dict, is_top: bool) -> None:
            eid = str(e.get("id") or "")
            if not eid or eid in seen_ids:
                return
            seen_ids.add(eid)
            text = "\n".join(
                p for p in (
                    e.get("title_zh"),
                    e.get("title"),
                    e.get("summary_zh"),
                    e.get("analysis"),
                ) if p
            ).strip()
            if not text:
                return
            news_ids.append(f"news:{day}:{eid}")
            news_texts.append(text)
            news_metas.append({
                "date": day,
                "date_int": d_int,
                "section": str(e.get("section") or "industry"),
                "section_name": str(e.get("section_name") or ""),
                "source": str(e.get("source") or ""),
                "title": str(e.get("title_zh") or e.get("title") or ""),
                "url": str(e.get("url") or ""),
                "is_top": bool(is_top),
                "score": int(e.get("score") or 0),
                "origin": "daily",
            })

        for e in digest.get("top") or []:
            add_entry(e, True)
        for sec in digest.get("sections") or []:
            for e in sec.get("entries") or []:
                add_entry(e, False)

        rep_ids: list[str] = []
        rep_texts: list[str] = []
        rep_metas: list[dict[str, Any]] = []
        fp_str = str(report_path.resolve()) if report_path else ""

        overview = "\n".join(
            p for p in (digest.get("overview"), digest.get("moss_comment")) if p
        ).strip()
        if overview:
            rep_ids.append(f"report:{day}:overview")
            rep_texts.append(f"{day} AI 科技日报今日速览：\n{overview}")
            rep_metas.append({
                "date": day,
                "date_int": d_int,
                "section": "overview",
                "source": "MOSS日报",
                "title": f"{day} AI 科技日报 · 今日速览",
                "file_path": fp_str,
                "file_type": "report",
                "origin": "daily",
                "chunk_index": 0,
            })

        for sec in digest.get("sections") or []:
            entries = sec.get("entries") or []
            if not entries:
                continue
            lines = [f"- {e.get('title_zh') or e.get('title')}：{e.get('summary_zh') or ''}" for e in entries]
            sec_key = str(sec.get("key") or "industry")
            sec_name = str(sec.get("name") or sec_key)
            rep_ids.append(f"report:{day}:sec:{sec_key}")
            rep_texts.append(f"{day} {sec_name}\n" + "\n".join(lines))
            rep_metas.append({
                "date": day,
                "date_int": d_int,
                "section": sec_key,
                "source": "MOSS日报",
                "title": f"{day} {sec_name}",
                "file_path": fp_str,
                "file_type": "report",
                "origin": "daily",
                "chunk_index": 0,
            })

        n_news = self._upsert("news", news_ids, news_texts, news_metas)
        n_rep = self._upsert("reports", rep_ids, rep_texts, rep_metas)
        return {"news": n_news, "reports": n_rep}

    def index_existing_reports(self, progress: Callable[[str], None] = lambda s: None) -> dict[str, int]:
        reports_dir = self.cfg.data_dir / "reports"
        if not reports_dir.exists():
            return {"files": 0, "news": 0, "reports": 0}
        by_stem: dict[str, Path] = {}
        for jf in sorted(reports_dir.glob("*.json")):
            by_stem[jf.stem] = jf
        for jf in sorted(reports_dir.glob("*/*.json")):
            by_stem[jf.stem] = jf
        json_files = [by_stem[k] for k in sorted(by_stem)]
        total_news = 0
        total_reports = 0
        for jf in json_files:
            progress(f"正在入库日报 {jf.stem}…")
            digest = json.loads(jf.read_text(encoding="utf-8"))
            html_p = jf.with_suffix(".html")
            counts = self.index_digest(digest, report_path=html_p if html_p.exists() else None)
            total_news += counts["news"]
            total_reports += counts["reports"]
        return {"files": len(json_files), "news": total_news, "reports": total_reports}

    # ---------------------------------------------------------------- 历史文件切片管理
    def delete_imported_file(self, file_path: str) -> int:
        existing = self.reports.get(where={"file_path": file_path}, include=[])
        ids = existing.get("ids") or []
        if ids:
            self.reports.delete(ids=ids)
        return len(ids)

    def upsert_report_chunks(self, file_path: str, chunks: list[dict[str, Any]]) -> int:
        self.delete_imported_file(file_path)
        if not chunks:
            return 0
        ids = [str(c["id"]) for c in chunks]
        texts = [str(c["text"]) for c in chunks]
        metas = [dict(c["metadata"]) for c in chunks]
        return self._upsert("reports", ids, texts, metas)

    # ---------------------------------------------------------------- 检索
    def search(
        self,
        query: str,
        *,
        collections: tuple[str, ...] = ("news", "reports"),
        top_k: int = 8,
        date_from: str | None = None,
        date_to: str | None = None,
        section: str | None = None,
        source: str | None = None,
    ) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        qvec = self.embedder.embed_query(query)
        where = build_where(date_from=date_from, date_to=date_to, section=section, source=source)

        hits: list[dict[str, Any]] = []
        for col_name in collections:
            col = self._collections.get(col_name)
            if col is None:
                continue
            count = col.count()
            if count == 0:
                continue
            n_results = min(top_k, count)
            kw: dict[str, Any] = {
                "query_embeddings": [qvec],
                "n_results": n_results,
                "include": ["documents", "metadatas", "distances"],
            }
            if where is not None:
                kw["where"] = where
            try:
                res = col.query(**kw)
            except Exception as e:  # noqa: BLE001 (如 where 过滤后无结果)
                log.debug("集合 %s 检索异常（可能无匹配元数据）: %s", col_name, e)
                continue

            ids = (res.get("ids") or [[]])[0]
            docs = (res.get("documents") or [[]])[0]
            metas = (res.get("metadatas") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]
            for rid, doc, meta, dist in zip(ids, docs, metas, dists):
                sim = round(max(0.0, 1.0 - float(dist)), 4)
                hits.append({
                    "id": rid,
                    "collection": col_name,
                    "score": sim,
                    "text": doc or "",
                    "metadata": meta or {},
                })

        hits.sort(key=lambda h: h["score"], reverse=True)
        return hits[:top_k]

    # ---------------------------------------------------------------- 长期记忆基础接口（供阶段 4 使用）
    def add_memory(self, mem_id: str, text: str, *, kind: str = "fact", importance: int = 5) -> None:
        now = datetime.now()
        meta = {
            "date": now.date().isoformat(),
            "date_int": date_to_int(now.date().isoformat()),
            "kind": kind,
            "importance": int(importance),
            "created_at": now.isoformat(timespec="seconds"),
        }
        self._upsert("memories", [mem_id], [text], [meta])

    def update_memory(
        self,
        mem_id: str,
        text: str,
        *,
        kind: str = "fact",
        importance: int = 5,
        created_at: str | None = None,
    ) -> None:
        now = datetime.now()
        if created_at is None:
            try:
                existing = self.memories.get(ids=[mem_id], include=["metadatas"])
                metas = existing.get("metadatas") or []
                if metas and metas[0]:
                    created_at = str(metas[0].get("created_at") or "")
            except Exception:  # noqa: BLE001
                created_at = ""
        meta = {
            "date": now.date().isoformat(),
            "date_int": date_to_int(now.date().isoformat()),
            "kind": kind,
            "importance": int(importance),
            "created_at": created_at or now.isoformat(timespec="seconds"),
            "updated_at": now.isoformat(timespec="seconds"),
        }
        self._upsert("memories", [mem_id], [text], [meta])

    def search_memories(self, query: str, top_k: int = 6) -> list[dict[str, Any]]:
        return self.search(query, collections=("memories",), top_k=top_k)

    def list_memories(self, limit: int = 200) -> list[dict[str, Any]]:
        count = self.memories.count()
        if count == 0:
            return []
        res = self.memories.get(limit=min(limit, count), include=["documents", "metadatas"])
        out = []
        for mid, doc, meta in zip(res.get("ids") or [], res.get("documents") or [], res.get("metadatas") or []):
            out.append({"id": mid, "text": doc or "", "metadata": meta or {}})
        out.sort(key=lambda m: (m["metadata"].get("created_at", "")), reverse=True)
        return out

    def delete_memory(self, mem_id: str) -> None:
        self.memories.delete(ids=[mem_id])

    # ---------------------------------------------------------------- 统计
    def stats(self) -> dict[str, int]:
        imported_paths: set[str] = set()
        if self.reports.count() > 0:
            res = self.reports.get(where={"origin": "import"}, include=["metadatas"])
            for m in res.get("metadatas") or []:
                if m and m.get("file_path"):
                    imported_paths.add(str(m["file_path"]))
        return {
            "news": self.news.count(),
            "reports": self.reports.count(),
            "memories": self.memories.count(),
            "imported_files": len(imported_paths),
        }
