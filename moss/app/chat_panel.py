"""MOSS 悬浮对话面板：支持今日日报问答、历史检索、联网搜索与会话记忆提炼。"""
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeyEvent, QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..agent.chat_agent import AgentReply, MossAgent
from ..agent.reader import IMAGE_EXTS, is_supported_attachment
from ..llm import has_profile_key
from ..utils import open_in_browser
from .icons import bind_icon, refresh_icons
from .theme import DEFAULT_THEME, get_theme_id, get_theme_tokens, normalize_theme
from .worker import ChatWorker, ConsolidateWorker

_TOOL_BADGES = {
    "get_today_report": "今日日报",
    "search_history": "历史库",
    "web_search": "联网搜索",
    "fetch_webpage": "网页阅读",
    "recall_memory": "长期记忆",
}

_URL_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_CODE_RE = re.compile(r"`([^`]+)`")


def _render_inline_md(text: str, theme_id: str = DEFAULT_THEME) -> str:
    t = get_theme_tokens(theme_id)
    escaped = html.escape(text or "")
    escaped = _URL_RE.sub(
        rf'<a href="\2" style="color:{t["html_link"]}; text-decoration:none;">\1</a>',
        escaped,
    )
    escaped = _BOLD_RE.sub(r"<b>\1</b>", escaped)
    escaped = _CODE_RE.sub(
        rf'<code style="background:{t["html_code_bg"]}; padding:1px 5px; border-radius:4px;">\1</code>',
        escaped,
    )
    return escaped.replace("\n", "<br>")


class _ChatInput(QPlainTextEdit):
    submit_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            event.accept()
            self.submit_requested.emit()
            return
        super().keyPressEvent(event)


class ChatWidget(QWidget):
    thinking_started = Signal()
    replied_ready = Signal()
    memory_manager_requested = Signal()
    snip_requested = Signal()
    speak_requested = Signal(str)
    stop_speak_requested = Signal()
    link_clicked = Signal(str)

    def __init__(self, agent: MossAgent, parent=None):
        super().__init__(parent)
        self.agent = agent
        self.setAcceptDrops(True)

        self._theme_id = get_theme_id(getattr(agent, "cfg", None))
        self._chat_worker: ChatWorker | None = None
        self._consolidate_worker: ConsolidateWorker | None = None
        self._messages: list[dict] = []
        self._messages_html: list[str] = []
        self._pending_attachments: list[Path] = []
        self._last_reply_text: str = ""
        self._speaking: bool = False

        idle_min = max(1, int(agent.cfg.get_path("agent.idle_consolidate_min", 10)))
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(idle_min * 60 * 1000)
        self._idle_timer.timeout.connect(self._auto_consolidate)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 6)
        root.setSpacing(10)

        # 顶部栏
        top = QHBoxLayout()
        title = QLabel("MOSS · AI 科技情报员")
        title.setObjectName("PageTitle")
        top.addWidget(title)
        top.addStretch()

        self._speak_btn = QPushButton("朗读")
        self._speak_btn.setObjectName("CompactBtn")
        bind_icon(self._speak_btn, "volume", 15, theme_id=self._theme_id)
        self._speak_btn.setToolTip("朗读 MOSS 最新一条回复（需在设置中启用语音播报）")
        self._speak_btn.clicked.connect(self._on_speak_clicked)
        top.addWidget(self._speak_btn)

        for icon_name, text, slot in (
            ("memory", "记忆/人设", self.memory_manager_requested.emit),
            ("save", "整理记忆", self._manual_consolidate),
            ("trash", "清空上下文", self._clear_chat),
        ):
            b = QPushButton(text)
            b.setObjectName("CompactBtn")
            bind_icon(b, icon_name, 15, theme_id=self._theme_id)
            b.clicked.connect(slot)
            top.addWidget(b)
        root.addLayout(top)

        # 对话消息区
        self._view = QTextBrowser()
        self._view.setObjectName("ChatView")
        self._view.setOpenExternalLinks(False)
        self._view.setOpenLinks(False)
        self._view.anchorClicked.connect(lambda url: self.link_clicked.emit(url.toString()))
        root.addWidget(self._view, 1)

        # 快捷提问 + 附件/截图
        chips = QHBoxLayout()
        chips.setSpacing(8)
        for icon_name, label, prompt in (
            ("digest", "今日重点", "帮我总结一下今天 AI 日报里最值得关注的几件事"),
            ("sparkle", "热门开源", "今天有哪些值得关注的开源项目或新模型？"),
            ("globe", "搜最新动态", "请联网搜索一下今天或最近两天 AI 圈刚刚发生的最新重磅动态"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("ChipBtn")
            bind_icon(btn, icon_name, 14, color_role="accent", theme_id=self._theme_id)
            btn.clicked.connect(lambda _=False, p=prompt: self.send_message(p))
            chips.addWidget(btn)

        self._attach_btn = QPushButton("附件")
        self._attach_btn.setObjectName("CompactBtn")
        bind_icon(self._attach_btn, "paperclip", 14, theme_id=self._theme_id)
        self._attach_btn.setToolTip("选择图片或文档（PDF/Markdown/代码等），也可直接拖拽文件到窗口或小宠物身上")
        self._attach_btn.clicked.connect(self._pick_attachments)
        chips.addWidget(self._attach_btn)

        self._snip_btn = QPushButton("截图提问")
        self._snip_btn.setObjectName("AccentChipBtn")
        bind_icon(self._snip_btn, "scissors", 14, theme_id=self._theme_id)
        self._snip_btn.setToolTip("框选屏幕区域截图并附带提问（默认快捷键 Alt+Shift+M）")
        self._snip_btn.clicked.connect(self.snip_requested.emit)
        chips.addWidget(self._snip_btn)
        chips.addStretch()
        root.addLayout(chips)

        # 待发送附件栏
        self._att_bar = QWidget()
        self._att_bar.setObjectName("TransparentHost")
        self._att_layout = QHBoxLayout(self._att_bar)
        self._att_layout.setContentsMargins(0, 0, 0, 0)
        self._att_layout.setSpacing(6)
        self._att_bar.setVisible(False)
        root.addWidget(self._att_bar)

        # 状态提示
        self._status = QLabel("随时向我提问：今日日报、历史资讯、粘贴链接、拖拽图片/文档或截图问答～")
        self._status.setObjectName("MutedLabel")
        root.addWidget(self._status)

        # 输入区
        inp_row = QHBoxLayout()
        inp_row.setSpacing(8)
        self._input = _ChatInput()
        self._input.setPlaceholderText("给 MOSS 发消息…支持粘贴网页链接或拖拽图片/文档（Enter 发送，Shift+Enter 换行）")
        self._input.setMaximumHeight(74)
        self._input.submit_requested.connect(self._on_send_click)
        inp_row.addWidget(self._input, 1)

        self._send_btn = QPushButton("发送")
        self._send_btn.setObjectName("PrimaryBtn")
        self._send_btn.setMinimumHeight(52)
        self._send_btn.setMinimumWidth(84)
        bind_icon(self._send_btn, "send", 15, color_role="primary", theme_id=self._theme_id)
        self._send_btn.clicked.connect(self._on_send_click)
        inp_row.addWidget(self._send_btn)
        root.addLayout(inp_row)

        self._load_recent_history()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)
        self._rebuild_bubbles()

    def _render_bubble_block(self, rec: dict) -> str:
        t = get_theme_tokens(self._theme_id)
        body = _render_inline_md(rec["text"], self._theme_id)
        if rec["role"] == "user":
            att_html = ""
            attachment_names = rec.get("attachment_names") or []
            if attachment_names:
                chips = " ".join(
                    f'<span style="background:rgba(255,255,255,0.22); padding:1px 6px; '
                    f'border-radius:6px; font-size:11px;">附件: {html.escape(n)}</span>'
                    for n in attachment_names
                )
                att_html = f'<div style="margin-bottom:4px;">{chips}</div>'
            return (
                '<table width="100%" cellspacing="0" cellpadding="0" style="margin:6px 0;">'
                '<tr><td width="18%"></td>'
                '<td align="right">'
                f'<div style="background:{t["user_bubble_bg"]}; color:{t["user_bubble_text"]}; padding:9px 13px; '
                'border-radius:12px; display:inline-block; text-align:left;">'
                f"{att_html}{body}</div></td></tr></table>"
            )
        meta_html = ""
        tools = rec.get("tools") or []
        if tools:
            badges = " ".join(
                f'<span style="background:{t["html_tag_bg"]}; color:{t["html_tag_text"]}; padding:1px 6px; '
                f'border-radius:8px; font-size:11px;">{html.escape(_TOOL_BADGES.get(tl, tl))}</span>'
                for tl in tools
            )
            meta_html += f'<div style="margin-bottom:4px;">{badges}</div>'
        src_html = ""
        sources = rec.get("sources") or []
        if sources:
            links = " · ".join(
                f'<a href="{html.escape(s["url"])}" style="color:{t["html_link"]}; text-decoration:none;">'
                f'{html.escape((s.get("title") or s["url"])[:26])}</a>'
                for s in sources[:4]
                if s.get("url")
            )
            if links:
                src_html = f'<div style="margin-top:6px; font-size:11.5px; color:{t["html_sub"]};">参考：{links}</div>'
        return (
            '<table width="100%" cellspacing="0" cellpadding="0" style="margin:6px 0;">'
            '<tr><td align="left">'
            f'<div style="background:{t["bot_bubble_bg"]}; color:{t["bot_bubble_text"]}; '
            f'border:1px solid {t["bot_bubble_border"]}; padding:9px 13px; border-radius:12px;">'
            f"{meta_html}{body}{src_html}</div>"
            '</td><td width="12%"></td></tr></table>'
        )

    def _rebuild_bubbles(self) -> None:
        self._messages_html = [self._render_bubble_block(rec) for rec in self._messages]
        self._view.setHtml(
            "<html><body style=\"font-family:'Microsoft YaHei UI','Segoe UI'; font-size:13px;\">"
            + "".join(self._messages_html)
            + "</body></html>"
        )
        self._view.moveCursor(QTextCursor.End)

    def _user_title(self) -> str:
        return str(self.agent.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"

    def _load_recent_history(self) -> None:
        self._messages.clear()
        self._messages_html.clear()
        recent = self.agent.memory.recent_messages()
        if not recent:
            self._append_bubble(
                "model",
                f"{self._user_title()} 好！我是 MOSS。想问今天早报、查历史消息、让我联网搜点什么，或者单纯摸鱼聊天都可以～",
            )
            return
        for m in recent[-10:]:
            if m["role"] == "model" and m.get("text"):
                self._last_reply_text = m["text"]
            self._append_bubble(m["role"], m["text"], tools=m.get("tools") or [])

    def _append_bubble(
        self,
        role: str,
        text: str,
        *,
        tools: list[str] | None = None,
        sources: list[dict[str, str]] | None = None,
        attachment_names: list[str] | None = None,
    ) -> None:
        rec = {
            "role": role,
            "text": text,
            "tools": list(tools or []),
            "sources": list(sources or []),
            "attachment_names": list(attachment_names or []),
        }
        self._messages.append(rec)
        self._messages_html.append(self._render_bubble_block(rec))
        self._view.setHtml(
            "<html><body style=\"font-family:'Microsoft YaHei UI','Segoe UI'; font-size:13px;\">"
            + "".join(self._messages_html)
            + "</body></html>"
        )
        self._view.moveCursor(QTextCursor.End)

    def add_attachments(self, paths: Sequence[Path | str]) -> list[Path]:
        added: list[Path] = []
        existing = {p.resolve() for p in self._pending_attachments}
        for raw in paths:
            p = Path(raw)
            if not p.exists() or not p.is_file() or not is_supported_attachment(p):
                continue
            rp = p.resolve()
            if rp in existing:
                continue
            existing.add(rp)
            self._pending_attachments.append(p)
            added.append(p)
        if added:
            self._refresh_attachment_bar()
            self._status.setText(f"已附带 {len(self._pending_attachments)} 个附件，输入问题或直接点击发送")
            self._input.setFocus()
        return added

    def _remove_attachment(self, target: Path) -> None:
        self._pending_attachments = [p for p in self._pending_attachments if p != target]
        self._refresh_attachment_bar()

    def _refresh_attachment_bar(self) -> None:
        while self._att_layout.count():
            item = self._att_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for p in self._pending_attachments:
            chip = QPushButton(f"{p.name[:24]}  ×")
            chip.setObjectName("AttachmentChip")
            bind_icon(chip, "file_text", 13, theme_id=self._theme_id)
            chip.setToolTip(f"{p}\n点击移除")
            chip.clicked.connect(lambda _=False, target=p: self._remove_attachment(target))
            self._att_layout.addWidget(chip)
        self._att_layout.addStretch()
        self._att_bar.setVisible(bool(self._pending_attachments))

    def _pick_attachments(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择图片或文档附件",
            "",
            "支持的文件 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.pdf *.md *.markdown *.txt *.html *.htm *.json *.yaml *.yml *.py *.csv *.log);;所有文件 (*.*)",
        )
        if files:
            self.add_attachments(files)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # type: ignore[override]
        md = event.mimeData()
        if md and md.hasUrls():
            for u in md.urls():
                if u.isLocalFile() and is_supported_attachment(u.toLocalFile()):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # type: ignore[override]
        md = event.mimeData()
        if not md or not md.hasUrls():
            event.ignore()
            return
        paths = [
            Path(u.toLocalFile())
            for u in md.urls()
            if u.isLocalFile() and is_supported_attachment(u.toLocalFile())
        ]
        if paths:
            event.acceptProposedAction()
            self.add_attachments(paths)
        else:
            event.ignore()

    def _on_send_click(self) -> None:
        text = self._input.toPlainText().strip()
        atts = list(self._pending_attachments)
        if not text and not atts:
            return
        self._input.clear()
        self._pending_attachments.clear()
        self._refresh_attachment_bar()
        self.send_message(text, attachments=atts)

    def send_message(self, text: str, *, attachments: list[Path] | None = None) -> None:
        if self._chat_worker and self._chat_worker.isRunning():
            return
        atts = list(attachments or [])
        if not text.strip() and not atts:
            return
        self._idle_timer.stop()
        display_text = text.strip() or "请查看并分析这些附件"
        self._append_bubble("user", display_text, attachment_names=[p.name for p in atts])
        self._send_btn.setEnabled(False)
        self._status.setText("MOSS 正在思考…")
        self.thinking_started.emit()

        self._chat_worker = ChatWorker(
            self.agent,
            text,
            attachments=atts,
            persist=True,
            parent=self,
        )
        self._chat_worker.progress.connect(self._status.setText)
        self._chat_worker.replied.connect(self._on_replied)
        self._chat_worker.failed.connect(self._on_failed)
        self._chat_worker.start()

    def set_speaking(self, speaking: bool) -> None:
        self._speaking = bool(speaking)
        self._speak_btn.setText("停止" if self._speaking else "朗读")
        bind_icon(self._speak_btn, "stop" if self._speaking else "volume", 15, theme_id=self._theme_id)

    def _on_speak_clicked(self) -> None:
        if self._speaking:
            self.stop_speak_requested.emit()
            return
        if not self._last_reply_text.strip():
            self._status.setText("当前没有可朗读的 MOSS 回复。")
            return
        self.speak_requested.emit(self._last_reply_text)

    def _on_replied(self, reply: AgentReply) -> None:
        self._send_btn.setEnabled(True)
        self._status.setText("就绪")
        self._last_reply_text = reply.text or ""
        self._append_bubble("model", reply.text, tools=reply.tools_used, sources=reply.sources)
        self._idle_timer.start()
        self.replied_ready.emit()
        self._input.setFocus()

    def _on_failed(self, err: str) -> None:
        self._send_btn.setEnabled(True)
        self._status.setText(f"出错了：{err[:80]}")
        self._append_bubble("model", f"抱歉 {self._user_title()}，刚才连接大脑时出了点小故障：`{err}`")
        self._input.setFocus()

    def _clear_chat(self) -> None:
        if self.agent.memory.has_unsummarized():
            self._start_consolidate(silent=True)
        self.agent.memory.clear_short_term()
        self._messages.clear()
        self._messages_html.clear()
        self._append_bubble("model", f"好呀 {self._user_title()}，我们开启一段新对话吧！")

    def _manual_consolidate(self) -> None:
        if not self.agent.memory.has_unsummarized():
            self._status.setText("当前没有新的对话需要提炼。")
            return
        self._start_consolidate(silent=False)

    def _auto_consolidate(self) -> None:
        if self.agent.memory.has_unsummarized():
            self._start_consolidate(silent=True)

    def _start_consolidate(self, *, silent: bool) -> None:
        if self._consolidate_worker and self._consolidate_worker.isRunning():
            return
        if not has_profile_key(self.agent.cfg, "chat"):
            return
        if not silent:
            self._status.setText("正在提炼本次对话记忆…")
        self._consolidate_worker = ConsolidateWorker(self.agent, parent=self)
        self._consolidate_worker.completed.connect(
            lambda res: self._status.setText(
                f"已整理记忆：新增 {res['added']} 条，更新 {res['updated']} 条"
                + (f"（MOSS 对 {self._user_title()} 的印象也更新啦）" if res.get("evolved") else "")
            ) if not silent else None
        )
        self._consolidate_worker.failed.connect(
            lambda err: self._status.setText(f"记忆整理失败：{err[:60]}") if not silent else None
        )
        self._consolidate_worker.start()

    def stop_and_consolidate(self) -> None:
        self._idle_timer.stop()
        if self.agent.memory.has_unsummarized():
            self._start_consolidate(silent=True)

    def ask_about_article(self, title: str, url: str, snippet: str = "") -> None:
        clean_title = (title or url).strip()
        prompt = f"请用简体中文帮我总结《{clean_title}》的核心要点并做简要点评：\n{url}"
        if snippet.strip():
            prompt += f"\n\n（如无法联网，可参考正文节选：{snippet.strip()[:1200]}）"
        self._input.setPlainText(prompt)
        self._input.setFocus()
        self._status.setText(f"已填入文章《{clean_title[:24]}》的提问，按 Enter 发送或继续补充问题")


class ChatPanel(QDialog):
    thinking_started = Signal()
    replied_ready = Signal()
    memory_manager_requested = Signal()

    def __init__(self, agent: MossAgent, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MOSS · 与 B0SS 对话")
        self.resize(450, 590)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.widget = ChatWidget(agent, self)
        self.widget.link_clicked.connect(open_in_browser)
        layout.addWidget(self.widget)
        self.widget.thinking_started.connect(self.thinking_started)
        self.widget.replied_ready.connect(self.replied_ready)
        self.widget.memory_manager_requested.connect(self.memory_manager_requested)

    @property
    def _chat_worker(self):
        return self.widget._chat_worker

    @property
    def _consolidate_worker(self):
        return self.widget._consolidate_worker

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.widget.stop_and_consolidate()
        super().closeEvent(event)
