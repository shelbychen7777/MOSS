"""记忆与人设管理界面：查看/新增/编辑/删除长期记忆，调整 MOSS 核心人设与关系印象。"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..agent.memory import VALID_KINDS, MemoryManager
from ..agent.persona import (
    PersonaManager,
    extract_title_from_personality,
    replace_title_in_personality,
)
from ..config import save_config
from .icons import bind_icon, bind_tab_icon, refresh_icons
from .theme import DEFAULT_THEME, normalize_theme

log = logging.getLogger(__name__)

_KIND_LABELS = {
    "preference": "偏好",
    "fact": "事实",
    "project": "项目",
    "habit": "习惯",
    "opinion": "观点",
}


class _MemoryEditDialog(QDialog):
    def __init__(
        self,
        *,
        title: str,
        text: str = "",
        kind: str = "fact",
        importance: int = 7,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(420, 220)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self._kind = QComboBox()
        for k in VALID_KINDS:
            self._kind.addItem(f"{_KIND_LABELS.get(k, k)} ({k})", k)
        idx = self._kind.findData(kind)
        if idx >= 0:
            self._kind.setCurrentIndex(idx)
        form.addRow("类型：", self._kind)

        self._imp = QSpinBox()
        self._imp.setRange(1, 10)
        self._imp.setValue(int(importance))
        form.addRow("重要度：", self._imp)

        self._text = QPlainTextEdit(text)
        self._text.setPlaceholderText("例如：B0SS 正在用 PySide6 开发桌宠机器人，关注开源多模态模型。")
        self._text.setMaximumHeight(90)
        form.addRow("记忆内容：", self._text)

        layout.addLayout(form)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def values(self) -> tuple[str, str, int]:
        return (
            self._text.toPlainText().strip(),
            str(self._kind.currentData() or "fact"),
            self._imp.value(),
        )


class MemoryWidget(QWidget):
    persona_updated = Signal()

    def __init__(self, memory: MemoryManager, persona: PersonaManager, parent=None, *, theme_id: str = DEFAULT_THEME):
        super().__init__(parent)
        self.memory = memory
        self.persona = persona
        self._theme_id = normalize_theme(theme_id)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self._tabs = QTabWidget()
        root.addWidget(self._tabs, 1)

        # ---- Tab 1: 长期记忆
        mem_tab = QWidget()
        mem_tab.setObjectName("TransparentHost")
        ml = QVBoxLayout(mem_tab)
        ml.setContentsMargins(8, 8, 8, 8)
        ml.setSpacing(10)

        self._mem_count = QLabel("正在读取长期记忆…")
        self._mem_count.setObjectName("BodyLabel")
        ml.addWidget(self._mem_count)

        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(lambda _: self._edit_memory())
        ml.addWidget(self._list, 1)

        m_btns = QHBoxLayout()
        for icon_name, label, slot in (
            ("plus", "新增记忆", self._add_memory),
            ("edit", "编辑", self._edit_memory),
            ("trash", "删除", self._delete_memory),
            ("refresh", "刷新", self.reload),
        ):
            b = QPushButton(label)
            bind_icon(b, icon_name, 14, theme_id=self._theme_id)
            b.clicked.connect(slot)
            m_btns.addWidget(b)
        m_btns.addStretch()
        ml.addLayout(m_btns)
        idx_mem = self._tabs.addTab(mem_tab, "长期记忆")
        bind_tab_icon(self._tabs, idx_mem, "knowledge", 15, theme_id=self._theme_id)

        # ---- Tab 2: 人设与关系印象
        per_tab = QWidget()
        per_tab.setObjectName("TransparentHost")
        pl = QVBoxLayout(per_tab)
        pl.setContentsMargins(8, 8, 8, 8)
        pl.setSpacing(10)

        self._meta_lbl = QLabel()
        self._meta_lbl.setObjectName("MutedLabel")
        pl.addWidget(self._meta_lbl)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(QLabel("对我的称呼："))
        self._user_title_edit = QLineEdit()
        self._user_title_edit.setPlaceholderText("例如：B0SS / 老板 / 你的专属称呼（保存后全局同步）")
        self._user_title_edit.setMaximumWidth(280)
        title_row.addWidget(self._user_title_edit)
        title_row.addStretch()
        pl.addLayout(title_row)

        pl.addWidget(QLabel("核心人设（固定性格，不会自动漂移）："))
        self._core_edit = QPlainTextEdit()
        self._core_edit.setMinimumHeight(130)
        pl.addWidget(self._core_edit)

        self._rel_label = QLabel("对 B0SS 的关系与印象（会随对话周期微调，也可手动修改）：")
        pl.addWidget(self._rel_label)
        self._rel_edit = QPlainTextEdit()
        self._rel_edit.setMaximumHeight(110)
        pl.addWidget(self._rel_edit)

        p_btns = QHBoxLayout()
        btn_save_p = QPushButton("保存人设")
        btn_save_p.setObjectName("PrimaryBtn")
        bind_icon(btn_save_p, "save", 14, color_role="primary", theme_id=self._theme_id)
        btn_save_p.clicked.connect(self._save_persona)
        btn_reset_p = QPushButton("恢复默认")
        bind_icon(btn_reset_p, "reset", 14, theme_id=self._theme_id)
        btn_reset_p.clicked.connect(self._reset_persona)
        p_btns.addWidget(btn_save_p)
        p_btns.addWidget(btn_reset_p)
        p_btns.addStretch()
        pl.addLayout(p_btns)
        idx_per = self._tabs.addTab(per_tab, "人设与印象")
        bind_tab_icon(self._tabs, idx_per, "memory", 15, theme_id=self._theme_id)
        self.reload()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)

    def reload(self) -> None:
        self._reload_memories()
        self._reload_persona()

    def _reload_memories(self) -> None:
        self._list.clear()
        try:
            items = self.memory.list_all()
        except Exception as e:  # noqa: BLE001
            self._mem_count.setText(f"读取长期记忆失败：{e}")
            return
        self._mem_count.setText(f"共 {len(items)} 条长期记忆（双击可编辑）：")
        for m in items:
            meta = m["metadata"]
            kind = _KIND_LABELS.get(str(meta.get("kind", "")), str(meta.get("kind", "事实")))
            imp = meta.get("importance", 5)
            day = meta.get("date", "")
            item = QListWidgetItem(f"[{day}] [{kind}·{imp}] {m['text']}")
            item.setData(Qt.UserRole, m)
            self._list.addItem(item)

    def _reload_persona(self) -> None:
        p = self.persona.load()
        user_title = str(p.get("user_title") or self.persona.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        evolved = p.get("last_evolved_at") or "尚未微调"
        self._meta_lbl.setText(
            f"已累计提炼会话：{p.get('session_count', 0)} 次　|　最近印象演化：{evolved}"
        )
        self._user_title_edit.setText(user_title)
        self._rel_label.setText(f"对 {user_title} 的关系与印象（会随对话周期微调，也可手动修改）：")
        self._core_edit.setPlainText(p.get("core_personality", ""))
        self._rel_edit.setPlainText(p.get("relationship_impression", ""))

    def _add_memory(self) -> None:
        dlg = _MemoryEditDialog(title="新增长期记忆", parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        text, kind, imp = dlg.values()
        if not text:
            return
        try:
            self.memory.add_manual(text, kind=kind, importance=imp)
            self._reload_memories()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "错误", f"写入记忆失败：{e}")

    def _edit_memory(self) -> None:
        cur = self._list.currentItem()
        if not cur or not cur.data(Qt.UserRole):
            return
        m = cur.data(Qt.UserRole)
        meta = m["metadata"]
        dlg = _MemoryEditDialog(
            title="编辑长期记忆",
            text=m["text"],
            kind=str(meta.get("kind", "fact")),
            importance=int(meta.get("importance", 5)),
            parent=self,
        )
        if dlg.exec() != QDialog.Accepted:
            return
        text, kind, imp = dlg.values()
        if not text:
            return
        try:
            self.memory.update(
                m["id"],
                text,
                kind=kind,
                importance=imp,
                created_at=str(meta.get("created_at") or "") or None,
            )
            self._reload_memories()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "错误", f"更新记忆失败：{e}")

    def _delete_memory(self) -> None:
        cur = self._list.currentItem()
        if not cur or not cur.data(Qt.UserRole):
            return
        m = cur.data(Qt.UserRole)
        if QMessageBox.question(self, "确认删除", f"确定删除这条记忆吗？\n\n{m['text']}") != QMessageBox.Yes:
            return
        try:
            self.memory.delete(m["id"])
            self._reload_memories()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "错误", f"删除失败：{e}")

    def _save_persona(self) -> None:
        p = self.persona.load()
        old_title = str(p.get("user_title") or self.persona.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        typed_title = self._user_title_edit.text().strip()
        core = self._core_edit.toPlainText().strip()
        rel = self._rel_edit.toPlainText().strip()

        new_title = typed_title or old_title
        # 若用户未改动“对我的称呼”输入框，但直接改了核心人设中的“称呼用户为‘...’”，自动同步
        if new_title == old_title and core:
            extracted = extract_title_from_personality(core)
            if extracted and extracted != old_title:
                new_title = extracted

        if new_title != old_title:
            if core:
                core = replace_title_in_personality(core, old_title, new_title)
            if rel and old_title in rel and new_title not in rel:
                rel = rel.replace(old_title, new_title)

        p["user_title"] = new_title
        if core:
            p["core_personality"] = core
        if rel:
            p["relationship_impression"] = rel
        self.persona.save(p)

        self.persona.cfg.set_path("persona.user_title", new_title)
        try:
            save_config(self.persona.cfg)
        except OSError as e:
            log.warning("保存用户称呼到 config.yaml 失败: %s", e)

        self._reload_persona()
        self.persona_updated.emit()
        QMessageBox.information(self, "已保存", f"MOSS 的人设与印象已更新（当前称呼：{new_title}）！")

    def _reset_persona(self) -> None:
        if QMessageBox.question(self, "确认恢复", "要恢复为 MOSS 默认人设与印象吗？（长期记忆不会被删除）") != QMessageBox.Yes:
            return
        self.persona.reset_default()
        self._reload_persona()
        self.persona_updated.emit()


class MemoryDialog(QDialog):
    persona_updated = Signal()

    def __init__(self, memory: MemoryManager, persona: PersonaManager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MOSS · 记忆与人设管理")
        self.resize(640, 500)
        root = QVBoxLayout(self)
        self.widget = MemoryWidget(memory, persona, self)
        self.widget.persona_updated.connect(self.persona_updated)
        root.addWidget(self.widget, 1)
        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        close_row.addWidget(btn_close)
        root.addLayout(close_row)

    def reload(self) -> None:
        self.widget.reload()
