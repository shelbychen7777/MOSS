"""规则去重 + LLM 筛选/分类/摘要 + 头条解读。"""
from __future__ import annotations

import json
import logging
import re
from difflib import SequenceMatcher
from urllib.parse import urlparse, urlunparse

from pydantic import BaseModel, Field

from ..collect.models import Item
from ..config import Config
from .llm import GeminiLLM

log = logging.getLogger(__name__)

SECTIONS: dict[str, str] = {
    "model": "🧠 模型发布",
    "product": "🚀 产品与应用",
    "opensource": "🛠️ 开源项目",
    "paper": "📄 论文研究",
    "industry": "💼 行业与融资",
}

# 各源默认优先级（越小越优先），用于超量时截断
SOURCE_PRIORITY = {
    "Hacker News": 0, "OpenAI News": 0, "Google DeepMind": 0, "Google AI Blog": 0,
    "HF Daily Papers": 1, "GitHub Trending": 1, "HF Trending Models": 1,
    "arXiv": 3,
}


# ---------------------------------------------------------------- 规则去重
def _norm_url(u: str) -> str:
    p = urlparse(u)
    return urlunparse((p.scheme, p.netloc.lower().removeprefix("www."), p.path.rstrip("/"), "", "", ""))


def _norm_title(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.lower())


def dedupe(items: list[Item], threshold: float = 0.88) -> list[Item]:
    by_url: dict[str, Item] = {}
    for it in items:
        by_url.setdefault(_norm_url(it.url), it)
    kept: list[Item] = []
    norms: list[str] = []
    for it in by_url.values():
        n = _norm_title(it.title)
        if any(n == m or (len(n) > 12 and SequenceMatcher(None, n, m).ratio() >= threshold) for m in norms):
            continue
        kept.append(it)
        norms.append(n)
    return kept


def filter_muted(items: list[Item], mute_keywords: list[str] | None) -> tuple[list[Item], int]:
    """过滤命中屏蔽词的条目（大小写不敏感）。"""
    kws = [k.strip().lower() for k in (mute_keywords or []) if k and k.strip()]
    if not kws:
        return items, 0
    kept: list[Item] = []
    muted = 0
    for it in items:
        blob = f"{it.title} {it.summary}".lower()
        if any(k in blob for k in kws):
            muted += 1
        else:
            kept.append(it)
    return kept, muted


def match_interests(text: str, interest_keywords: list[str] | None) -> list[str]:
    """返回文本命中的兴趣关注词列表（保留配置顺序、去重）。"""
    kws = [k.strip() for k in (interest_keywords or []) if k and k.strip()]
    if not kws:
        return []
    low = (text or "").lower()
    matched: list[str] = []
    seen: set[str] = set()
    for k in kws:
        kl = k.lower()
        if kl in low and kl not in seen:
            seen.add(kl)
            matched.append(k)
    return matched


def trim(items: list[Item], limit: int, interest_keywords: list[str] | None = None) -> list[Item]:
    if len(items) <= limit:
        return items

    def _rank(it: Item) -> int:
        base = SOURCE_PRIORITY.get(it.source, 2)
        if interest_keywords and match_interests(f"{it.title} {it.summary}", interest_keywords):
            return base - 10
        return base

    return sorted(items, key=_rank)[:limit]


# ---------------------------------------------------------------- LLM schemas
class Pick(BaseModel):
    id: str = Field(description="条目 id，必须来自输入")
    section: str = Field(description="model | product | opensource | paper | industry 之一")
    score: int = Field(description="重要度 1-10")
    title_zh: str = Field(description="简洁中文标题")
    summary_zh: str = Field(description="一句话中文摘要，40-80字，讲清楚是什么、为什么重要")
    dup_ids: list[str] = Field(default_factory=list, description="与本条报道同一事件的其它条目 id")


class JudgeResult(BaseModel):
    picks: list[Pick]


class TopEntry(BaseModel):
    id: str
    analysis: str = Field(description="120-200字中文解读：发生了什么、关键细节、对行业/开发者的影响")


class TopResult(BaseModel):
    overview: str = Field(description="今日 AI 圈整体速览，2-3 句中文")
    moss_comment: str = Field(description="MOSS 的一句俏皮点评/吐槽，按指令称呼用户")
    top: list[TopEntry]


JUDGE_SYSTEM = """你是资深 AI 科技情报编辑，为中文读者筛选每日 AI 圈要闻。
规则：
1. 只保留与 AI/机器学习/大模型/AI 硬件与基础设施/AI 公司动态直接相关的条目；无关条目直接不输出。
2. 同一事件被多个来源报道时只输出一条（选信息最全或最权威的来源），其余 id 写入 dup_ids。
3. section 分类：model=新模型/模型更新/基准；product=AI 产品、功能、应用落地；opensource=开源代码库/工具/框架/开源权重；
   paper=学术论文与研究成果；industry=融资、并购、政策、人事、财报、市场与争议。
4. score 1-10：10=行业级重大事件（如头部厂商旗舰模型发布），7-9=重要，4-6=值得一看，1-3=边缘信息。
   参考 signals（points、upvotes、stars_today 等热度信号）。论文只保留最有影响力或热度最高的若干篇。
5. 总共输出不超过 {max_keep} 条，按 score 从高到低排列。
6. title_zh、summary_zh 用简体中文，专有名词（模型名、公司名、项目名）保留英文原文。不要编造输入中没有的信息。"""

TOP_SYSTEM = """你是 MOSS，一个戴圆眼镜的白色小机器人，B0SS 的 AI 科技情报员。性格好奇、略带俏皮，爱吐槽科技圈，但信息必须准确专业。
根据给定的今日头条条目写解读，只依据提供的信息，不编造数字或细节；信息不足时说明“细节待确认”。"""


def _item_payload(it: Item, interests: list[str] | None = None) -> dict:
    sig = {k: v for k, v in it.extra.items() if k in ("points", "comments", "upvotes", "stars_today", "likes", "downloads") and v}
    d: dict = {"id": it.id, "source": it.source, "title": it.title}
    if it.summary:
        d["snippet"] = it.summary[:350]
    if sig:
        d["signals"] = sig
    if interests:
        d["matched_interests"] = interests
    return d


def judge(
    llm: GeminiLLM,
    items: list[Item],
    max_keep: int = 60,
    interest_keywords: list[str] | None = None,
) -> list[Pick]:
    payload = "\n".join(
        json.dumps(
            _item_payload(i, match_interests(f"{i.title} {i.summary}", interest_keywords)),
            ensure_ascii=False,
        )
        for i in items
    )
    prompt = f"以下是今日抓取的 {len(items)} 条候选资讯（每行一个 JSON）：\n{payload}"
    sys_prompt = JUDGE_SYSTEM.format(max_keep=max_keep)
    clean_kws = [k.strip() for k in (interest_keywords or []) if k and k.strip()]
    if clean_kws:
        sys_prompt += (
            f"\n7. B0SS 特别关注以下领域：{'、'.join(clean_kws)}。"
            "对于 matched_interests 非空且有实质价值的条目，请酌情将 score 提高 1-2 分优先入选。"
        )
    res = llm.structured(prompt, JudgeResult, system=sys_prompt)
    valid_ids = {i.id for i in items}
    picks, seen = [], set()
    for p in res.picks:
        if p.id not in valid_ids or p.id in seen:
            continue
        if p.section not in SECTIONS:
            p.section = "industry"
        p.score = max(1, min(10, p.score))
        seen.add(p.id)
        picks.append(p)
    picks.sort(key=lambda p: -p.score)
    return picks


def write_top(llm: GeminiLLM, top: list[tuple[Pick, Item]], cfg: Config) -> TopResult:
    name = str(cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
    rows = []
    for p, it in top:
        rows.append(json.dumps({"id": it.id, "title_zh": p.title_zh, "title": it.title, "source": it.source,
                                "summary_zh": p.summary_zh, "snippet": it.summary[:800]}, ensure_ascii=False))
    prompt = (f"今日头条共 {len(top)} 条，请为每条写解读，并写今日速览与一句 MOSS 点评（称呼用户为 {name}）：\n"
              + "\n".join(rows))
    sys_prompt = TOP_SYSTEM.replace("B0SS", name)
    return llm.structured(prompt, TopResult, system=sys_prompt, temperature=0.6)
