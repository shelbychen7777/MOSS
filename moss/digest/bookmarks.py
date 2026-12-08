"""日报收藏夹 / 稍后阅读存储（持久化到 data/bookmarks.json）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import Config


def bookmark_id_for(entry: dict[str, Any]) -> str:
    eid = str(entry.get("id") or "").strip()
    if eid:
        return eid
    url = str(entry.get("url") or entry.get("title") or "")
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]


class BookmarkStore:
    def __init__(self, cfg: Config, path: Path | None = None):
        self.cfg = cfg
        self.path = path or (cfg.data_dir / "bookmarks.json")

    def _load_raw(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return list(data) if isinstance(data, list) else []
        except Exception:  # noqa: BLE001
            return []

    def _save_raw(self, items: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")

    def list_all(self, *, filter_mode: str = "all") -> list[dict[str, Any]]:
        items = self._load_raw()
        if filter_mode == "unread":
            items = [x for x in items if not x.get("read", False)]
        elif filter_mode == "read":
            items = [x for x in items if x.get("read", False)]
        items.sort(key=lambda x: str(x.get("saved_at") or ""), reverse=True)
        return items

    def saved_ids(self) -> set[str]:
        return {str(x.get("id")) for x in self._load_raw() if x.get("id")}

    def is_saved(self, bid: str) -> bool:
        return bid in self.saved_ids()

    def add(self, entry: dict[str, Any], *, report_date: str = "") -> dict[str, Any]:
        bid = bookmark_id_for(entry)
        items = self._load_raw()
        for existing in items:
            if existing.get("id") == bid:
                return existing
        rec = {
            "id": bid,
            "title": str(entry.get("title_zh") or entry.get("title") or ""),
            "url": str(entry.get("url") or ""),
            "source": str(entry.get("source") or ""),
            "section_name": str(entry.get("section_name") or ""),
            "date": str(report_date or entry.get("date") or ""),
            "summary": str(entry.get("analysis") or entry.get("summary_zh") or ""),
            "read": False,
            "saved_at": datetime.now().isoformat(timespec="seconds"),
        }
        items.append(rec)
        self._save_raw(items)
        return rec

    def remove(self, bid: str) -> bool:
        items = self._load_raw()
        kept = [x for x in items if x.get("id") != bid]
        if len(kept) == len(items):
            return False
        self._save_raw(kept)
        return True

    def toggle(self, entry: dict[str, Any], *, report_date: str = "") -> bool:
        bid = bookmark_id_for(entry)
        if self.is_saved(bid):
            self.remove(bid)
            return False
        self.add(entry, report_date=report_date)
        return True

    def set_read(self, bid: str, read: bool) -> bool:
        items = self._load_raw()
        changed = False
        for x in items:
            if x.get("id") == bid:
                x["read"] = bool(read)
                changed = True
                break
        if changed:
            self._save_raw(items)
        return changed
