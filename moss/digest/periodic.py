"""手动周报 / 月报 / 自定义日期范围 AI 趋势复盘生成器。

CLI 用法：python -m moss.digest.periodic --kind weekly|monthly|custom [--from YYYY-MM-DD --to YYYY-MM-DD] [--open]
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import logging
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

from ..config import Config, load_config

log = logging.getLogger(__name__)
ProgressCB = Callable[[str], None]
_DAILY_STEM_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})$")


@dataclass
class PeriodicResult:
    slug: str
    kind: str
    period_label: str
    md_path: Path
    html_path: Path
    json_path: Path
    days_covered: int
    indexed_chunks: int = 0


class TrendHighlight(BaseModel):
    theme: str = Field(description="本期核心趋势主题标题，10-24字")
    summary: str = Field(description="趋势深度归纳与脉络，80-160字中文")
    key_events: list[str] = Field(default_factory=list, description="支撑该趋势的 2-4 条关键事件")


class PeriodicReportResult(BaseModel):
    title: str = Field(description="简洁有力的本期报告标题")
    overview: str = Field(description="本期 AI 科技圈整体复盘速览，3-4 句中文")
    moss_comment: str = Field(description="MOSS 给用户的俏皮周期点评，按指令称呼用户")
    trends: list[TrendHighlight] = Field(description="提炼出的 3-5 条主线趋势")
    top_models_oss: list[str] = Field(default_factory=list, description="本期最值得记住的模型与开源项目盘点（带简述）")
    industry_shifts: list[str] = Field(default_factory=list, description="本期行业格局、算力硬件、政策与融资动向")
    outlook: str = Field(description="下一阶段值得关注的风向与建议，80-150字中文")


PERIODIC_SYSTEM = """你是 MOSS，戴圆眼镜的白色小机器人，B0SS 的专属 AI 科技情报分析师。
请基于多日日报数据撰写结构化的周期趋势复盘（周报/月报）。
要求：
1. 站在跨天视角归纳主线趋势，不要简单逐日流水账。
2. 所有提到的模型、公司、事件必须来自输入的日报资料，绝不编造虚构事实。
3. 简体中文输出，专有名词保留英文原文，点评处称呼用户为 B0SS。"""


def load_daily_digests(cfg: Config, date_from: date, date_to: date) -> list[dict]:
    """严格只读取 YYYY-MM-DD.json 日报（兼容日期子目录与旧版平铺），排除周报/月报文件。"""
    rep_dir = cfg.data_dir / "reports"
    if not rep_dir.exists():
        return []
    by_day: dict[date, Path] = {}
    candidates = [*sorted(rep_dir.glob("*.json")), *sorted(rep_dir.glob("*/*.json"))]
    for jf in candidates:
        m = _DAILY_STEM_RE.match(jf.stem)
        if not m:
            continue
        try:
            d = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        if date_from <= d <= date_to:
            by_day[d] = jf

    out: list[dict] = []
    for d in sorted(by_day):
        jf = by_day[d]
        try:
            out.append(json.loads(jf.read_text(encoding="utf-8")))
        except Exception as e:  # noqa: BLE001
            log.warning("读取日报 %s 失败: %s", jf, e)
    return out


def make_period_slug(kind: str, date_from: date, date_to: date) -> tuple[str, str]:
    if kind == "weekly":
        iso_y, iso_w, _ = date_to.isocalendar()
        return f"weekly-{iso_y}-W{iso_w:02d}", f"周报 · {date_from.isoformat()} ~ {date_to.isoformat()}"
    if kind == "monthly":
        return f"monthly-{date_to.strftime('%Y-%m')}", f"月报 · {date_to.strftime('%Y年%m月')}"
    return f"period-{date_from.isoformat()}_{date_to.isoformat()}", f"趋势复盘 · {date_from.isoformat()} ~ {date_to.isoformat()}"


def _build_corpus(digests: list[dict]) -> str:
    blocks: list[str] = []
    for d in digests:
        day = d.get("date", "?")
        lines = [f"=== {day} ==="]
        if d.get("overview"):
            lines.append(f"速览：{d['overview']}")
        for idx, e in enumerate(d.get("top") or [], start=1):
            t = e.get("title_zh") or e.get("title") or ""
            body = e.get("analysis") or e.get("summary_zh") or ""
            lines.append(f"[头条{idx}][{e.get('section_name', '')}]({e.get('source', '')}) {t}：{body[:180]}")
        for sec in d.get("sections") or []:
            for e in (sec.get("entries") or [])[:6]:
                t = e.get("title_zh") or e.get("title") or ""
                s = e.get("summary_zh") or ""
                lines.append(f"[{sec.get('name', '')}]({e.get('source', '')}) {t}" + (f"：{s[:100]}" if s else ""))
        blocks.append("\n".join(lines))
    # 防止超长上下文，保留约 28000 字符内
    return "\n\n".join(blocks)[:28000]


def render_periodic_md(report: dict, cfg: Config) -> str:
    name = cfg.get_path("persona.name", "MOSS")
    lines = [
        f"# {name} · {report['title']}",
        "",
        f"> **{report['period_label']}**（汇总 {report['days_covered']} 天日报）",
        ">",
        f"> **本期速览**：{report['overview']}",
        ">",
        f"> 🤖 **{name}**：{report['moss_comment']}",
        "",
        "## 📈 核心趋势脉络",
        "",
    ]
    for idx, t in enumerate(report.get("trends") or [], start=1):
        lines.append(f"### {idx}. {t['theme']}")
        lines.append("")
        lines.append(t["summary"])
        for ev in t.get("key_events") or []:
            lines.append(f"- {ev}")
        lines.append("")

    if report.get("top_models_oss"):
        lines.append("## 🧠 重点模型与开源盘点")
        lines.append("")
        for item in report["top_models_oss"]:
            lines.append(f"- {item}")
        lines.append("")

    if report.get("industry_shifts"):
        lines.append("## 💼 行业与算力风向")
        lines.append("")
        for item in report["industry_shifts"]:
            lines.append(f"- {item}")
        lines.append("")

    if report.get("outlook"):
        lines.extend(["## 🔭 下阶段展望", "", report["outlook"], ""])

    lines.extend([
        "---",
        f"<sub>区间 {report['date_from']} ~ {report['date_to']} · 覆盖 {report['days_covered']} 天 · "
        f"模型 {report.get('model') or '无'} · 生成于 {report['generated_at']}</sub>",
    ])
    return "\n".join(lines) + "\n"


def render_periodic_html(report: dict, cfg: Config) -> str:
    esc = html_lib.escape
    name = esc(cfg.get_path("persona.name", "MOSS"))
    user = esc(cfg.get_path("persona.user_title", "B0SS"))
    trends_html = ""
    for idx, t in enumerate(report.get("trends") or [], start=1):
        evs = "".join(f"<li>{esc(ev)}</li>" for ev in (t.get("key_events") or []))
        trends_html += (
            f"<div class='card'><h3>{idx}. {esc(t['theme'])}</h3>"
            f"<p>{esc(t['summary'])}</p>"
            + (f"<ul>{evs}</ul>" if evs else "")
            + "</div>"
        )
    models_html = "".join(f"<li>{esc(x)}</li>" for x in (report.get("top_models_oss") or []))
    ind_html = "".join(f"<li>{esc(x)}</li>" for x in (report.get("industry_shifts") or []))
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} · {esc(report['title'])}</title>
<style>
  body {{ margin:0; background:#f6f7fb; color:#1f2330; font:15px/1.75 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif; }}
  .wrap {{ max-width:860px; margin:0 auto; padding:32px 20px 60px; }}
  .card {{ background:#fff; border:1px solid #e6e8f0; border-radius:14px; padding:18px 22px; margin:14px 0; }}
  .overview {{ background:#eef1ff; border-color:transparent; }}
  h1 {{ margin:0 0 4px; font-size:24px; }}
  h2 {{ font-size:18px; margin:28px 0 8px; }}
  h3 {{ margin:0 0 8px; font-size:16.5px; color:#2563eb; }}
  .sub {{ color:#6b7280; font-size:13px; margin-bottom:18px; }}
  .moss {{ margin-top:10px; padding-top:10px; border-top:1px dashed #c7d2fe; }}
  footer {{ color:#6b7280; font-size:12px; text-align:center; margin-top:36px; }}
</style>
</head>
<body><div class="wrap">
  <h1>📊 {esc(report['title'])}</h1>
  <div class="sub">{esc(report['period_label'])} · 汇总 {report['days_covered']} 天日报 · 为 {user} 整理</div>
  <div class="card overview">
    <b>本期速览</b>　{esc(report['overview'])}
    <div class="moss">🤖 <b>{name}</b>：{esc(report['moss_comment'])}</div>
  </div>
  <h2>📈 核心趋势脉络</h2>
  {trends_html}
  {f"<h2>🧠 重点模型与开源盘点</h2><div class='card'><ul>{models_html}</ul></div>" if models_html else ""}
  {f"<h2>💼 行业与算力风向</h2><div class='card'><ul>{ind_html}</ul></div>" if ind_html else ""}
  {f"<h2>🔭 下阶段展望</h2><div class='card'>{esc(report['outlook'])}</div>" if report.get('outlook') else ""}
  <footer>模型 {esc(str(report.get('model') or '无'))} · 生成于 {esc(report['generated_at'])}</footer>
</div></body></html>
"""


def run_periodic(
    kind: str,
    date_from: date,
    date_to: date,
    *,
    cfg: Config | None = None,
    llm=None,
    store=None,
    progress: ProgressCB = lambda s: None,
) -> PeriodicResult:
    cfg = cfg or load_config()
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    digests = load_daily_digests(cfg, date_from, date_to)
    if not digests:
        raise ValueError(f"在 {date_from.isoformat()} ~ {date_to.isoformat()} 之间没有找到任何日报数据")

    progress(f"正在汇总 {len(digests)} 天日报数据…")
    corpus = _build_corpus(digests)
    slug, period_label = make_period_slug(kind, date_from, date_to)

    if llm is None:
        from ..llm import create_llm
        llm = create_llm(cfg, task="digest")

    progress(f"{cfg.get_path('persona.name', 'MOSS')} 正在提炼周期趋势脉络…")
    user = str(cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
    prompt = (
        f"以下是 {date_from.isoformat()} 至 {date_to.isoformat()} 共 {len(digests)} 天的 AI 日报精华，"
        f"请生成一份「{period_label}」趋势复盘（称呼用户为 {user}）：\n\n"
        f"{corpus}"
    )
    res: PeriodicReportResult = llm.structured(
        prompt,
        PeriodicReportResult,
        system=PERIODIC_SYSTEM.replace("B0SS", user),
        temperature=0.45,
    )

    report: dict = {
        "kind": kind,
        "slug": slug,
        "date": date_to.isoformat(),
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "period_label": period_label,
        "days_covered": len(digests),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": getattr(llm, "model", cfg.get_path("llm.model", "")),
        "llm_used": True,
        "title": res.title,
        "overview": res.overview,
        "moss_comment": res.moss_comment,
        "trends": [t.model_dump() for t in res.trends],
        "top_models_oss": list(res.top_models_oss),
        "industry_shifts": list(res.industry_shifts),
        "outlook": res.outlook,
        "stats": {"selected": len(res.trends) + len(res.top_models_oss) + len(res.industry_shifts)},
    }

    rep_dir = cfg.data_dir / "reports" / slug
    rep_dir.mkdir(parents=True, exist_ok=True)
    md_p = rep_dir / f"{slug}.md"
    html_p = rep_dir / f"{slug}.html"
    json_p = rep_dir / f"{slug}.json"

    md_p.write_text(render_periodic_md(report, cfg), encoding="utf-8")
    html_p.write_text(render_periodic_html(report, cfg), encoding="utf-8")
    json_p.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    indexed = 0
    if cfg.get_path("knowledge.auto_index_daily", True):
        try:
            progress("正在将周期复盘写入知识库…")
            if store is None:
                from ..knowledge.chroma_store import KnowledgeStore
                store = KnowledgeStore(cfg)
            from ..knowledge.chroma_store import date_to_int
            trend_txt = "\n".join(f"- {t['theme']}：{t['summary']}" for t in report["trends"])
            full_txt = f"{period_label} {report['title']}\n{report['overview']}\n{trend_txt}\n{report['outlook']}"
            indexed = store._upsert(
                "reports",
                [f"report:{slug}:summary"],
                [full_txt],
                [{
                    "date": date_to.isoformat(),
                    "date_int": date_to_int(date_to.isoformat()),
                    "section": kind,
                    "source": "MOSS周期复盘",
                    "title": f"{period_label} · {report['title']}",
                    "file_path": str(html_p.resolve()),
                    "file_type": "report",
                    "origin": "periodic",
                    "chunk_index": 0,
                }],
            )
        except Exception as e:  # noqa: BLE001
            log.warning("周期报告写入知识库失败: %s", e)

    progress("完成")
    return PeriodicResult(
        slug=slug,
        kind=kind,
        period_label=period_label,
        md_path=md_p,
        html_path=html_p,
        json_path=json_p,
        days_covered=len(digests),
        indexed_chunks=indexed,
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    ap = argparse.ArgumentParser(description="手动生成 MOSS AI 周报 / 月报 / 趋势复盘")
    ap.add_argument("--kind", choices=("weekly", "monthly", "custom"), default="weekly")
    ap.add_argument("--from", dest="date_from", type=date.fromisoformat)
    ap.add_argument("--to", dest="date_to", type=date.fromisoformat)
    ap.add_argument("--open", action="store_true")
    args = ap.parse_args()

    today = date.today()
    d_to = args.date_to or today
    if args.date_from:
        d_from = args.date_from
    elif args.kind == "monthly":
        d_from = d_to.replace(day=1)
    else:
        d_from = d_to - timedelta(days=6)

    res = run_periodic(args.kind, d_from, d_to, progress=lambda s: print(f"🤖 {s}"))
    print(f"✅ 已生成 {res.period_label}（覆盖 {res.days_covered} 天）：\n  {res.md_path}\n  {res.html_path}")
    if args.open:
        from ..utils import open_in_browser
        open_in_browser(res.html_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
