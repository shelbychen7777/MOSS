"""三层记忆管理：短期对话原文 + 长期提炼记忆(ChromaDB) + 人设关系演化。"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..config import Config
from ..knowledge.chroma_store import KnowledgeStore
from .persona import PersonaManager

log = logging.getLogger(__name__)

VALID_KINDS = ("preference", "fact", "project", "habit", "opinion")


class ExtractedMemory(BaseModel):
    fact: str = Field(description="一句清晰具体的长期记忆（简体中文，包含主语 B0SS）")
    kind: str = Field(description="preference | fact | project | habit | opinion 之一")
    importance: int = Field(description="重要程度 1-10")


class MemoryExtractResult(BaseModel):
    memories: list[ExtractedMemory] = Field(default_factory=list)


class MemoryManager:
    def __init__(
        self,
        cfg: Config,
        store: KnowledgeStore,
        persona: PersonaManager,
        *,
        logs_dir: Path | None = None,
    ):
        self.cfg = cfg
        self.store = store
        self.persona = persona
        self.logs_dir = logs_dir or (cfg.data_dir / "chat_logs")
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.max_messages = max(2, int(cfg.get_path("agent.short_term_turns", 12)) * 2)

        self._history: list[dict[str, Any]] = []
        self._unsummarized: list[dict[str, Any]] = []
        self._load_recent_logs()

    # ---------------------------------------------------------------- Layer 1: 短期对话原文
    def _load_recent_logs(self) -> None:
        files = sorted(self.logs_dir.glob("*.jsonl"))
        loaded: list[dict[str, Any]] = []
        for fp in files[-3:]:
            try:
                for line in fp.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    if rec.get("role") in ("user", "model") and rec.get("text"):
                        loaded.append(rec)
            except Exception as e:  # noqa: BLE001
                log.warning("读取聊天记录失败 %s: %s", fp, e)
        self._history = loaded[-self.max_messages :]

    def append_turn(
        self,
        user_text: str,
        model_text: str,
        *,
        tools_used: list[str] | None = None,
        persist: bool = True,
    ) -> None:
        ts = datetime.now().isoformat(timespec="seconds")
        u_rec = {"role": "user", "text": user_text, "ts": ts, "tools": []}
        m_rec = {"role": "model", "text": model_text, "ts": ts, "tools": list(tools_used or [])}
        self._history.extend([u_rec, m_rec])
        self._history = self._history[-self.max_messages :]
        if persist:
            self._unsummarized.extend([u_rec, m_rec])
            log_file = self.logs_dir / f"{date.today().isoformat()}.jsonl"
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(u_rec, ensure_ascii=False) + "\n")
                f.write(json.dumps(m_rec, ensure_ascii=False) + "\n")

    def recent_messages(self) -> list[dict[str, Any]]:
        return list(self._history)

    def has_unsummarized(self) -> bool:
        return bool(self._unsummarized)

    def clear_short_term(self) -> None:
        self._history.clear()

    # ---------------------------------------------------------------- Layer 2 & 3: 会话提炼与人设微调
    def consolidate_session(self, llm) -> dict[str, Any]:
        if not self._unsummarized:
            return {"added": 0, "updated": 0, "evolved": False}

        user = str(self.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        transcript = "\n".join(
            f"{user if m['role'] == 'user' else 'MOSS'}: {m['text']}"
            for m in self._unsummarized
        )
        prompt = (
            f"请从以下 {user} 与 MOSS 的对话中，提炼值得长期记住的关于 {user} 的信息。\n"
            "规则：\n"
            f"1. 只提炼稳定事实：{user} 的兴趣领域、偏好风格、正在做的项目、工作习惯、明确表达的观点。\n"
            "2. 忽略一次性寒暄（“你好”“晚安”）、天气查询或新闻正文复述。\n"
            "3. 若没有值得长期保存的新事实，返回空列表 memories=[]。\n\n"
            f"【对话记录】\n{transcript[:6000]}"
        )
        res = llm.structured(prompt, MemoryExtractResult, temperature=0.2)

        added = 0
        updated = 0
        now_tag = datetime.now().strftime("%Y%m%d%H%M%S")
        for idx, item in enumerate(res.memories):
            fact = (item.fact or "").strip()
            if len(fact) < 4:
                continue
            kind = item.kind if item.kind in VALID_KINDS else "fact"
            imp = max(1, min(10, int(item.importance)))

            # 去重合并：若已有非常相似的记忆则更新
            dup_id: str | None = None
            dup_created: str | None = None
            if self.store.memories.count() > 0:
                hits = self.store.search_memories(fact, top_k=1)
                if hits and hits[0]["score"] >= 0.90:
                    dup_id = hits[0]["id"]
                    dup_created = str((hits[0]["metadata"] or {}).get("created_at") or "") or None

            if dup_id:
                self.store.update_memory(dup_id, fact, kind=kind, importance=imp, created_at=dup_created)
                updated += 1
            else:
                h = hashlib.sha1(fact.encode("utf-8")).hexdigest()[:6]
                mem_id = f"mem:{now_tag}_{idx}_{h}"
                self.store.add_memory(mem_id, fact, kind=kind, importance=imp)
                added += 1

        p = self.persona.load()
        session_count = int(p.get("session_count", 0)) + 1
        p["session_count"] = session_count
        self.persona.save(p)

        evolve_every = max(1, int(self.cfg.get_path("agent.persona_evolve_every", 3)))
        evolved = False
        if session_count % evolve_every == 0 and (added + updated > 0 or len(self._unsummarized) >= 4):
            try:
                all_mems = self.store.list_memories(limit=30)
                self.persona.evolve_impression(llm, all_mems, transcript)
                evolved = True
            except Exception as e:  # noqa: BLE001
                log.warning("人设印象微调失败: %s", e)

        self._unsummarized.clear()
        return {"added": added, "updated": updated, "evolved": evolved}

    # ---------------------------------------------------------------- 管理界面 CRUD
    def list_all(self) -> list[dict[str, Any]]:
        return self.store.list_memories()

    def add_manual(self, text: str, *, kind: str = "fact", importance: int = 7) -> str:
        text = text.strip()
        kind = kind if kind in VALID_KINDS else "fact"
        imp = max(1, min(10, int(importance)))
        h = hashlib.sha1(text.encode("utf-8")).hexdigest()[:6]
        mem_id = f"mem:manual_{datetime.now().strftime('%Y%m%d%H%M%S')}_{h}"
        self.store.add_memory(mem_id, text, kind=kind, importance=imp)
        return mem_id

    def update(self, mem_id: str, text: str, *, kind: str = "fact", importance: int = 7, created_at: str | None = None) -> None:
        kind = kind if kind in VALID_KINDS else "fact"
        imp = max(1, min(10, int(importance)))
        self.store.update_memory(mem_id, text.strip(), kind=kind, importance=imp, created_at=created_at)

    def delete(self, mem_id: str) -> None:
        self.store.delete_memory(mem_id)
