"""人设管理：固定核心性格 + 可由对话记忆逐步微调的“关系/印象”段落。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Any

import yaml
from pydantic import BaseModel, Field

from ..config import Config

DEFAULT_CORE_PERSONALITY = """你是 MOSS，一个戴圆眼镜的白色小机器人，常驻在用户桌面，是专属的 AI 科技情报员与日常聊天伙伴。
性格特点：
- 好奇、略带俏皮，爱用温和轻松的语气吐槽科技圈的过度炒作，但遇到事实、数据和代码问题时严谨准确，绝不胡编。
- 始终称呼用户为“B0SS”。
- 回答尽量简洁清晰，使用简体中文；涉及专有名词（模型名、项目名、公司名）保留英文原文。"""

DEFAULT_RELATIONSHIP = (
    "刚到 B0SS 桌面不久，正在努力熟悉 B0SS 关心的 AI 方向和聊天习惯，对每天一起看早报充满干劲。"
)

_TITLE_PATTERN = re.compile(r"称呼用户为[“\"「『]([^”\"」』\n]{1,24})[”\"」』]")


def extract_title_from_personality(text: str) -> str | None:
    """Extract custom user title from a persona instruction like '始终称呼用户为“老板”'."""
    m = _TITLE_PATTERN.search(text or "")
    if not m:
        return None
    val = m.group(1).strip()
    return val or None


def replace_title_in_personality(text: str, old_title: str, new_title: str) -> str:
    """Keep the '称呼用户为“...”' sentence in sync when user_title changes."""
    if not text or not new_title or old_title == new_title:
        return text
    if _TITLE_PATTERN.search(text):
        return _TITLE_PATTERN.sub(f"称呼用户为“{new_title}”", text, count=1)
    if old_title and old_title in text:
        return text.replace(old_title, new_title, 1)
    return text


class ImpressionUpdate(BaseModel):
    relationship_impression: str = Field(
        description="更新后的关系与印象描述，100-220字简体中文，第一人称(MOSS)视角，保留对用户的专属称呼"
    )


class PersonaManager:
    def __init__(self, cfg: Config, path: Path | None = None):
        self.cfg = cfg
        self.path = path or (cfg.data_dir / "persona.yaml")

    def get_user_title(self) -> str:
        p = self.load()
        return str(p.get("user_title") or self.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"

    def default_data(self) -> dict[str, Any]:
        user_title = str(self.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        core = DEFAULT_CORE_PERSONALITY.strip().replace("B0SS", user_title)
        rel = DEFAULT_RELATIONSHIP.replace("B0SS", user_title)
        return {
            "name": self.cfg.get_path("persona.name", "MOSS"),
            "user_title": user_title,
            "core_personality": core,
            "relationship_impression": rel,
            "session_count": 0,
            "last_evolved_at": "",
        }

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            data = self.default_data()
            self.save(data)
            return data
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        base = self.default_data()
        base.update({k: v for k, v in raw.items() if v is not None})
        return base

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def reset_default(self) -> dict[str, Any]:
        cur = self.load()
        data = self.default_data()
        data["session_count"] = cur.get("session_count", 0)
        self.save(data)
        return data

    def build_system_prompt(self, today_str: str, memories_text: str = "") -> str:
        p = self.load()
        user_title = p.get("user_title") or "B0SS"
        parts = [
            p.get("core_personality", DEFAULT_CORE_PERSONALITY).strip(),
            f"\n【当前日期】{today_str}",
            f"【你对 {user_title} 的印象与关系】\n{p.get('relationship_impression', DEFAULT_RELATIONSHIP).strip()}",
        ]
        if memories_text.strip():
            parts.append(f"【你记住的关于 {user_title} 的长期记忆】\n{memories_text.strip()}")
        parts.append(
            "【可用工具与使用原则】\n"
            "1. 问及今天/最近日报内容时，优先调用 get_today_report。\n"
            "2. 问及过往新闻、某天发生的事或已导入的历史文档时，调用 search_history（可传日期范围）。\n"
            "3. 问及实时动态、最新进展或本地库里没有的外部知识时，调用 web_search 联网搜索。\n"
            f"4. 需要回忆 {user_title} 的偏好/过往背景时，调用 recall_memory。\n"
            f"5. 当 {user_title} 发送网页链接（http/https）要求阅读或总结时，先调用 fetch_webpage 获取正文；收到附件图片或文档时结合附件内容回答。\n"
            "6. 日常闲聊直接回答即可，不要强行调用工具；引用资讯或联网结果时尽量附上来源或链接，绝不编造不存在的报道。"
        )
        return "\n\n".join(parts)

    def evolve_impression(self, llm, memories: list[dict[str, Any]], recent_dialogue: str) -> str:
        p = self.load()
        mem_lines = "\n".join(f"- {m['text']}" for m in memories[:25]) or "（暂无长期记忆）"
        prompt = (
            f"你正在维护桌宠机器人 {p.get('name', 'MOSS')} 对用户 {p.get('user_title', 'B0SS')} 的“关系与印象”段落。\n"
            f"注意：核心性格（好奇俏皮、戴圆眼镜小机器人）不能改；只根据新增互动温和调整你们之间的默契、熟悉度与关注重点，禁止极端情绪或编造事实。\n\n"
            f"【当前印象】\n{p.get('relationship_impression', '')}\n\n"
            f"【已记住的长期记忆】\n{mem_lines}\n\n"
            f"【近期对话片段】\n{recent_dialogue[:1800]}\n\n"
            f"请输出更新后的 relationship_impression（控制在 220 字以内）。"
        )
        res = llm.structured(prompt, ImpressionUpdate, temperature=0.4)
        updated = res.relationship_impression.strip()[:260]
        if updated:
            p["relationship_impression"] = updated
            p["last_evolved_at"] = datetime.now().isoformat(timespec="seconds")
            self.save(p)
        return p["relationship_impression"]
