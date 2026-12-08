from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Item:
    source: str
    title: str
    url: str
    summary: str = ""
    published: str | None = None  # ISO8601 (UTC)
    extra: dict[str, Any] = field(default_factory=dict)
    id: str = ""

    def __post_init__(self) -> None:
        self.title = " ".join((self.title or "").split())
        self.summary = " ".join((self.summary or "").split())
        if not self.id:
            self.id = hashlib.sha1(self.url.encode("utf-8")).hexdigest()[:10]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Item":
        return cls(**d)
