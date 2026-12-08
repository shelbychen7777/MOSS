"""对话工具集：今日日报、历史向量检索、Google 联网搜索、长期记忆检索。"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from typing import Any, Callable

from google.genai import types

from ..config import Config
from ..knowledge.chroma_store import KnowledgeStore

log = logging.getLogger(__name__)

TOOL_LABELS: dict[str, str] = {
    "get_today_report": "📰 正在翻看今日日报…",
    "search_history": "📚 正在检索历史知识库…",
    "web_search": "🌐 正在联网搜索…",
    "fetch_webpage": "🌐 正在读取网页内容…",
    "recall_memory": "🧠 正在翻找长期记忆…",
}


class AgentToolbox:
    def __init__(self, cfg: Config, store: KnowledgeStore, llm_factory: Callable[[], Any]):
        self.cfg = cfg
        self.store = store
        self._llm_factory = llm_factory

    def tool_spec(self) -> types.Tool:
        decls = [
            types.FunctionDeclaration(
                name="get_today_report",
                description="读取今日（或最近一次）AI 科技日报的内容、头条解读及当日原始抓取条目。",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "include_raw": types.Schema(
                            type=types.Type.BOOLEAN,
                            description="是否附带搜索当日未入选日报的原始抓取条目（默认 false）",
                        ),
                        "keyword": types.Schema(
                            type=types.Type.STRING,
                            description="可选关键词，用于过滤当日原始条目",
                        ),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="search_history",
                description="从本地向量知识库中语义检索历史 AI 资讯、过往日报以及 B0SS 导入的文档（支持日期范围与板块过滤）。",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "query": types.Schema(type=types.Type.STRING, description="检索关键词或自然语言问题"),
                        "date_from": types.Schema(type=types.Type.STRING, description="可选起始日期 YYYY-MM-DD"),
                        "date_to": types.Schema(type=types.Type.STRING, description="可选结束日期 YYYY-MM-DD"),
                        "section": types.Schema(
                            type=types.Type.STRING,
                            description="可选板块：model | product | opensource | paper | industry | imported",
                        ),
                        "top_k": types.Schema(type=types.Type.INTEGER, description="返回条数，默认 6"),
                    },
                    required=["query"],
                ),
            ),
            types.FunctionDeclaration(
                name="web_search",
                description="使用 Google 搜索联网查询实时新闻、最新开源项目、官方发布或本地库里没有的外部事实。",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "query": types.Schema(type=types.Type.STRING, description="要联网搜索的问题或关键词"),
                    },
                    required=["query"],
                ),
            ),
                types.FunctionDeclaration(
                    name="recall_memory",
                    description="从长期记忆库中回忆关于 B0SS 的偏好、项目背景、工作习惯等个人信息。",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "query": types.Schema(type=types.Type.STRING, description="回忆主题或关键词"),
                            "top_k": types.Schema(type=types.Type.INTEGER, description="返回条数，默认 5"),
                        },
                        required=["query"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="fetch_webpage",
                    description="抓取并提取指定 http/https 网页链接的标题与正文内容，用于阅读或总结用户发来的链接。",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "url": types.Schema(type=types.Type.STRING, description="完整的 http:// 或 https:// 网页地址"),
                        },
                        required=["url"],
                    ),
                ),
            ]
        return types.Tool(function_declarations=decls)

    def tool_specs(self) -> list[dict[str, Any]]:
        """Provider-neutral JSON-schema tool definitions for BaseLLMProvider.chat_step."""
        return [
            {
                "name": "get_today_report",
                "description": "读取今日（或最近一次）AI 科技日报的内容、头条解读及当日原始抓取条目。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "include_raw": {
                            "type": "boolean",
                            "description": "是否附带搜索当日未入选日报的原始抓取条目（默认 false）",
                        },
                        "keyword": {
                            "type": "string",
                            "description": "可选关键词，用于过滤当日原始条目",
                        },
                    },
                },
            },
            {
                "name": "search_history",
                "description": "从本地向量知识库中语义检索历史 AI 资讯、过往日报以及 B0SS 导入的文档（支持日期范围与板块过滤）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "检索关键词或自然语言问题"},
                        "date_from": {"type": "string", "description": "可选起始日期 YYYY-MM-DD"},
                        "date_to": {"type": "string", "description": "可选结束日期 YYYY-MM-DD"},
                        "section": {
                            "type": "string",
                            "description": "可选板块：model | product | opensource | paper | industry | imported",
                        },
                        "top_k": {"type": "integer", "description": "返回条数，默认 6"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "web_search",
                "description": "联网查询实时新闻、最新开源项目、官方发布或本地库里没有的外部事实。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "要联网搜索的问题或关键词"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "fetch_webpage",
                "description": "抓取并提取指定 http/https 网页链接的标题与正文内容，用于阅读或总结用户发来的链接。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "完整的 http:// 或 https:// 网页地址"},
                    },
                    "required": ["url"],
                },
            },
            {
                "name": "recall_memory",
                "description": "从长期记忆库中回忆关于 B0SS 的偏好、项目背景、工作习惯等个人信息。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "回忆主题或关键词"},
                        "top_k": {"type": "integer", "description": "返回条数，默认 5"},
                    },
                    "required": ["query"],
                },
            },
        ]

    def dispatch(self, name: str, args: dict[str, Any] | None) -> tuple[dict[str, Any], list[dict[str, str]]]:
        args = dict(args or {})
        try:
            if name == "get_today_report":
                return self._get_today_report(**args)
            if name == "search_history":
                return self._search_history(**args)
            if name == "web_search":
                return self._web_search(**args)
            if name == "fetch_webpage":
                return self._fetch_webpage(**args)
            if name == "recall_memory":
                return self._recall_memory(**args)
            return {"error": f"未知工具: {name}"}, []
        except Exception as e:  # noqa: BLE001
            log.warning("工具 %s 执行失败: %s", name, e)
            return {"error": f"{type(e).__name__}: {e}"}, []

    # ---------------------------------------------------------------- 工具实现
    def _get_today_report(
        self,
        *,
        include_raw: bool = False,
        keyword: str = "",
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        from ..digest.pipeline import find_daily_report_paths

        reports_dir = self.cfg.data_dir / "reports"
        _, _, target = find_daily_report_paths(self.cfg, date.today())
        is_today = True
        if not target.exists():
            is_today = False
            by_stem: dict[str, Path] = {}
            if reports_dir.exists():
                for jf in sorted(reports_dir.glob("*.json")):
                    by_stem[jf.stem] = jf
                for jf in sorted(reports_dir.glob("*/*.json")):
                    by_stem[jf.stem] = jf
            files = [by_stem[k] for k in sorted(by_stem)]
            if not files:
                return {"found": False, "message": "本地还没有生成过任何 AI 日报。"}, []
            target = files[-1]

        digest = json.loads(target.read_text(encoding="utf-8"))
        rep_date = str(digest.get("date") or target.stem)
        sources: list[dict[str, str]] = []

        top_list = []
        for e in digest.get("top") or []:
            top_list.append({
                "title": e.get("title_zh") or e.get("title"),
                "section": e.get("section_name"),
                "source": e.get("source"),
                "summary": e.get("summary_zh"),
                "analysis": e.get("analysis"),
                "url": e.get("url"),
            })
            if e.get("url"):
                sources.append({"title": e.get("title_zh") or e.get("title") or "", "url": e["url"]})

        sections_compact = []
        for sec in digest.get("sections") or []:
            entries = []
            for e in sec.get("entries") or []:
                entries.append({
                    "title": e.get("title_zh") or e.get("title"),
                    "summary": e.get("summary_zh"),
                    "source": e.get("source"),
                    "url": e.get("url"),
                })
            if entries:
                sections_compact.append({"name": sec.get("name"), "entries": entries})

        payload: dict[str, Any] = {
            "found": True,
            "is_today": is_today,
            "date": rep_date,
            "overview": digest.get("overview", ""),
            "moss_comment": digest.get("moss_comment", ""),
            "top": top_list,
            "sections": sections_compact,
        }

        kw = (keyword or "").strip().lower()
        if include_raw or kw:
            raw_path = self.cfg.data_dir / "raw" / f"{rep_date}.json"
            if raw_path.exists():
                raw_items = (json.loads(raw_path.read_text(encoding="utf-8")).get("items") or [])
                matched = []
                for it in raw_items:
                    blob = f"{it.get('title', '')} {it.get('summary', '')} {it.get('source', '')}".lower()
                    if not kw or kw in blob:
                        matched.append({
                            "source": it.get("source"),
                            "title": it.get("title"),
                            "summary": (it.get("summary") or "")[:200],
                            "url": it.get("url"),
                        })
                    if len(matched) >= 15:
                        break
                payload["raw_matches"] = matched

        return payload, sources[:6]

    def _search_history(
        self,
        *,
        query: str,
        date_from: str = "",
        date_to: str = "",
        section: str = "",
        top_k: int = 6,
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        hits = self.store.search(
            query,
            collections=("news", "reports"),
            top_k=max(1, min(10, int(top_k or 6))),
            date_from=date_from or None,
            date_to=date_to or None,
            section=section or None,
        )
        rows = []
        sources: list[dict[str, str]] = []
        for h in hits:
            m = h["metadata"]
            url = m.get("url") or ""
            title = m.get("title") or ""
            rows.append({
                "date": m.get("date", ""),
                "source": m.get("source", ""),
                "section": m.get("section", ""),
                "title": title,
                "score": h["score"],
                "snippet": h["text"][:360],
                "url": url,
            })
            if url:
                sources.append({"title": title or url, "url": url})
        return {"count": len(rows), "results": rows}, sources[:6]

    def _fetch_webpage(self, *, url: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
        from .reader import fetch_webpage

        res = fetch_webpage(url, self.cfg)
        if res.get("error"):
            return res, []
        title = str(res.get("title") or res.get("url") or url)
        final_url = str(res.get("url") or url)
        return res, [{"title": title, "url": final_url}]

    def _web_search(self, *, query: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
        if not self.cfg.get_path("agent.web_search_enabled", True):
            return {"enabled": False, "message": "设置中已关闭联网搜索功能。"}, []

        llm = self._llm_factory()
        if getattr(llm, "provider_name", "gemini") == "gemini":
            search_llm = llm
        else:
            from ..llm import create_gemini_search_llm
            search_llm = create_gemini_search_llm(self.cfg)

        if search_llm is None:
            from .reader import fallback_ddg_search
            res = fallback_ddg_search(query, self.cfg)
            return res, list(res.get("sources") or [])
        prompt = (
            f"请使用 Google 搜索查询以下问题，并用简体中文准确、简洁地总结关键事实（附上时间与来源）：\n{query}"
        )
        resp = search_llm.generate(
            prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.2,
            ),
        )
        sources: list[dict[str, str]] = []
        seen_urls: set[str] = set()
        if resp.candidates:
            gm = getattr(resp.candidates[0], "grounding_metadata", None)
            for ch in (getattr(gm, "grounding_chunks", None) or []):
                web = getattr(ch, "web", None)
                uri = getattr(web, "uri", None) if web else None
                title = getattr(web, "title", None) if web else None
                if uri and uri not in seen_urls:
                    seen_urls.add(uri)
                    sources.append({"title": title or uri, "url": uri})
                if len(sources) >= 6:
                    break
        return {"query": query, "summary": resp.text or "", "sources": sources}, sources

    def _recall_memory(self, *, query: str, top_k: int = 5) -> tuple[dict[str, Any], list[dict[str, str]]]:
        hits = self.store.search_memories(query, top_k=max(1, min(8, int(top_k or 5))))
        rows = [
            {
                "text": h["text"],
                "kind": (h["metadata"] or {}).get("kind", "fact"),
                "date": (h["metadata"] or {}).get("date", ""),
                "score": h["score"],
            }
            for h in hits
        ]
        return {"count": len(rows), "memories": rows}, []
