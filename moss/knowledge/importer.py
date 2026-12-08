"""历史文档导入器：支持从文件夹或单个文件导入 Markdown / HTML / TXT / PDF。"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from bs4 import BeautifulSoup
from pypdf import PdfReader

from ..config import Config
from .chroma_store import KnowledgeStore, date_to_int

log = logging.getLogger(__name__)

SUPPORTED_EXTS = {".md", ".markdown", ".html", ".htm", ".txt", ".pdf"}

_DATE_PATTERNS = [
    re.compile(r"(?<!\d)(\d{4})[-_](\d{1,2})[-_](\d{1,2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)"),
]
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


@dataclass
class ImportResult:
    files_scanned: int = 0
    files_imported: int = 0
    files_skipped: int = 0
    chunks_added: int = 0
    errors: list[str] = field(default_factory=list)


def _valid_date_str(y: int, m: int, d: int) -> str | None:
    if not (1990 <= y <= 2100):
        return None
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def extract_date(path: Path, text: str = "") -> str:
    """从文件名或正文前段提取 YYYY-MM-DD 日期，提取不到则用文件修改时间。"""
    stem = path.stem
    for pat in _DATE_PATTERNS:
        m = pat.search(stem)
        if m:
            iso = _valid_date_str(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if iso:
                return iso

    head = (text or "")[:600]
    m = _DATE_PATTERNS[0].search(head)
    if m:
        iso = _valid_date_str(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            return iso

    mtime = path.stat().st_mtime
    return datetime.fromtimestamp(mtime).date().isoformat()


def chunk_text(text: str, chunk_size: int = 700, overlap: int = 100) -> list[str]:
    """按段落切分文本，并在相邻块之间保留少量重叠上下文。"""
    normalized = "\n".join(line.rstrip() for line in (text or "").replace("\r\n", "\n").split("\n"))
    paras = [p.strip() for p in re.split(r"\n{2,}", normalized) if p.strip()]
    if not paras:
        return []

    chunks: list[str] = []
    cur = ""
    for p in paras:
        if len(p) > chunk_size:
            if cur:
                chunks.append(cur)
                cur = ""
            step = max(100, chunk_size - overlap)
            for i in range(0, len(p), step):
                part = p[i : i + chunk_size].strip()
                if part:
                    chunks.append(part)
            continue

        candidate = f"{cur}\n\n{p}" if cur else p
        if len(candidate) <= chunk_size:
            cur = candidate
        else:
            chunks.append(cur)
            tail = cur[-overlap:].strip() if overlap > 0 and len(cur) > overlap else ""
            cur = f"{tail}\n\n{p}" if tail and len(tail) + len(p) + 2 <= chunk_size else p

    if cur:
        chunks.append(cur)
    return chunks


def _read_text_fallback(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _parse_markdown(path: Path) -> tuple[str, list[tuple[str, str]]]:
    text = _read_text_fallback(path)
    doc_title = path.stem
    sections: list[tuple[str, str]] = []
    cur_heading = ""
    buf: list[str] = []

    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if m:
            if buf:
                body = "\n".join(buf).strip()
                if body:
                    sections.append((cur_heading, body))
                buf = []
            level, title = m.group(1), m.group(2).strip()
            if level == "#" and doc_title == path.stem:
                doc_title = title
            cur_heading = title
        else:
            buf.append(line)

    if buf:
        body = "\n".join(buf).strip()
        if body:
            sections.append((cur_heading, body))
    if not sections and text.strip():
        sections.append(("", text.strip()))
    return doc_title, sections


def _parse_html(path: Path) -> tuple[str, list[tuple[str, str]]]:
    raw = _read_text_fallback(path)
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer"]):
        tag.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    doc_title = title or path.stem
    text = soup.get_text("\n\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    sections = [("", text)] if text else []
    return doc_title, sections


def _parse_txt(path: Path) -> tuple[str, list[tuple[str, str]]]:
    text = _read_text_fallback(path).strip()
    return path.stem, [("", text)] if text else []


def _parse_pdf(path: Path) -> tuple[str, list[tuple[str, str]]]:
    reader = PdfReader(str(path))
    meta_title = ""
    try:
        if reader.metadata and reader.metadata.title:
            meta_title = str(reader.metadata.title).strip()
    except Exception:  # noqa: BLE001
        meta_title = ""
    doc_title = meta_title or path.stem
    sections: list[tuple[str, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            sections.append((f"第 {idx} 页", txt))
    return doc_title, sections


def extract_document(path: Path) -> tuple[str, list[tuple[str, str]]]:
    ext = path.suffix.lower()
    if ext in (".md", ".markdown"):
        return _parse_markdown(path)
    if ext in (".html", ".htm"):
        return _parse_html(path)
    if ext == ".txt":
        return _parse_txt(path)
    if ext == ".pdf":
        return _parse_pdf(path)
    raise ValueError(f"不支持的文件格式: {ext}")


def import_file(store: KnowledgeStore, path: Path, *, cfg: Config | None = None) -> int:
    cfg = cfg or store.cfg
    resolved = path.resolve()
    chunk_size = int(cfg.get_path("knowledge.chunk_size", 700))
    overlap = int(cfg.get_path("knowledge.chunk_overlap", 100))

    doc_title, sections = extract_document(resolved)
    if not sections:
        return 0

    sample_text = "\n".join(body for _, body in sections[:2])
    day = extract_date(resolved, sample_text)
    d_int = date_to_int(day)
    path_hash = hashlib.sha1(str(resolved).encode("utf-8")).hexdigest()[:12]
    ext = resolved.suffix.lower().lstrip(".")

    chunks_payload: list[dict] = []
    cidx = 0
    for heading, body in sections:
        for part in chunk_text(body, chunk_size=chunk_size, overlap=overlap):
            header = f"{doc_title}" + (f" / {heading}" if heading and heading != doc_title else "")
            full_text = f"[{day}] {header}\n{part}"
            chunks_payload.append({
                "id": f"import:{path_hash}:{cidx}",
                "text": full_text,
                "metadata": {
                    "date": day,
                    "date_int": d_int,
                    "section": "imported",
                    "heading": heading or "",
                    "source": resolved.stem,
                    "title": doc_title,
                    "file_path": str(resolved),
                    "file_type": ext,
                    "origin": "import",
                    "chunk_index": cidx,
                },
            })
            cidx += 1

    return store.upsert_report_chunks(str(resolved), chunks_payload)


def import_path(
    store: KnowledgeStore,
    target: str | Path,
    *,
    cfg: Config | None = None,
    progress: Callable[[str], None] = lambda s: None,
) -> ImportResult:
    p = Path(target)
    res = ImportResult()
    if not p.exists():
        res.errors.append(f"路径不存在: {p}")
        return res

    if p.is_file():
        files = [p] if p.suffix.lower() in SUPPORTED_EXTS else []
    else:
        files = sorted(
            f for f in p.rglob("*")
            if f.is_file()
            and f.suffix.lower() in SUPPORTED_EXTS
            and not any(part.startswith(".") for part in f.relative_to(p).parts)
        )

    res.files_scanned = len(files)
    for idx, f in enumerate(files, start=1):
        progress(f"正在导入 ({idx}/{len(files)})：{f.name}")
        try:
            added = import_file(store, f, cfg=cfg)
            if added > 0:
                res.files_imported += 1
                res.chunks_added += added
            else:
                res.files_skipped += 1
        except Exception as e:  # noqa: BLE001
            log.warning("导入失败 %s: %s", f, e)
            res.errors.append(f"{f.name}: {e}")
    return res
