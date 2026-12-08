"""各信息源适配器。每个适配器签名：fetch(net, conf, since) -> list[Item]。

单个源失败不影响整体（由 collector 捕获异常）。
"""
from __future__ import annotations

import calendar
import re
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urljoin

import feedparser
from bs4 import BeautifulSoup

from ..net import Net
from .models import Item

Fetcher = Callable[[Net, dict, datetime], list[Item]]

AI_KEYWORDS = re.compile(
    r"\b(AI|A\.I\.|AGI|LLMs?|GPT[-\w]*|ChatGPT|OpenAI|Anthropic|Claude|Gemini|DeepMind|"
    r"Llama|Mistral|DeepSeek|Qwen|Grok|xAI|Copilot|Cursor|agents?|agentic|RAG|"
    r"transformers?|diffusion|neural|machine learning|deep learning|ML|NLP|"
    r"inference|fine-?tun\w*|embeddings?|multimodal|robotics?|humanoid|Nvidia|GPUs?|"
    r"TPU|CUDA|Hugging ?Face|chatbot|prompt\w*|MCP|reasoning model|vibe cod\w*)\b",
    re.IGNORECASE,
)


def _iso(ts: float | int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _strip_html(html: str, limit: int = 600) -> str:
    text = BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)
    return text[:limit]


# ---------------------------------------------------------------- Hacker News
def fetch_hackernews(net: Net, conf: dict, since: datetime) -> list[Item]:
    min_points = conf.get("min_points", 40)
    url = (
        "https://hn.algolia.com/api/v1/search?tags=story&hitsPerPage=300"
        f"&numericFilters=created_at_i>{int(since.timestamp())},points>={min_points}"
    )
    hits = net.get(url).json().get("hits", [])
    items = []
    for h in hits:
        title = h.get("title") or ""
        if not AI_KEYWORDS.search(title):
            continue
        hn_link = f"https://news.ycombinator.com/item?id={h['objectID']}"
        items.append(
            Item(
                source="Hacker News",
                title=title,
                url=h.get("url") or hn_link,
                published=_iso(h.get("created_at_i")),
                extra={"points": h.get("points"), "comments": h.get("num_comments"), "discussion": hn_link},
            )
        )
    return items


# ---------------------------------------------------------------- arXiv
def fetch_arxiv(net: Net, conf: dict, since: datetime) -> list[Item]:
    cats = conf.get("categories", ["cs.AI", "cs.CL", "cs.LG"])
    query = "+OR+".join(f"cat:{c}" for c in cats)
    url = (
        f"https://export.arxiv.org/api/query?search_query={query}"
        f"&sortBy=submittedDate&sortOrder=descending&max_results={conf.get('max_results', 40)}"
    )
    feed = feedparser.parse(net.get(url).content)
    items = []
    for e in feed.entries:
        items.append(
            Item(
                source="arXiv",
                title=e.get("title", ""),
                url=e.get("link", ""),
                summary=(e.get("summary") or "")[:600],
                published=_iso(calendar.timegm(e.published_parsed)) if e.get("published_parsed") else None,
                extra={"authors": [a.get("name") for a in e.get("authors", [])][:5]},
            )
        )
    return items


# ---------------------------------------------------------------- HF Daily Papers
def fetch_hf_daily_papers(net: Net, conf: dict, since: datetime) -> list[Item]:
    data = net.get(f"https://huggingface.co/api/daily_papers?limit={conf.get('limit', 40)}").json()
    items = []
    for d in data:
        p = d.get("paper", {})
        pid = p.get("id")
        if not pid:
            continue
        items.append(
            Item(
                source="HF Daily Papers",
                title=d.get("title") or p.get("title", ""),
                url=f"https://huggingface.co/papers/{pid}",
                summary=(p.get("ai_summary") or p.get("summary") or "")[:600],
                published=d.get("publishedAt"),
                extra={"upvotes": p.get("upvotes"), "arxiv": f"https://arxiv.org/abs/{pid}"},
            )
        )
    return items


# ---------------------------------------------------------------- HF Trending Models
def fetch_hf_trending_models(net: Net, conf: dict, since: datetime) -> list[Item]:
    url = f"https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit={conf.get('limit', 20)}"
    data = net.get(url).json()
    items = []
    for m in data:
        mid = m.get("id") or m.get("modelId")
        if not mid:
            continue
        tag = m.get("pipeline_tag") or ""
        items.append(
            Item(
                source="HF Trending Models",
                title=f"{mid}" + (f" ({tag})" if tag else ""),
                url=f"https://huggingface.co/{mid}",
                summary=f"Hugging Face 热门模型，likes={m.get('likes')}, downloads={m.get('downloads')}",
                published=m.get("createdAt"),
                extra={"likes": m.get("likes"), "downloads": m.get("downloads"), "pipeline_tag": tag},
            )
        )
    return items


# ---------------------------------------------------------------- GitHub Trending
_STARS_TODAY = re.compile(r"([\d,]+)\s+stars?\s+(today|this week)")


def fetch_github_trending(net: Net, conf: dict, since: datetime) -> list[Item]:
    items: dict[str, Item] = {}
    for page in conf.get("urls", ["https://github.com/trending?since=daily"]):
        soup = BeautifulSoup(net.get(page).text, "html.parser")
        for row in soup.select("article.Box-row"):
            a = row.select_one("h2 a")
            if not a or not a.get("href"):
                continue
            repo = a["href"].strip("/")
            if repo in items:
                continue
            desc_el = row.select_one("p")
            desc = desc_el.get_text(" ", strip=True) if desc_el else ""
            lang_el = row.select_one('[itemprop="programmingLanguage"]')
            m = _STARS_TODAY.search(row.get_text(" ", strip=True))
            stars_today = int(m.group(1).replace(",", "")) if m else None
            items[repo] = Item(
                source="GitHub Trending",
                title=repo,
                url=urljoin("https://github.com/", repo),
                summary=desc,
                extra={"stars_today": stars_today, "language": lang_el.get_text(strip=True) if lang_el else None},
            )
    return list(items.values())


# ---------------------------------------------------------------- 通用 RSS
def _fetch_one_feed(net: Net, name: str, url: str, since: datetime, limit: int) -> list[Item]:
    feed = feedparser.parse(net.get(url).content)
    items = []
    for e in feed.entries:
        t = e.get("published_parsed") or e.get("updated_parsed")
        pub = datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc) if t else None
        if pub and pub < since:
            continue
        link = e.get("link")
        if not link:
            continue
        raw = e.get("summary") or ""
        if not raw and e.get("content"):
            raw = e.content[0].get("value", "")
        items.append(
            Item(source=name, title=e.get("title", ""), url=link, summary=_strip_html(raw),
                 published=pub.isoformat() if pub else None)
        )
        if len(items) >= limit:
            break
    return items


def fetch_rss(net: Net, conf: dict, since: datetime) -> list[Item]:
    """注意：这里串行抓取；collector 会把每个 feed 拆成独立任务并发执行。"""
    out: list[Item] = []
    for f in conf.get("feeds", []):
        out += _fetch_one_feed(net, f["name"], f["url"], since, conf.get("max_per_feed", 25))
    return out


REGISTRY: dict[str, Fetcher] = {
    "hackernews": fetch_hackernews,
    "arxiv": fetch_arxiv,
    "hf_daily_papers": fetch_hf_daily_papers,
    "hf_trending_models": fetch_hf_trending_models,
    "github_trending": fetch_github_trending,
    "rss": fetch_rss,
}
