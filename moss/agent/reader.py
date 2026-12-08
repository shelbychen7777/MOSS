"""Multimodal attachment loader, webpage reader, and fallback web search."""
from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup
from PIL import Image, ImageOps

from ..config import Config
from ..knowledge.importer import extract_document
from ..llm.base import ChatAttachment
from ..net import Net

log = logging.getLogger(__name__)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
DOC_EXTS = {
    ".pdf", ".md", ".markdown", ".txt", ".html", ".htm",
    ".json", ".yaml", ".yml", ".py", ".csv", ".log",
}
_IMPORTER_EXTS = {".pdf", ".md", ".markdown", ".txt", ".html", ".htm"}


def is_supported_attachment(path: str | Path) -> bool:
    ext = Path(path).suffix.lower()
    return ext in IMAGE_EXTS or ext in DOC_EXTS


def load_attachment(
    path: str | Path,
    *,
    max_image_side: int = 1600,
    max_doc_chars: int = 16000,
) -> ChatAttachment:
    """Load an image or document file into a ChatAttachment."""
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"附件不存在: {p}")

    ext = p.suffix.lower()
    if ext in IMAGE_EXTS:
        with Image.open(p) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            w, h = img.size
            if max(w, h) > max_image_side:
                scale = max_image_side / float(max(w, h))
                new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
                img = img.resize(new_size, Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            if ext in (".jpg", ".jpeg"):
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                img.save(buf, format="JPEG", quality=88)
                mime = "image/jpeg"
            else:
                if img.mode == "P":
                    img = img.convert("RGBA")
                img.save(buf, format="PNG")
                mime = "image/png"

        return ChatAttachment(
            path=p,
            kind="image",
            name=p.name,
            mime_type=mime,
            data=buf.getvalue(),
        )

    if ext in DOC_EXTS:
        if ext in _IMPORTER_EXTS:
            title, chunks = extract_document(p)
            joined = "\n\n".join(
                f"[{sec}]\n{txt}" if sec and sec != title else txt
                for sec, txt in chunks
                if txt.strip()
            )
            text = joined or p.read_text(encoding="utf-8", errors="replace")
        else:
            text = p.read_text(encoding="utf-8", errors="replace")

        text = text.strip()
        total_len = len(text)
        if total_len > max_doc_chars:
            text = (
                text[:max_doc_chars]
                + f"\n\n...[文档已截断，原文共 {total_len} 字符，已保留前 {max_doc_chars} 字符]"
            )
        return ChatAttachment(
            path=p,
            kind="document",
            name=p.name,
            mime_type="text/plain",
            text=text,
        )

    raise ValueError(f"不支持的附件格式: {ext or p.name}")


def fetch_webpage(url: str, cfg: Config, *, max_chars: int = 12000) -> dict[str, Any]:
    """Fetch a webpage with Net(cfg) and extract its readable title and text."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"error": f"无效的网页链接: {url}", "url": url}

    net = Net(cfg)
    try:
        resp = net.get(parsed.geturl())
        content_type = (resp.headers.get("content-type") or "").lower()
        final_url = str(resp.url)
        if "html" not in content_type and "xml" not in content_type:
            raw_text = resp.text.strip()
            truncated = len(raw_text) > max_chars
            return {
                "url": final_url,
                "title": Path(parsed.path).name or final_url,
                "content": raw_text[:max_chars],
                "truncated": truncated,
                "content_type": content_type,
            }

        soup = BeautifulSoup(resp.text, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else final_url
        for tag in soup(["script", "style", "nav", "footer", "noscript", "svg", "header"]):
            tag.decompose()

        raw_lines = [
            re.sub(r"\s+", " ", line).strip()
            for line in soup.get_text("\n").splitlines()
        ]
        lines = [line for line in raw_lines if line]
        body = "\n".join(lines)
        truncated = len(body) > max_chars
        return {
            "url": final_url,
            "title": title,
            "content": body[:max_chars],
            "truncated": truncated,
            "char_count": len(body),
        }
    except Exception as e:  # noqa: BLE001
        log.warning("fetch_webpage 失败 (%s): %s", url, e)
        return {"url": url, "error": f"网页抓取失败: {e}"}
    finally:
        net.close()


def _unwrap_ddg_url(href: str) -> str:
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        if qs.get("uddg"):
            return unquote(qs["uddg"][0])
    return href


def fallback_ddg_search(query: str, cfg: Config, *, max_results: int = 5) -> dict[str, Any]:
    """Fallback web search using DuckDuckGo HTML endpoint via Net(cfg)."""
    net = Net(cfg)
    try:
        resp = net.get("https://html.duckduckgo.com/html/", params={"q": query})
        soup = BeautifulSoup(resp.text, "html.parser")
        results: list[dict[str, str]] = []
        for node in soup.select(".result"):
            a = node.select_one("a.result__a")
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            url = _unwrap_ddg_url(a.get("href", ""))
            snip_el = node.select_one(".result__snippet")
            snippet = snip_el.get_text(" ", strip=True) if snip_el else ""
            if title or url:
                results.append({"title": title, "url": url, "snippet": snippet})
            if len(results) >= max_results:
                break
        return {
            "query": query,
            "provider": "duckduckgo",
            "results": results,
            "sources": [
                {"title": r["title"] or r["url"], "url": r["url"]}
                for r in results
                if r.get("url")
            ],
        }
    except Exception as e:  # noqa: BLE001
        log.warning("DuckDuckGo 搜索失败 (%s): %s", query, e)
        return {"query": query, "provider": "duckduckgo", "results": [], "error": str(e)}
    finally:
        net.close()
