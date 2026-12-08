"""日报主流程：run_daily() 供 CLI 与桌宠调用。"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from ..collect.collector import collect
from ..collect.models import Item
from ..config import Config, load_config
from .render import render
from .summarize import SECTIONS, Pick, dedupe, filter_muted, judge, match_interests, trim, write_top

log = logging.getLogger(__name__)

ProgressCB = Callable[[str], None]

SIGNAL_FMT = {
    "points": "▲{}", "upvotes": "👍{}", "stars_today": "⭐+{}", "likes": "♥{}",
}

FALLBACK_SECTION = {
    "arXiv": "paper", "HF Daily Papers": "paper",
    "GitHub Trending": "opensource", "HF Trending Models": "opensource",
}


@dataclass
class DailyResult:
    md_path: Path
    html_path: Path
    json_path: Path
    skipped: bool          # 当天已存在而跳过
    llm_used: bool
    error: str | None = None
    indexed_items: int = 0


def report_paths(cfg: Config, day: date, *, create: bool = False) -> tuple[Path, Path, Path]:
    s = day.isoformat()
    d = cfg.data_dir / "reports" / s
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d / f"{s}.md", d / f"{s}.html", d / f"{s}.json"


def find_daily_report_paths(cfg: Config, day: date) -> tuple[Path, Path, Path]:
    """优先返回按日期归档的子目录路径；若仅存在旧版平铺文件则兼容返回旧路径。"""
    md_p, html_p, json_p = report_paths(cfg, day, create=False)
    if md_p.exists() or html_p.exists() or json_p.exists():
        return md_p, html_p, json_p
    s = day.isoformat()
    legacy_dir = cfg.data_dir / "reports"
    l_md, l_html, l_json = legacy_dir / f"{s}.md", legacy_dir / f"{s}.html", legacy_dir / f"{s}.json"
    if l_md.exists() or l_html.exists() or l_json.exists():
        return l_md, l_html, l_json
    return md_p, html_p, json_p


def needs_daily_report(cfg: Config, day: date | None = None) -> bool:
    """判断指定日期（默认今天）是否仍需生成日报。与 run_daily(force=False) 跳过逻辑保持一致。"""
    day = day or date.today()
    md_p, html_p, json_p = find_daily_report_paths(cfg, day)
    if not (md_p.exists() and html_p.exists()):
        return True
    llm_used = True
    if json_p.exists():
        try:
            llm_used = json.loads(json_p.read_text(encoding="utf-8")).get("llm_used", True)
        except Exception:  # noqa: BLE001
            llm_used = True
    from ..llm import has_profile_key

    if llm_used or not has_profile_key(cfg, "digest"):
        return False
    return True


def list_reports(cfg: Config) -> list[dict]:
    """扫描历史日报与周期复盘报告（支持按日期/周期子目录与旧版平铺文件），按时间倒序返回摘要列表。"""
    d = cfg.data_dir / "reports"
    if not d.exists():
        return []

    by_slug: dict[str, Path] = {}
    for html_p in sorted(d.glob("*.html")):
        by_slug[html_p.stem] = html_p
    # 子目录归档优先覆盖同 slug 旧版平铺文件
    for html_p in sorted(d.glob("*/*.html")):
        by_slug[html_p.stem] = html_p

    out: list[dict] = []
    for day_str, html_p in by_slug.items():
        md_p = html_p.with_suffix(".md")
        json_p = html_p.with_suffix(".json")
        meta: dict = {}
        if json_p.exists():
            try:
                meta = json.loads(json_p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        kind = str(meta.get("kind") or ("weekly" if day_str.startswith("weekly-") else "monthly" if day_str.startswith("monthly-") else "custom" if day_str.startswith("period-") else "daily"))
        rep_date = str(meta.get("date") or day_str)
        label = str(meta.get("period_label") or day_str)
        out.append({
            "date": rep_date,
            "slug": day_str,
            "kind": kind,
            "label": label,
            "md_path": md_p,
            "html_path": html_p,
            "json_path": json_p,
            "overview": meta.get("overview", ""),
            "moss_comment": meta.get("moss_comment", ""),
            "llm_used": meta.get("llm_used", True),
            "selected": (meta.get("stats") or {}).get("selected", 0),
            "_sort_key": (rep_date, 1 if kind != "daily" else 0, day_str),
        })
    out.sort(key=lambda r: r["_sort_key"], reverse=True)
    return out


def _signals(it: Item) -> str:
    return " ".join(fmt.format(it.extra[k]) for k, fmt in SIGNAL_FMT.items() if it.extra.get(k))


def _entry(it: Item, p: Pick | None = None, analysis: str = "", interests: list[str] | None = None) -> dict:
    section = p.section if p else FALLBACK_SECTION.get(it.source, "industry")
    return {
        "id": it.id, "title": it.title, "url": it.url, "source": it.source,
        "published": it.published, "signals": _signals(it), "extra": it.extra,
        "title_zh": p.title_zh if p else "", "summary_zh": p.summary_zh if p else "",
        "score": p.score if p else None, "dup_ids": p.dup_ids if p else [],
        "section": section, "section_name": SECTIONS[section].split(" ", 1)[1],
        "analysis": analysis,
        "interests": list(interests or []),
    }


def build_digest(cfg: Config, day: date, progress: ProgressCB = lambda s: None) -> dict:
    progress("正在抓取各信息源…")
    items, status = collect(cfg)
    raw_dir = cfg.data_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / f"{day.isoformat()}.json").write_text(
        json.dumps({"items": [i.to_dict() for i in items], "sources": status}, ensure_ascii=False, indent=1),
        encoding="utf-8")

    uniq = dedupe(items)
    interest_kws = [str(k).strip() for k in (cfg.get_path("digest.interest_keywords", []) or []) if str(k).strip()]
    mute_kws = [str(k).strip() for k in (cfg.get_path("digest.mute_keywords", []) or []) if str(k).strip()]
    filtered, muted_cnt = filter_muted(uniq, mute_kws)
    candidates = trim(filtered, cfg.get_path("digest.max_items_to_llm", 320), interest_keywords=interest_kws)
    by_id = {i.id: i for i in candidates}
    top_n = cfg.get_path("digest.top_n", 5)
    per_sec = cfg.get_path("digest.max_per_section", 8)
    model = cfg.get_path("llm.model", "gemini-flash-latest")

    digest: dict = {
        "date": day.isoformat(),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": None, "llm_used": False, "error": None,
        "overview": "", "moss_comment": "", "top": [], "sections": [],
        "sources": status,
        "stats": {"fetched": len(items), "deduped": len(uniq), "muted": muted_cnt, "selected": 0,
                  "sources_ok": sum(s["ok"] for s in status), "sources_total": len(status)},
    }

    def _entry_interests(it: Item, p: Pick | None = None) -> list[str]:
        blob = f"{it.title} {it.summary} {p.title_zh if p else ''} {p.summary_zh if p else ''}"
        return match_interests(blob, interest_kws)

    picks: list[Pick] = []
    try:
        from ..llm import create_llm
        llm = create_llm(cfg, task="digest")
        progress(f"{cfg.get_path('persona.name', 'MOSS')} 正在阅读 {len(candidates)} 条资讯…")
        picks = judge(llm, candidates, max_keep=top_n + per_sec * len(SECTIONS), interest_keywords=interest_kws)
        top_picks = picks[:top_n]
        progress("正在撰写今日头条解读…")
        top_res = write_top(llm, [(p, by_id[p.id]) for p in top_picks], cfg)
        analyses = {t.id: t.analysis for t in top_res.top}
        digest.update(model=llm.model, llm_used=True, overview=top_res.overview, moss_comment=top_res.moss_comment)
        digest["top"] = [
            _entry(by_id[p.id], p, analyses.get(p.id, ""), _entry_interests(by_id[p.id], p))
            for p in top_picks
        ]
        rest = picks[top_n:]
        for key, name in SECTIONS.items():
            entries = [
                _entry(by_id[p.id], p, interests=_entry_interests(by_id[p.id], p))
                for p in rest if p.section == key
            ][:per_sec]
            digest["sections"].append({"key": key, "name": name, "entries": entries})
    except Exception as e:  # noqa: BLE001 LLM 不可用时降级为原始列表
        log.error("LLM 阶段失败，降级为原始资讯列表: %s", e)
        digest["error"] = f"AI 总结不可用（{e}），以下为未经筛选的原始资讯。"
        for key, name in SECTIONS.items():
            entries = [
                _entry(i, interests=_entry_interests(i))
                for i in candidates if FALLBACK_SECTION.get(i.source, "industry") == key
            ][:per_sec * 2]
            digest["sections"].append({"key": key, "name": name, "entries": entries})

    digest["stats"]["selected"] = len(digest["top"]) + sum(len(s["entries"]) for s in digest["sections"])
    return digest


def run_daily(force: bool = False, day: date | None = None, cfg: Config | None = None,
              progress: ProgressCB = lambda s: None) -> DailyResult:
    cfg = cfg or load_config()
    day = day or date.today()
    if not force and not needs_daily_report(cfg, day):
        md_p, html_p, json_p = find_daily_report_paths(cfg, day)
        llm_used = True
        if json_p.exists():
            llm_used = json.loads(json_p.read_text(encoding="utf-8")).get("llm_used", True)
        return DailyResult(md_p, html_p, json_p, skipped=True, llm_used=llm_used)

    md_p, html_p, json_p = report_paths(cfg, day, create=True)

    digest = build_digest(cfg, day, progress)
    progress("正在排版报告…")
    md, html = render(digest, cfg)
    md_p.write_text(md, encoding="utf-8")
    html_p.write_text(html, encoding="utf-8")
    json_p.write_text(json.dumps(digest, ensure_ascii=False, indent=1), encoding="utf-8")

    indexed = 0
    if cfg.get_path("knowledge.auto_index_daily", True) and cfg.api_key:
        try:
            progress("正在写入本地知识库…")
            from ..knowledge.chroma_store import KnowledgeStore
            counts = KnowledgeStore(cfg).index_digest(digest, report_path=html_p)
            indexed = counts["news"] + counts["reports"]
        except Exception as e:  # noqa: BLE001 入库失败不影响日报产出
            log.warning("日报写入本地知识库失败: %s", e)

    progress("完成")
    return DailyResult(
        md_p, html_p, json_p,
        skipped=False, llm_used=digest["llm_used"], error=digest["error"], indexed_items=indexed,
    )
