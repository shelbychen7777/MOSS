"""历史日报查看器与设置窗口。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import Config, save_config
from ..digest.pipeline import list_reports
from ..utils import open_file, open_folder, open_in_browser
from .autostart import is_autostart_enabled, set_autostart
from .icons import bind_icon, refresh_icons
from .skin import list_skins
from .theme import get_theme_id, normalize_theme
from .worker import ImportWorker, SearchWorker


class HistoryDialog(QDialog):
    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("MOSS · 历史日报")
        self.resize(560, 400)

        layout = QVBoxLayout(self)
        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(lambda _: self._open_html())
        layout.addWidget(self._list, 1)

        self._preview = QLabel("选择一份日报查看速览；双击可直接用浏览器打开。")
        self._preview.setWordWrap(True)
        self._preview.setObjectName("PreviewBox")
        layout.addWidget(self._preview)
        self._list.currentItemChanged.connect(self._on_select)

        tid = get_theme_id(cfg)
        btns = QHBoxLayout()
        for icon_name, text, slot in (
            ("globe", "打开 HTML", self._open_html),
            ("file_text", "打开 Markdown", self._open_md),
            ("folder", "打开文件夹", lambda: open_folder(self.cfg.data_dir / "reports")),
            ("refresh", "刷新", self.reload),
        ):
            b = QPushButton(text)
            bind_icon(b, icon_name, 14, theme_id=tid)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch()
        close_b = QPushButton("关闭")
        close_b.clicked.connect(self.close)
        btns.addWidget(close_b)
        layout.addLayout(btns)

        self.reload()

    def reload(self) -> None:
        self._list.clear()
        reports = list_reports(self.cfg)
        if not reports:
            item = QListWidgetItem("暂无历史日报")
            item.setFlags(Qt.NoItemFlags)
            self._list.addItem(item)
            self._preview.setText("还没有生成过任何日报。")
            return
        for r in reports:
            tag = "AI 完整版" if r["llm_used"] else "降级原始版"
            count = f" · {r['selected']} 条" if r["selected"] else ""
            item = QListWidgetItem(f"{r['date']}　[{tag}{count}]")
            item.setData(Qt.UserRole, r)
            self._list.addItem(item)
        self._list.setCurrentRow(0)

    def _current(self) -> dict | None:
        cur = self._list.currentItem()
        return cur.data(Qt.UserRole) if cur else None

    def _on_select(self, cur: QListWidgetItem | None) -> None:
        if not cur or not cur.data(Qt.UserRole):
            return
        r = cur.data(Qt.UserRole)
        text = r.get("overview") or "（此报告没有 AI 今日速览）"
        if r.get("moss_comment"):
            text += f"\n\n🤖 MOSS：{r['moss_comment']}"
        self._preview.setText(text)

    def _open_html(self) -> None:
        r = self._current()
        if r:
            open_in_browser(r["html_path"])

    def _open_md(self) -> None:
        r = self._current()
        if r and not open_file(r["md_path"]):
            QMessageBox.information(self, "提示", f"未找到 Markdown 文件：\n{r['md_path']}")


class SettingsDialog(QDialog):
    settings_saved = Signal()

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("MOSS · 设置")
        self.resize(440, 420)

        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)

        env_name = cfg.get_path("llm.api_key_env", "GEMINI_API_KEY")
        has_key = bool(cfg.api_key)
        key_lbl = QLabel(f"已检测到 ({env_name})" if has_key else f"未检测到环境变量 {env_name}")
        key_lbl.setProperty("state", "ok" if has_key else "warn")
        form.addRow("API Key 状态：", key_lbl)

        self._proxy = QLineEdit(cfg.get_path("network.proxy", "") or "")
        self._proxy.setPlaceholderText("例如 http://127.0.0.1:7897，留空直连")
        form.addRow("HTTP 代理：", self._proxy)

        self._model = QLineEdit(cfg.get_path("llm.model", "gemini-3.8-flash"))
        form.addRow("Gemini 模型：", self._model)

        self._lookback = QSpinBox()
        self._lookback.setRange(6, 168)
        self._lookback.setSuffix(" 小时")
        self._lookback.setValue(int(cfg.get_path("digest.lookback_hours", 30)))
        form.addRow("资讯回溯：", self._lookback)

        self._skin = QComboBox()
        cur_skin = cfg.get_path("pet.skin", "default")
        for sid, sname in list_skins():
            self._skin.addItem(f"{sname} ({sid})", sid)
        idx = self._skin.findData(cur_skin)
        if idx >= 0:
            self._skin.setCurrentIndex(idx)
        form.addRow("桌宠皮肤：", self._skin)

        self._scale = QDoubleSpinBox()
        self._scale.setRange(0.5, 2.5)
        self._scale.setSingleStep(0.1)
        self._scale.setDecimals(1)
        self._scale.setValue(float(cfg.get_path("pet.scale", 1.0)))
        form.addRow("显示缩放：", self._scale)

        self._sleep_sec = QSpinBox()
        self._sleep_sec.setRange(20, 3600)
        self._sleep_sec.setSuffix(" 秒")
        self._sleep_sec.setValue(int(cfg.get_path("pet.sleep_after_sec", 180)))
        form.addRow("空闲打盹：", self._sleep_sec)

        self._walk = QCheckBox("允许在屏幕上自由走动")
        self._walk.setChecked(bool(cfg.get_path("pet.autonomous_walk", True)))
        form.addRow("", self._walk)

        self._top = QCheckBox("桌宠始终置顶")
        self._top.setChecked(bool(cfg.get_path("pet.always_on_top", True)))
        form.addRow("", self._top)

        self._startup_check = QCheckBox("启动时若今日未生成则自动搜集日报")
        self._startup_check.setChecked(bool(cfg.get_path("schedule.auto_check_on_startup", True)))
        form.addRow("", self._startup_check)

        self._autostart = QCheckBox("随 Windows 开机自动启动")
        self._autostart.setChecked(is_autostart_enabled())
        form.addRow("", self._autostart)

        root.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _save(self) -> None:
        self.cfg.set_path("network.proxy", self._proxy.text().strip())
        if self._model.text().strip():
            self.cfg.set_path("llm.model", self._model.text().strip())
        self.cfg.set_path("digest.lookback_hours", self._lookback.value())
        if self._skin.currentData():
            self.cfg.set_path("pet.skin", self._skin.currentData())
        self.cfg.set_path("pet.scale", round(self._scale.value(), 2))
        self.cfg.set_path("pet.sleep_after_sec", self._sleep_sec.value())
        self.cfg.set_path("pet.autonomous_walk", self._walk.isChecked())
        self.cfg.set_path("pet.always_on_top", self._top.isChecked())
        self.cfg.set_path("schedule.auto_check_on_startup", self._startup_check.isChecked())
        save_config(self.cfg)
        try:
            set_autostart(self._autostart.isChecked())
        except OSError as e:
            QMessageBox.warning(self, "警告", f"设置开机自启失败：{e}")
        self.settings_saved.emit()
        self.accept()


class KnowledgeWidget(QWidget):
    link_clicked = Signal(str)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)
        self._imp_worker: ImportWorker | None = None
        self._sea_worker: SearchWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 6)
        root.setSpacing(10)

        # 统计栏
        self._stats_lbl = QLabel("正在读取知识库状态…")
        self._stats_lbl.setObjectName("StatsBanner")
        root.addWidget(self._stats_lbl)

        # 导入操作栏
        imp_row = QHBoxLayout()
        self._btn_dir = QPushButton("导入历史文件夹…")
        self._btn_file = QPushButton("导入单个文件…")
        self._btn_sync = QPushButton("同步已有日报入库")
        bind_icon(self._btn_dir, "folder", 14, theme_id=self._theme_id)
        bind_icon(self._btn_file, "file_text", 14, theme_id=self._theme_id)
        bind_icon(self._btn_sync, "refresh", 14, theme_id=self._theme_id)
        self._btn_dir.clicked.connect(self._import_folder)
        self._btn_file.clicked.connect(self._import_file)
        self._btn_sync.clicked.connect(self._sync_reports)
        for b in (self._btn_dir, self._btn_file, self._btn_sync):
            imp_row.addWidget(b)
        imp_row.addStretch()
        root.addLayout(imp_row)

        self._status_lbl = QLabel("支持导入 Markdown (.md)、HTML、TXT 与 PDF；自动提取日期并向量化入库。")
        self._status_lbl.setObjectName("MutedLabel")
        root.addWidget(self._status_lbl)

        # 检索栏
        sea_row = QHBoxLayout()
        self._query = QLineEdit()
        self._query.setPlaceholderText("输入关键词或问题进行语义检索，例如：小米开源端侧模型")
        self._query.returnPressed.connect(self._run_search)
        sea_row.addWidget(self._query, 3)

        self._date_from = QLineEdit()
        self._date_from.setPlaceholderText("起始 YYYY-MM-DD")
        self._date_from.setMaximumWidth(115)
        sea_row.addWidget(self._date_from)

        self._date_to = QLineEdit()
        self._date_to.setPlaceholderText("结束 YYYY-MM-DD")
        self._date_to.setMaximumWidth(115)
        sea_row.addWidget(self._date_to)

        self._section = QComboBox()
        for label, val in (
            ("全部板块", "all"),
            ("模型发布", "model"),
            ("产品与应用", "product"),
            ("开源项目", "opensource"),
            ("论文研究", "paper"),
            ("行业与融资", "industry"),
            ("历史导入", "imported"),
        ):
            self._section.addItem(label, val)
        sea_row.addWidget(self._section)

        self._btn_search = QPushButton("搜索")
        self._btn_search.setObjectName("PrimaryBtn")
        bind_icon(self._btn_search, "search", 14, color_role="primary", theme_id=self._theme_id)
        self._btn_search.clicked.connect(self._run_search)
        sea_row.addWidget(self._btn_search)
        root.addLayout(sea_row)

        # 结果列表 + 详情
        self._results = QListWidget()
        self._results.currentItemChanged.connect(self._on_select)
        self._results.itemDoubleClicked.connect(lambda _: self._open_selected())
        root.addWidget(self._results, 1)

        self._detail = QLabel("双击搜索结果可打开原链接或本地文档。")
        self._detail.setWordWrap(True)
        self._detail.setMinimumHeight(76)
        self._detail.setObjectName("PreviewBox")
        root.addWidget(self._detail)

        foot = QHBoxLayout()
        btn_open = QPushButton("打开选中条目")
        bind_icon(btn_open, "external", 14, theme_id=self._theme_id)
        btn_open.clicked.connect(self._open_selected)
        foot.addWidget(btn_open)
        foot.addStretch()
        root.addLayout(foot)

        self.refresh_stats()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)

    def refresh_stats(self) -> None:
        try:
            from ..knowledge.chroma_store import KnowledgeStore
            s = KnowledgeStore(self.cfg).stats()
            self._stats_lbl.setText(
                f"资讯条目: {s['news']}　|　报告与导入段落: {s['reports']}　|　"
                f"已导入文件: {s['imported_files']}　|　长期记忆: {s['memories']}"
            )
        except Exception as e:  # noqa: BLE001
            self._stats_lbl.setText(f"读取知识库状态失败：{e}")

    def _set_busy(self, busy: bool) -> None:
        for b in (self._btn_dir, self._btn_file, self._btn_sync, self._btn_search):
            b.setEnabled(not busy)

    def _import_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择包含历史文档的文件夹")
        if folder:
            self._start_import("import", folder)

    def _import_file(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "选择要导入的历史文档",
            "",
            "支持的文件 (*.md *.markdown *.html *.htm *.txt *.pdf)",
        )
        if fp:
            self._start_import("import", fp)

    def _sync_reports(self) -> None:
        self._start_import("sync_reports", "")

    def _start_import(self, mode: str, target: str) -> None:
        if self._imp_worker and self._imp_worker.isRunning():
            return
        self._set_busy(True)
        self._status_lbl.setText("正在处理，请稍候…")
        self._imp_worker = ImportWorker(self.cfg, mode=mode, target_path=target, parent=self)
        self._imp_worker.progress.connect(self._status_lbl.setText)
        self._imp_worker.completed.connect(self._on_import_done)
        self._imp_worker.failed.connect(self._on_import_err)
        self._imp_worker.start()

    def _on_import_done(self, res) -> None:
        self._set_busy(False)
        self.refresh_stats()
        if isinstance(res, dict):
            self._status_lbl.setText(
                f"已同步 {res['files']} 份日报（资讯 {res['news']} 条，报告段落 {res['reports']} 个）。"
            )
        else:
            msg = (
                f"扫描 {res.files_scanned} 个文件，导入 {res.files_imported} 个，"
                f"写入 {res.chunks_added} 个文本块"
            )
            if res.errors:
                msg += f"（{len(res.errors)} 个出错）"
            self._status_lbl.setText(msg)

    def _on_import_err(self, err: str) -> None:
        self._set_busy(False)
        self._status_lbl.setText(f"导入失败：{err}")

    def _run_search(self) -> None:
        q = self._query.text().strip()
        if not q or (self._sea_worker and self._sea_worker.isRunning()):
            return
        self._set_busy(True)
        self._status_lbl.setText(f"正在检索「{q}」…")
        self._sea_worker = SearchWorker(
            self.cfg,
            query=q,
            date_from=self._date_from.text().strip() or None,
            date_to=self._date_to.text().strip() or None,
            section=self._section.currentData(),
            parent=self,
        )
        self._sea_worker.completed.connect(self._on_search_done)
        self._sea_worker.failed.connect(self._on_search_err)
        self._sea_worker.start()

    def _on_search_done(self, hits: list) -> None:
        self._set_busy(False)
        self._results.clear()
        if not hits:
            self._status_lbl.setText("未找到相关内容。")
            self._detail.setText("尝试换一个关键词或放宽日期范围。")
            return
        self._status_lbl.setText(f"共找到 {len(hits)} 条相关记录：")
        for h in hits:
            m = h["metadata"]
            day = m.get("date") or "?"
            src = m.get("source") or h["collection"]
            title = m.get("title") or h["text"].splitlines()[0][:50]
            item = QListWidgetItem(f"[{h['score']:.2f}] {day} · {src} · {title}")
            item.setData(Qt.UserRole, h)
            self._results.addItem(item)
        self._results.setCurrentRow(0)

    def _on_search_err(self, err: str) -> None:
        self._set_busy(False)
        self._status_lbl.setText(f"检索失败：{err}")

    def _on_select(self, cur: QListWidgetItem | None) -> None:
        if not cur or not cur.data(Qt.UserRole):
            return
        h = cur.data(Qt.UserRole)
        m = h["metadata"]
        meta_line = f"来源：{m.get('source', '')}　日期：{m.get('date', '')}　相似度：{h['score']:.3f}"
        self._detail.setText(f"{meta_line}\n\n{h['text'][:420]}")

    def _open_selected(self) -> None:
        cur = self._results.currentItem()
        if not cur or not cur.data(Qt.UserRole):
            return
        m = cur.data(Qt.UserRole)["metadata"]
        if m.get("url"):
            self.link_clicked.emit(m["url"])
        elif m.get("file_path"):
            fp = m["file_path"]
            if str(fp).lower().endswith((".html", ".htm")):
                open_in_browser(fp)
            else:
                open_file(fp)


class KnowledgeDialog(QDialog):
    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MOSS · 本地知识库与历史导入")
        self.resize(680, 520)
        root = QVBoxLayout(self)
        self.widget = KnowledgeWidget(cfg, self)
        self.widget.link_clicked.connect(open_in_browser)
        root.addWidget(self.widget, 1)
        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        foot.addWidget(btn_close)
        root.addLayout(foot)

    def refresh_stats(self) -> None:
        self.widget.refresh_stats()

