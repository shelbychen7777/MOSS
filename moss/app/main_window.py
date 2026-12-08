"""MOSS 现代桌面应用主窗口：左侧导航 + 日报阅读 / 对话 / 知识库 / 记忆人设 / 皮肤 / 设置。"""
from __future__ import annotations

import copy
import json
import re
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..agent.chat_agent import MossAgent
from ..config import BUNDLE_DIR, ROOT, Config, save_config
from ..digest.bookmarks import BookmarkStore
from ..digest.pipeline import list_reports
from ..llm import (
    get_task_profile_name,
    has_profile_key,
    list_profiles,
    resolve_profile_api_key,
    validate_profile_name,
)
from ..tts import (
    EDGE_RATES,
    EDGE_VOICES,
    VOICES_DIR,
    build_digest_speech_text,
    import_voice_pack,
    list_voice_packs,
)
from ..utils import open_file, open_folder, open_in_browser
from .article_viewer import ArticleViewerWidget
from .autostart import is_autostart_enabled, set_autostart
from .chat_panel import ChatWidget
from .companion import CompanionManager
from .dialogs import KnowledgeWidget
from .hotkey import parse_hotkey
from .icons import bind_icon, bind_tab_icon, refresh_icons
from .memory_dialog import MemoryWidget
from .shortcuts import create_desktop_shortcut, create_start_menu_shortcut
from .skin import BUILTIN_SKINS, SKINS_DIR, Skin, delete_custom_skin, import_skin_pack, list_skins, load_skin
from .theme import (
    DEFAULT_THEME,
    THEMES_DIR,
    THEME_META,
    VALID_THEMES,
    CosmosBackdrop,
    apply_window_titlebar_theme,
    delete_custom_theme,
    get_theme_id,
    import_theme_pack,
    is_dark_theme,
    list_themes,
    normalize_theme,
    render_qt_html,
    render_theme_swatch,
)
from .worker import PeriodicWorker


def _set_widget_prop(widget: QWidget, name: str, value: object) -> None:
    widget.setProperty(name, value)
    st = widget.style()
    st.unpolish(widget)
    st.polish(widget)


def _setup_transparent_scroll(scroll: QScrollArea, content: QWidget) -> None:
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setAutoFillBackground(False)
    scroll.viewport().setAutoFillBackground(False)
    content.setObjectName("TransparentHost")
    scroll.setWidget(content)


class PeriodicDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("生成周报 / 月报 / 趋势复盘")
        self.resize(390, 210)

        root = QVBoxLayout(self)
        form = QFormLayout()
        self._kind = QComboBox()
        self._kind.addItem("最近 7 天（周报）", "weekly")
        self._kind.addItem("本月至今（月报）", "monthly")
        self._kind.addItem("自定义日期区间", "custom")
        self._kind.currentIndexChanged.connect(self._apply_preset)
        form.addRow("报告类型：", self._kind)

        today = QDate.currentDate()
        self._from = QDateEdit(today.addDays(-6))
        self._from.setCalendarPopup(True)
        self._from.setDisplayFormat("yyyy-MM-dd")
        form.addRow("起始日期：", self._from)

        self._to = QDateEdit(today)
        self._to.setCalendarPopup(True)
        self._to.setDisplayFormat("yyyy-MM-dd")
        form.addRow("结束日期：", self._to)
        root.addLayout(form)

        tip = QLabel("将基于本地已生成的日报数据进行跨天趋势归纳，并自动写入知识库。")
        tip.setWordWrap(True)
        tip.setObjectName("MutedLabel")
        root.addWidget(tip)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("开始生成")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    def _apply_preset(self) -> None:
        kind = self._kind.currentData()
        today = QDate.currentDate()
        self._to.setDate(today)
        if kind == "weekly":
            self._from.setDate(today.addDays(-6))
        elif kind == "monthly":
            self._from.setDate(QDate(today.year(), today.month(), 1))

    def selection(self) -> tuple[str, date, date]:
        d1 = self._from.date().toPython()
        d2 = self._to.date().toPython()
        return str(self._kind.currentData() or "weekly"), d1, d2


class ReportReaderWidget(QWidget):
    refresh_requested = Signal()
    speak_requested = Signal(str)
    stop_speak_requested = Signal()
    link_clicked = Signal(str)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)
        self._bookmarks = BookmarkStore(cfg)
        self._current_report: dict | None = None
        self._current_digest: dict | None = None
        self._periodic_worker: PeriodicWorker | None = None
        self._pending_select_slug: str | None = None
        self._speaking: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs, 1)

        # ---- Tab 1: 日报与周/月报
        rep_tab = QWidget()
        rep_tab.setObjectName("TransparentHost")
        rl = QVBoxLayout(rep_tab)
        rl.setContentsMargins(6, 6, 6, 6)
        rl.setSpacing(10)

        bar = QHBoxLayout()
        self._header = QLabel("今日与历史 AI 科技日报")
        self._header.setObjectName("PageTitle")
        bar.addWidget(self._header)
        bar.addStretch()

        self._btn_refresh = QPushButton("刷新今日日报")
        self._btn_refresh.setObjectName("PrimaryBtn")
        bind_icon(self._btn_refresh, "refresh", 14, color_role="primary", theme_id=self._theme_id)
        self._btn_refresh.clicked.connect(self.refresh_requested.emit)
        bar.addWidget(self._btn_refresh)

        self._btn_periodic = QPushButton("周报/月报…")
        bind_icon(self._btn_periodic, "chart", 14, theme_id=self._theme_id)
        self._btn_periodic.clicked.connect(self._open_periodic_dialog)
        bar.addWidget(self._btn_periodic)

        self._btn_speak = QPushButton("播报")
        bind_icon(self._btn_speak, "volume", 14, theme_id=self._theme_id)
        self._btn_speak.setToolTip("语音播报当前日报/周报内容（需在设置中启用语音播报）")
        self._btn_speak.clicked.connect(self._on_speak_clicked)
        bar.addWidget(self._btn_speak)

        self._btn_browser = QPushButton("浏览器")
        bind_icon(self._btn_browser, "globe", 14, theme_id=self._theme_id)
        self._btn_browser.clicked.connect(self._open_html)
        bar.addWidget(self._btn_browser)

        self._btn_md = QPushButton("MD")
        bind_icon(self._btn_md, "file_text", 14, theme_id=self._theme_id)
        self._btn_md.clicked.connect(self._open_md)
        bar.addWidget(self._btn_md)

        btn_dir = QPushButton("目录")
        bind_icon(btn_dir, "folder", 14, theme_id=self._theme_id)
        btn_dir.clicked.connect(lambda: open_folder(self.cfg.data_dir / "reports"))
        bar.addWidget(btn_dir)
        rl.addLayout(bar)

        self._progress_banner = QLabel()
        self._progress_banner.setObjectName("ProgressBanner")
        self._progress_banner.hide()
        rl.addWidget(self._progress_banner)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(8)

        self._list = QListWidget()
        self._list.setMinimumWidth(190)
        self._list.setMaximumWidth(250)
        self._list.currentItemChanged.connect(self._on_select)
        splitter.addWidget(self._list)

        self._browser = QTextBrowser()
        self._browser.setObjectName("ContentBrowser")
        self._browser.setOpenExternalLinks(False)
        self._browser.setOpenLinks(False)
        self._browser.anchorClicked.connect(self._on_anchor_clicked)
        splitter.addWidget(self._browser)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        rl.addWidget(splitter, 1)
        idx_rep = self._tabs.addTab(rep_tab, "日报与周/月报")
        bind_tab_icon(self._tabs, idx_rep, "digest", 15, theme_id=self._theme_id)

        # ---- Tab 2: 收藏夹 / 稍后阅读
        fav_tab = QWidget()
        fav_tab.setObjectName("TransparentHost")
        fl = QVBoxLayout(fav_tab)
        fl.setContentsMargins(6, 6, 6, 6)
        fl.setSpacing(10)

        f_top = QHBoxLayout()
        self._fav_count = QLabel("我的收藏夹")
        self._fav_count.setObjectName("PageTitle")
        f_top.addWidget(self._fav_count)
        f_top.addStretch()

        self._fav_filter = QComboBox()
        self._fav_filter.addItem("全部收藏", "all")
        self._fav_filter.addItem("未读", "unread")
        self._fav_filter.addItem("已读", "read")
        self._fav_filter.currentIndexChanged.connect(self.reload_bookmarks)
        f_top.addWidget(self._fav_filter)

        b_fav_ref = QPushButton("刷新")
        bind_icon(b_fav_ref, "refresh", 14, theme_id=self._theme_id)
        b_fav_ref.clicked.connect(self.reload_bookmarks)
        f_top.addWidget(b_fav_ref)
        fl.addLayout(f_top)

        self._fav_list = QListWidget()
        self._fav_list.currentItemChanged.connect(self._on_fav_select)
        self._fav_list.itemDoubleClicked.connect(lambda _: self._open_fav_url())
        fl.addWidget(self._fav_list, 1)

        self._fav_preview = QLabel("点击任意收藏条目查看详情；双击或点下方按钮打开原文。")
        self._fav_preview.setWordWrap(True)
        self._fav_preview.setMinimumHeight(68)
        self._fav_preview.setObjectName("PreviewBox")
        fl.addWidget(self._fav_preview)

        f_btns = QHBoxLayout()
        for icon_name, label, slot in (
            ("globe", "打开原文", self._open_fav_url),
            ("edit", "切换已读/未读", self._toggle_fav_read),
            ("trash", "移除收藏", self._remove_fav),
        ):
            b = QPushButton(label)
            bind_icon(b, icon_name, 14, theme_id=self._theme_id)
            b.clicked.connect(slot)
            f_btns.addWidget(b)
        f_btns.addStretch()
        fl.addLayout(f_btns)
        idx_fav = self._tabs.addTab(fav_tab, "收藏夹")
        bind_tab_icon(self._tabs, idx_fav, "star", 15, theme_id=self._theme_id)

        self.reload()
        self.reload_bookmarks()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)
        if self._current_digest is not None:
            self._render_current_digest(preserve_scroll=True)
        elif not list_reports(self.cfg):
            self.reload()

    def set_busy(self, busy: bool, text: str = "") -> None:
        self._btn_refresh.setEnabled(not busy)
        self._btn_periodic.setEnabled(not busy)
        if busy and text:
            self._progress_banner.setText(text)
            self._progress_banner.show()
        else:
            self._progress_banner.hide()

    def reload(self) -> None:
        prev_slug = self._pending_select_slug or (self._current_report.get("slug") if self._current_report else None)
        self._pending_select_slug = None
        self._list.clear()
        reports = list_reports(self.cfg)
        if not reports:
            self._current_report = None
            self._current_digest = None
            self._btn_browser.setEnabled(False)
            self._btn_md.setEnabled(False)
            sub_col = "#BFA8DA" if is_dark_theme(self._theme_id) else "#64748B"
            self._browser.setHtml(
                f"<html><body style='font-family:Microsoft YaHei UI; padding:30px; color:{sub_col};'>"
                "<h3>还没有生成任何 AI 科技日报</h3>"
                "<p>点击右上角 <b>“刷新今日日报”</b>，MOSS 会立刻去各大科技源帮你搜集整理！</p>"
                "</body></html>"
            )
            return

        self._btn_browser.setEnabled(True)
        self._btn_md.setEnabled(True)
        target_row = 0
        for idx, r in enumerate(reports):
            if r["kind"] == "daily":
                tag = "AI 完整版" if r["llm_used"] else "原始版"
                cnt = f" · {r['selected']}条" if r["selected"] else ""
                text = f"{r['date']}\n{tag}{cnt}"
            else:
                kind_lbl = "月度" if r["kind"] == "monthly" else "周期"
                text = f"{r['label']}\n{kind_lbl}趋势复盘"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, r)
            self._list.addItem(item)
            if prev_slug and r["slug"] == prev_slug:
                target_row = idx
        self._list.setCurrentRow(target_row)

    def _render_current_digest(self, *, preserve_scroll: bool = False) -> None:
        if not self._current_digest:
            return
        sb = self._browser.verticalScrollBar()
        pos = sb.value() if preserve_scroll else 0
        html_str = render_qt_html(
            self._current_digest,
            name=self.cfg.get_path("persona.name", "MOSS"),
            user=self.cfg.get_path("persona.user_title", "B0SS"),
            bookmarked_ids=self._bookmarks.saved_ids(),
            theme_id=self._theme_id,
        )
        self._browser.setHtml(html_str)
        if preserve_scroll:
            sb.setValue(pos)

    def _on_select(self, cur: QListWidgetItem | None) -> None:
        if not cur or not cur.data(Qt.UserRole):
            return
        r = cur.data(Qt.UserRole)
        self._current_report = r
        self._header.setText(
            f"AI 科技日报 · {r['date']}" if r["kind"] == "daily" else f"{r['label']}"
        )
        jp: Path = r["json_path"]
        if jp.exists():
            try:
                self._current_digest = json.loads(jp.read_text(encoding="utf-8"))
                self._render_current_digest(preserve_scroll=False)
                return
            except Exception:  # noqa: BLE001
                self._current_digest = None
        hp: Path = r["html_path"]
        if hp.exists():
            self._browser.setHtml(hp.read_text(encoding="utf-8"))

    def _find_entry(self, eid: str) -> dict | None:
        if not self._current_digest:
            return None
        for e in self._current_digest.get("top") or []:
            if str(e.get("id")) == eid:
                return e
        for sec in self._current_digest.get("sections") or []:
            for e in sec.get("entries") or []:
                if str(e.get("id")) == eid:
                    return e
        return None

    def _on_anchor_clicked(self, url) -> None:
        u = url.toString()
        if u.startswith("moss://bookmark/"):
            eid = u.removeprefix("moss://bookmark/").strip()
            entry = self._find_entry(eid)
            if entry:
                rep_date = str((self._current_digest or {}).get("date") or "")
                self._bookmarks.toggle(entry, report_date=rep_date)
                self._render_current_digest(preserve_scroll=True)
                self.reload_bookmarks()
            return
        self.link_clicked.emit(u)

    def set_speaking(self, speaking: bool) -> None:
        self._speaking = bool(speaking)
        self._btn_speak.setText("停止" if self._speaking else "播报")
        bind_icon(self._btn_speak, "stop" if self._speaking else "volume", 14, theme_id=self._theme_id)

    def _on_speak_clicked(self) -> None:
        if self._speaking:
            self.stop_speak_requested.emit()
            return
        if self._current_digest:
            text = build_digest_speech_text(self._current_digest, self.cfg)
        else:
            text = self._browser.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "提示", "当前没有可播报的报告内容。")
            return
        self.speak_requested.emit(text)

    def _open_periodic_dialog(self) -> None:
        if self._periodic_worker and self._periodic_worker.isRunning():
            return
        dlg = PeriodicDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        kind, d1, d2 = dlg.selection()
        self.set_busy(True, "正在汇总区间日报并提炼趋势…")
        self._periodic_worker = PeriodicWorker(self.cfg, kind=kind, date_from=d1, date_to=d2, parent=self)
        self._periodic_worker.progress.connect(lambda msg: self.set_busy(True, msg))
        self._periodic_worker.completed.connect(self._on_periodic_done)
        self._periodic_worker.failed.connect(self._on_periodic_err)
        self._periodic_worker.start()

    def _on_periodic_done(self, res) -> None:
        self.set_busy(False)
        self._pending_select_slug = res.slug
        self.reload()
        QMessageBox.information(self, "生成完成", f"已生成「{res.period_label}」（覆盖 {res.days_covered} 天日报）！")

    def _on_periodic_err(self, err: str) -> None:
        self.set_busy(False)
        QMessageBox.warning(self, "生成失败", f"生成周期报告失败：\n{err}")

    # ---- 收藏夹管理
    def reload_bookmarks(self) -> None:
        mode = str(self._fav_filter.currentData() or "all")
        all_items = self._bookmarks.list_all(filter_mode="all")
        items = self._bookmarks.list_all(filter_mode=mode)
        unread_cnt = sum(1 for x in all_items if not x.get("read", False))
        self._tabs.setTabText(1, f"收藏夹 ({len(all_items)})")
        self._fav_count.setText(f"共 {len(all_items)} 条收藏（未读 {unread_cnt} 条）")

        self._fav_list.clear()
        if not items:
            it = QListWidgetItem("暂无符合条件的收藏条目（在日报中点击 ☆ 收藏 即可添加）")
            it.setFlags(Qt.NoItemFlags)
            self._fav_list.addItem(it)
            self._fav_preview.setText("暂无收藏条目。")
            return
        for rec in items:
            state = "已读" if rec.get("read") else "未读"
            line = f"[{state}] [{rec.get('date') or '?'}] {rec.get('title')} ({rec.get('source') or ''})"
            it = QListWidgetItem(line)
            it.setData(Qt.UserRole, rec)
            self._fav_list.addItem(it)
        self._fav_list.setCurrentRow(0)

    def _current_fav(self) -> dict | None:
        cur = self._fav_list.currentItem()
        return cur.data(Qt.UserRole) if cur else None

    def _on_fav_select(self, cur: QListWidgetItem | None) -> None:
        if not cur or not cur.data(Qt.UserRole):
            return
        rec = cur.data(Qt.UserRole)
        self._fav_preview.setText(
            f"{rec.get('title')}\n来源：{rec.get('source')} · {rec.get('section_name')} · {rec.get('date')}\n\n{rec.get('summary') or ''}"
        )

    def _open_fav_url(self) -> None:
        rec = self._current_fav()
        if rec and rec.get("url"):
            self.link_clicked.emit(rec["url"])
            self._bookmarks.set_read(rec["id"], True)
            self.reload_bookmarks()

    def _toggle_fav_read(self) -> None:
        rec = self._current_fav()
        if rec:
            self._bookmarks.set_read(rec["id"], not rec.get("read", False))
            self.reload_bookmarks()

    def _remove_fav(self) -> None:
        rec = self._current_fav()
        if rec:
            self._bookmarks.remove(rec["id"])
            self.reload_bookmarks()
            self._render_current_digest(preserve_scroll=True)

    def _open_html(self) -> None:
        if self._current_report:
            open_in_browser(self._current_report["html_path"])

    def _open_md(self) -> None:
        if self._current_report:
            open_file(self._current_report["md_path"])


class UploadThemeDialog(QDialog):
    """Dialog to upload a custom window theme (image, folder, or .zip package)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("上传自定义窗口主题")
        self.setMinimumWidth(470)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(
            "支持直接上传背景图（PNG / JPG / WEBP）、主题文件夹或 .zip 主题包。\n"
            "推荐 1920×1080 及以上分辨率图片，系统会自动铺满居中裁剪并叠加柔光保护文字清晰度。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("MutedLabel")
        root.addWidget(hint)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(8)

        path_row = QHBoxLayout()
        path_row.setSpacing(6)
        self._path = QLineEdit()
        self._path.setPlaceholderText("请选择背景图、.zip 主题包或主题文件夹")
        self._path.setReadOnly(True)
        path_row.addWidget(self._path, 1)

        btn_file = QPushButton("选图片/ZIP…")
        btn_file.clicked.connect(self._pick_file)
        path_row.addWidget(btn_file)

        btn_dir = QPushButton("选文件夹…")
        btn_dir.clicked.connect(self._pick_dir)
        path_row.addWidget(btn_dir)
        form.addRow("主题素材：", path_row)

        self._name = QLineEdit()
        self._name.setPlaceholderText("留空则自动使用文件名或 theme.json 名称")
        form.addRow("显示名称：", self._name)

        self._base = QComboBox()
        self._base.addItem("自动识别图片明暗（推荐）", "auto")
        self._base.addItem("深色磨砂玻璃 (cosmos)", "cosmos")
        self._base.addItem("经典浅色卡片 (light)", "light")
        form.addRow("玻璃基底：", self._base)

        self._apply_now = QCheckBox("导入后立即切换为此窗口主题")
        self._apply_now.setChecked(True)
        form.addRow("", self._apply_now)
        root.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("开始导入")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _pick_file(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "选择窗口背景图或主题压缩包",
            "",
            "主题素材 (*.png *.jpg *.jpeg *.webp *.zip);;所有文件 (*.*)",
        )
        if fp:
            self._path.setText(fp)
            if not self._name.text().strip():
                self._name.setText(Path(fp).stem)

    def _pick_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择包含 theme.json 或背景图的主题目录")
        if folder:
            self._path.setText(folder)
            if not self._name.text().strip():
                self._name.setText(Path(folder).name)

    def _on_accept(self) -> None:
        if not self._path.text().strip():
            QMessageBox.information(self, "提示", "请先选择要上传的图片、目录或 .zip 压缩包。")
            return
        self.accept()

    def values(self) -> tuple[str, str, str, bool]:
        return (
            self._path.text().strip(),
            self._name.text().strip(),
            str(self._base.currentData() or "auto"),
            self._apply_now.isChecked(),
        )


class UploadSkinDialog(QDialog):
    """Dialog to upload a custom desktop pet skin (image, sequence folder, or .zip package)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("上传自定义桌宠皮肤")
        self.setMinimumWidth(470)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(
            "支持上传透明背景单张立绘（PNG / WEBP）、含多动作序列帧的皮肤文件夹，或标准 .zip 皮肤包。\n"
            "若仅上传单张图片或未附带 skin.json，系统将自动补全基础配置与预览图标。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("MutedLabel")
        root.addWidget(hint)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(8)

        path_row = QHBoxLayout()
        path_row.setSpacing(6)
        self._path = QLineEdit()
        self._path.setPlaceholderText("请选择角色图片、.zip 皮肤包或皮肤文件夹")
        self._path.setReadOnly(True)
        path_row.addWidget(self._path, 1)

        btn_file = QPushButton("选图片/ZIP…")
        btn_file.clicked.connect(self._pick_file)
        path_row.addWidget(btn_file)

        btn_dir = QPushButton("选文件夹…")
        btn_dir.clicked.connect(self._pick_dir)
        path_row.addWidget(btn_dir)
        form.addRow("皮肤素材：", path_row)

        self._name = QLineEdit()
        self._name.setPlaceholderText("留空则自动使用文件名或 skin.json 名称")
        form.addRow("皮肤名称：", self._name)

        self._apply_now = QCheckBox("导入后立即换上此桌面小宠物皮肤")
        self._apply_now.setChecked(True)
        form.addRow("", self._apply_now)
        root.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("开始导入")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _pick_file(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "选择桌宠角色图片或皮肤压缩包",
            "",
            "皮肤素材 (*.png *.webp *.jpg *.jpeg *.zip);;所有文件 (*.*)",
        )
        if fp:
            self._path.setText(fp)
            if not self._name.text().strip():
                self._name.setText(Path(fp).stem)

    def _pick_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择皮肤目录（含 skin.json 或序列帧图片）")
        if folder:
            self._path.setText(folder)
            if not self._name.text().strip():
                self._name.setText(Path(folder).name)

    def _on_accept(self) -> None:
        if not self._path.text().strip():
            QMessageBox.information(self, "提示", "请先选择要上传的图片、目录或 .zip 皮肤包。")
            return
        self.accept()

    def values(self) -> tuple[str, str, bool]:
        return (
            self._path.text().strip(),
            self._name.text().strip(),
            self._apply_now.isChecked(),
        )


class SkinsWidget(QWidget):
    theme_selected = Signal(str)
    themes_changed = Signal()
    skin_selected = Signal(str)
    skins_changed = Signal()
    scale_changed = Signal(float)
    toggle_pet_requested = Signal()
    walk_toggled = Signal(bool)
    top_toggled = Signal(bool)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)
        self._theme_cards: dict[str, QFrame] = {}
        self._theme_btns: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("外观与主题")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()

        self._btn_upload_theme = QPushButton("上传窗口主题")
        self._btn_upload_theme.setObjectName("PrimaryBtn")
        bind_icon(self._btn_upload_theme, "upload", 14, color_role="primary", theme_id=self._theme_id)
        self._btn_upload_theme.clicked.connect(self._upload_theme)
        top.addWidget(self._btn_upload_theme)

        self._btn_upload_skin = QPushButton("上传桌宠皮肤")
        bind_icon(self._btn_upload_skin, "upload", 14, theme_id=self._theme_id)
        self._btn_upload_skin.clicked.connect(self._upload_skin)
        top.addWidget(self._btn_upload_skin)

        btn_guide = QPushButton("外观指南")
        bind_icon(btn_guide, "file_text", 14, theme_id=self._theme_id)
        btn_guide.setToolTip("打开《窗口主题与桌宠皮肤自定义指南》")
        btn_guide.clicked.connect(self._open_guide)
        top.addWidget(btn_guide)

        btn_open = QPushButton("皮肤目录")
        bind_icon(btn_open, "folder", 14, theme_id=self._theme_id)
        btn_open.clicked.connect(lambda: open_folder(SKINS_DIR))
        top.addWidget(btn_open)

        btn_ref = QPushButton("刷新")
        bind_icon(btn_ref, "refresh", 14, theme_id=self._theme_id)
        btn_ref.clicked.connect(self.reload)
        top.addWidget(btn_ref)
        root.addLayout(top)

        # ---- 主题切换卡片区
        theme_card = QFrame()
        theme_card.setObjectName("Card")
        tl = QVBoxLayout(theme_card)
        tl.setContentsMargins(16, 12, 16, 12)
        tl.setSpacing(10)

        t_head = QHBoxLayout()
        t_lbl = QLabel("界面视觉主题")
        t_lbl.setObjectName("SectionTitle")
        t_head.addWidget(t_lbl)
        t_sub = QLabel("点击立即生效并保存，支持上传自定义壁纸 / 主题包")
        t_sub.setObjectName("MutedLabel")
        t_head.addWidget(t_sub)
        t_head.addStretch()

        btn_theme_dir = QPushButton("主题目录")
        btn_theme_dir.setObjectName("CompactBtn")
        bind_icon(btn_theme_dir, "folder", 13, theme_id=self._theme_id)
        btn_theme_dir.clicked.connect(self._open_themes_dir)
        t_head.addWidget(btn_theme_dir)
        tl.addLayout(t_head)

        self._theme_grid = QGridLayout()
        self._theme_grid.setSpacing(10)
        tl.addLayout(self._theme_grid)
        root.addWidget(theme_card)

        # ---- 桌宠外观参数卡片
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        cl = QHBoxLayout(ctrl_card)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.setSpacing(16)

        self._chk_pet = QCheckBox("显示桌面小宠物")
        self._chk_pet.clicked.connect(self.toggle_pet_requested.emit)
        cl.addWidget(self._chk_pet)

        self._chk_walk = QCheckBox("允许自由走动")
        self._chk_walk.toggled.connect(self.walk_toggled.emit)
        cl.addWidget(self._chk_walk)

        self._chk_top = QCheckBox("桌宠始终置顶")
        self._chk_top.toggled.connect(self.top_toggled.emit)
        cl.addWidget(self._chk_top)

        cl.addStretch()
        cl.addWidget(QLabel("显示缩放："))
        self._scale = QDoubleSpinBox()
        self._scale.setRange(0.5, 2.5)
        self._scale.setSingleStep(0.1)
        self._scale.setDecimals(1)
        self._scale.setValue(float(cfg.get_path("pet.scale", 1.0)))
        self._scale.valueChanged.connect(lambda v: self.scale_changed.emit(round(v, 2)))
        cl.addWidget(self._scale)
        root.addWidget(ctrl_card)

        # ---- 皮肤卡片滚动区
        scroll = QScrollArea()
        self._grid_host = QWidget()
        _setup_transparent_scroll(scroll, self._grid_host)
        self._grid = QGridLayout(self._grid_host)
        self._grid.setSpacing(14)
        self._grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        root.addWidget(scroll, 1)

        self._rebuild_theme_cards()
        self.reload()

    def _rebuild_theme_cards(self) -> None:
        while self._theme_grid.count():
            item = self._theme_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._theme_cards.clear()
        self._theme_btns.clear()

        for idx, spec in enumerate(list_themes()):
            tid = spec["id"]
            active = tid == self._theme_id
            tc = QFrame()
            tc.setObjectName("ThemeCard")
            _set_widget_prop(tc, "active", active)
            tcl = QHBoxLayout(tc)
            tcl.setContentsMargins(12, 10, 12, 10)
            tcl.setSpacing(12)

            swatch = QLabel()
            swatch.setFixedSize(124, 54)
            swatch.setPixmap(render_theme_swatch(tid, 124, 54))
            tcl.addWidget(swatch)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            t_name = QLabel(spec["name"])
            t_name.setObjectName("SectionTitle")
            t_desc = QLabel(spec["subtitle"])
            t_desc.setObjectName("MutedLabel")
            t_desc.setWordWrap(True)
            info_col.addWidget(t_name)
            info_col.addWidget(t_desc)
            tcl.addLayout(info_col, 1)

            btn_col = QVBoxLayout()
            btn_col.setSpacing(4)
            btn_t = QPushButton("当前使用中" if active else "启用")
            btn_t.setEnabled(not active)
            if not active:
                btn_t.setObjectName("PrimaryBtn")
            icon_name = "moon" if spec["base"] == "cosmos" else "sun"
            bind_icon(
                btn_t,
                icon_name,
                14,
                color_role="default" if active else "primary",
                theme_id=self._theme_id,
            )
            btn_t.clicked.connect(lambda _=False, target=tid: self.theme_selected.emit(target))
            btn_col.addWidget(btn_t)

            if not spec["is_builtin"]:
                btn_del = QPushButton("删除")
                btn_del.setObjectName("CompactBtn")
                bind_icon(btn_del, "trash", 13, theme_id=self._theme_id)
                btn_del.clicked.connect(
                    lambda _=False, target=tid, disp=spec["name"]: self._delete_theme(target, disp)
                )
                btn_col.addWidget(btn_del)

            tcl.addLayout(btn_col)
            self._theme_cards[tid] = tc
            self._theme_btns[tid] = btn_t
            self._theme_grid.addWidget(tc, idx // 2, idx % 2)

    def _open_themes_dir(self) -> None:
        THEMES_DIR.mkdir(parents=True, exist_ok=True)
        open_folder(THEMES_DIR)

    def _open_guide(self) -> None:
        for base in (ROOT, BUNDLE_DIR):
            cand = base / "docs" / "APPEARANCE_GUIDE.md"
            if cand.is_file():
                open_file(cand)
                return
        QMessageBox.information(self, "未找到指南", "未找到 docs/APPEARANCE_GUIDE.md 文件。")

    def _upload_theme(self) -> None:
        dlg = UploadThemeDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        src_path, name, base, apply_now = dlg.values()
        try:
            spec = import_theme_pack(src_path, name=name, base=base)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "上传窗口主题失败", str(e))
            return
        self._rebuild_theme_cards()
        self.themes_changed.emit()
        if apply_now:
            self.theme_selected.emit(spec["id"])
        QMessageBox.information(
            self,
            "主题导入成功",
            f"已导入窗口主题「{spec['name']}」(ID: {spec['id']})。",
        )

    def _upload_skin(self) -> None:
        dlg = UploadSkinDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        src_path, name, apply_now = dlg.values()
        try:
            sid, sname = import_skin_pack(src_path, name=name)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "上传桌宠皮肤失败", str(e))
            return
        self.reload()
        self.skins_changed.emit()
        if apply_now:
            self.skin_selected.emit(sid)
        QMessageBox.information(
            self,
            "皮肤导入成功",
            f"已导入桌宠皮肤「{sname}」(ID: {sid})。",
        )

    def _delete_theme(self, tid: str, display_name: str) -> None:
        ans = QMessageBox.question(
            self,
            "删除自定义主题",
            f"确定删除自定义窗口主题「{display_name}」({tid}) 吗？此操作会移除本地主题文件夹。",
        )
        if ans != QMessageBox.Yes:
            return
        was_active = self._theme_id == tid
        if not delete_custom_theme(tid):
            QMessageBox.warning(self, "删除失败", f"无法删除主题 {tid}。")
            return
        if was_active:
            self.theme_selected.emit(DEFAULT_THEME)
        self._rebuild_theme_cards()
        self.themes_changed.emit()

    def _delete_skin(self, sid: str, display_name: str) -> None:
        ans = QMessageBox.question(
            self,
            "删除自定义皮肤",
            f"确定删除自定义桌宠皮肤「{display_name}」({sid}) 吗？此操作会移除本地皮肤文件夹。",
        )
        if ans != QMessageBox.Yes:
            return
        cur_id = self.cfg.get_path("pet.skin", "default")
        if not delete_custom_skin(sid):
            QMessageBox.warning(self, "删除失败", f"无法删除皮肤 {sid}。")
            return
        if cur_id == sid:
            fallback = "moss_ai" if (SKINS_DIR / "moss_ai" / "skin.json").is_file() else "default"
            self.skin_selected.emit(fallback)
        else:
            self.reload()
        self.skins_changed.emit()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        self._rebuild_theme_cards()
        refresh_icons(self, self._theme_id)

    def sync_toggles(self, visible: bool, walk: bool, top: bool, scale: float) -> None:
        for w, val in ((self._chk_pet, visible), (self._chk_walk, walk), (self._chk_top, top)):
            w.blockSignals(True)
            w.setChecked(val)
            w.blockSignals(False)
        self._scale.blockSignals(True)
        self._scale.setValue(scale)
        self._scale.blockSignals(False)

    def reload(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        cur_id = self.cfg.get_path("pet.skin", "default")
        skins = list_skins()
        for idx, (sid, sname) in enumerate(skins):
            card = QFrame()
            card.setObjectName("Card")
            card.setFixedSize(220, 244)
            vl = QVBoxLayout(card)
            vl.setContentsMargins(14, 14, 14, 14)
            vl.setSpacing(8)
            vl.setAlignment(Qt.AlignCenter)

            preview = QLabel()
            preview.setObjectName("SkinPreview")
            preview.setFixedSize(112, 112)
            preview.setAlignment(Qt.AlignCenter)
            try:
                sk = load_skin(sid, 1.0)
                pm = sk.icon.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                preview.setPixmap(pm)
            except Exception:  # noqa: BLE001
                preview.setText("MOSS")
            vl.addWidget(preview, 0, Qt.AlignCenter)

            title = QLabel(sname)
            title.setAlignment(Qt.AlignCenter)
            title.setObjectName("SectionTitle")
            vl.addWidget(title)

            sub = QLabel(f"ID: {sid}")
            sub.setAlignment(Qt.AlignCenter)
            sub.setObjectName("MutedLabel")
            vl.addWidget(sub)

            act_row = QHBoxLayout()
            act_row.setSpacing(6)
            btn = QPushButton("当前使用中" if sid == cur_id else "使用此皮肤")
            if sid == cur_id:
                btn.setEnabled(False)
            else:
                btn.setObjectName("PrimaryBtn")
                btn.clicked.connect(lambda _=False, target=sid: self.skin_selected.emit(target))
            act_row.addWidget(btn, 1)

            if sid not in BUILTIN_SKINS:
                btn_del = QPushButton()
                btn_del.setObjectName("CompactBtn")
                btn_del.setToolTip("删除此自定义皮肤")
                bind_icon(btn_del, "trash", 14, theme_id=self._theme_id)
                btn_del.clicked.connect(
                    lambda _=False, target=sid, disp=sname: self._delete_skin(target, disp)
                )
                act_row.addWidget(btn_del)

            vl.addLayout(act_row)
            self._grid.addWidget(card, idx // 3, idx % 3)


def _split_keywords(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,，;；\n]+", text or "") if p.strip()]


class SourcesManagerWidget(QWidget):
    sources_saved = Signal()

    _BUILTINS = (
        ("hackernews", "Hacker News"),
        ("arxiv", "arXiv (AI/CL/LG/CV)"),
        ("hf_daily_papers", "Hugging Face Daily Papers"),
        ("hf_trending_models", "Hugging Face Trending Models"),
        ("github_trending", "GitHub Trending"),
    )

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(10)

        builtin_card = QFrame()
        builtin_card.setObjectName("Card")
        bl = QVBoxLayout(builtin_card)
        bl.setContentsMargins(14, 12, 14, 12)
        b_head = QLabel("内置聚合源开关")
        b_head.setObjectName("SectionTitle")
        bl.addWidget(b_head)
        row = QHBoxLayout()
        self._builtin_chks: dict[str, QCheckBox] = {}
        for key, label in self._BUILTINS:
            chk = QCheckBox(label)
            self._builtin_chks[key] = chk
            row.addWidget(chk)
        row.addStretch()
        bl.addLayout(row)
        root.addWidget(builtin_card)

        rss_card = QFrame()
        rss_card.setObjectName("Card")
        rl = QVBoxLayout(rss_card)
        rl.setContentsMargins(14, 12, 14, 12)
        r_head = QLabel("RSS 订阅源（勾选启停，可添加/删除自定义博客）")
        r_head.setObjectName("SectionTitle")
        rl.addWidget(r_head)

        self._rss_list = QListWidget()
        rl.addWidget(self._rss_list, 1)

        add_row = QHBoxLayout()
        self._new_name = QLineEdit()
        self._new_name.setPlaceholderText("源名称，如：机器之心")
        self._new_name.setMaximumWidth(160)
        self._new_url = QLineEdit()
        self._new_url.setPlaceholderText("RSS 地址，如：https://www.jiqizhixin.com/rss")
        btn_add = QPushButton("添加")
        bind_icon(btn_add, "plus", 14, theme_id=self._theme_id)
        btn_add.clicked.connect(self._add_feed)
        btn_del = QPushButton("删除选中")
        bind_icon(btn_del, "trash", 14, theme_id=self._theme_id)
        btn_del.clicked.connect(self._remove_feed)
        add_row.addWidget(self._new_name)
        add_row.addWidget(self._new_url, 1)
        add_row.addWidget(btn_add)
        add_row.addWidget(btn_del)
        rl.addLayout(add_row)

        save_row = QHBoxLayout()
        save_row.addStretch()
        btn_save = QPushButton("保存信息源配置")
        btn_save.setObjectName("PrimaryBtn")
        bind_icon(btn_save, "save", 14, color_role="primary", theme_id=self._theme_id)
        btn_save.clicked.connect(self._save)
        save_row.addWidget(btn_save)
        rl.addLayout(save_row)

        root.addWidget(rss_card, 1)
        self.reload()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)

    def reload(self) -> None:
        for key, chk in self._builtin_chks.items():
            chk.setChecked(bool(self.cfg.get_path(f"sources.{key}.enabled", True)))
        self._rss_list.clear()
        for f in (self.cfg.get_path("sources.rss.feeds", []) or []):
            item = QListWidgetItem(f"{f.get('name', '')} — {f.get('url', '')}")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if f.get("enabled", True) else Qt.Unchecked)
            item.setData(Qt.UserRole, {"name": f.get("name", ""), "url": f.get("url", "")})
            self._rss_list.addItem(item)

    def _add_feed(self) -> None:
        name = self._new_name.text().strip()
        url = self._new_url.text().strip()
        if not name or not url:
            QMessageBox.information(self, "提示", "请同时填写源名称和 RSS 地址。")
            return
        if not url.startswith(("http://", "https://")):
            QMessageBox.information(self, "提示", "RSS 地址需以 http:// 或 https:// 开头。")
            return
        item = QListWidgetItem(f"{name} — {url}")
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked)
        item.setData(Qt.UserRole, {"name": name, "url": url})
        self._rss_list.addItem(item)
        self._new_name.clear()
        self._new_url.clear()

    def _remove_feed(self) -> None:
        row = self._rss_list.currentRow()
        if row >= 0:
            self._rss_list.takeItem(row)

    def _save(self) -> None:
        for key, chk in self._builtin_chks.items():
            self.cfg.set_path(f"sources.{key}.enabled", chk.isChecked())
        feeds = []
        for i in range(self._rss_list.count()):
            it = self._rss_list.item(i)
            meta = dict(it.data(Qt.UserRole) or {})
            meta["enabled"] = it.checkState() == Qt.Checked
            feeds.append(meta)
        self.cfg.set_path("sources.rss.feeds", feeds)
        save_config(self.cfg)
        self.sources_saved.emit()
        QMessageBox.information(self, "已保存", f"已保存信息源配置（共 {len(feeds)} 个 RSS 源）。")


class CollapsibleSection(QFrame):
    """Expandable/collapsible section with header summary."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        *,
        expanded: bool = False,
        summary: str = "",
        nested: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._title = title
        self._summary = summary
        self._expanded = expanded

        if nested:
            self.setObjectName("NestedCard")
        else:
            self.setObjectName("Card")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14 if nested else 16, 10, 14 if nested else 16, 10)
        outer.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)

        self._toggle_btn = QPushButton()
        self._toggle_btn.setObjectName("SectionToggleBtn")
        self._toggle_btn.setFlat(True)
        self._toggle_btn.setCursor(Qt.PointingHandCursor)
        self._toggle_btn.clicked.connect(lambda: self.set_expanded(not self._expanded))
        header.addWidget(self._toggle_btn)

        header.addStretch(1)

        self._summary_lbl = QLabel(summary)
        self._summary_lbl.setObjectName("MutedLabel")
        header.addWidget(self._summary_lbl)
        outer.addLayout(header)

        self._body = QWidget()
        self._body.setObjectName("TransparentHost")
        self.body_layout = QVBoxLayout(self._body)
        self.body_layout.setContentsMargins(0, 4, 0, 2)
        self.body_layout.setSpacing(8)
        outer.addWidget(self._body)

        self._sync_header()
        self._body.setVisible(self._expanded)

    def _sync_header(self) -> None:
        arrow = "▾" if self._expanded else "▸"
        self._toggle_btn.setText(f"{arrow} {self._title}")
        self._summary_lbl.setText(self._summary)

    def set_summary(self, text: str) -> None:
        self._summary = text
        self._summary_lbl.setText(text)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded == expanded:
            return
        self._expanded = expanded
        self._body.setVisible(expanded)
        self._sync_header()
        self.toggled.emit(expanded)


_CUSTOM_MODEL_PRESETS = [
    ("自定义 OpenAI 兼容", "openai_compat", "", "gpt-4o-mini", "CUSTOM_LLM_API_KEY", False),
    ("DeepSeek 官方", "openai_compat", "https://api.deepseek.com/v1", "deepseek-chat", "DEEPSEEK_API_KEY", False),
    ("通义千问 DashScope", "openai_compat", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", "DASHSCOPE_API_KEY", False),
    ("OpenRouter", "openai_compat", "https://openrouter.ai/api/v1", "anthropic/claude-3.5-sonnet", "OPENROUTER_API_KEY", True),
    ("本地 Ollama / vLLM", "openai_compat", "http://127.0.0.1:11434/v1", "qwen2.5:14b", "", False),
    ("Google Gemini", "gemini", "", "gemini-3.8-flash", "GEMINI_API_KEY", True),
]


class CustomModelDialog(QDialog):
    """Modal dialog to add a user-defined LLM profile."""

    def __init__(self, existing_names: set[str], parent=None):
        super().__init__(parent)
        self.existing_names = existing_names
        self.setWindowTitle("接入自定义模型")
        self.setMinimumWidth(460)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel("支持接入任意 OpenAI 兼容接口（中转站、DeepSeek、OpenRouter、本地 Ollama/vLLM）或自定义 Gemini 配置。")
        hint.setWordWrap(True)
        hint.setObjectName("MutedLabel")
        root.addWidget(hint)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(8)

        self._preset = QComboBox()
        for label, *_ in _CUSTOM_MODEL_PRESETS:
            self._preset.addItem(label)
        self._preset.currentIndexChanged.connect(self._apply_preset)
        form.addRow("快速模板：", self._preset)

        self._name = QLineEdit()
        self._name.setPlaceholderText("如 my_gpt4o / qwen_max / local_llama（不可含 '.'）")
        form.addRow("配置档标识：", self._name)

        self._provider = QComboBox()
        self._provider.addItems(["openai_compat", "gemini"])
        form.addRow("接口协议：", self._provider)

        self._model = QLineEdit()
        self._model.setPlaceholderText("实际调用的 Model ID，如 gpt-4o-mini / qwen2.5:14b")
        form.addRow("模型名称：", self._model)

        self._base_url = QLineEdit()
        self._base_url.setPlaceholderText("如 https://api.openai.com/v1 或 http://127.0.0.1:11434/v1")
        form.addRow("Base URL：", self._base_url)

        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self._api_key = QLineEdit()
        self._api_key.setEchoMode(QLineEdit.Password)
        self._api_key.setPlaceholderText("可选：直接填入 API Key；留空则使用下方环境变量")
        key_row.addWidget(self._api_key, 1)
        show_btn = QCheckBox("显示")
        show_btn.toggled.connect(
            lambda on: self._api_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password)
        )
        key_row.addWidget(show_btn)
        form.addRow("API Key（直填）：", key_row)

        self._key_env = QLineEdit()
        self._key_env.setPlaceholderText("可选环境变量名，如 CUSTOM_LLM_API_KEY（本地无密钥可留空）")
        form.addRow("API Key 环境变量：", self._key_env)

        self._vision = QCheckBox("该模型支持图片 / 多模态视觉理解")
        form.addRow("", self._vision)

        self._set_as_chat = QCheckBox("接入后设为当前「对话助手模型」")
        self._set_as_chat.setChecked(True)
        form.addRow("", self._set_as_chat)

        self._set_as_digest = QCheckBox("接入后设为当前「日报总结模型」")
        self._set_as_digest.setChecked(False)
        form.addRow("", self._set_as_digest)

        root.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("接入模型")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._apply_preset(0)

    def _apply_preset(self, idx: int) -> None:
        if not (0 <= idx < len(_CUSTOM_MODEL_PRESETS)):
            return
        _label, prov, base_url, model, key_env, vision = _CUSTOM_MODEL_PRESETS[idx]
        self._provider.setCurrentText(prov)
        self._base_url.setText(base_url)
        self._model.setText(model)
        self._key_env.setText(key_env)
        self._vision.setChecked(vision)

    def _on_accept(self) -> None:
        try:
            clean = validate_profile_name(self._name.text())
        except ValueError as e:
            QMessageBox.warning(self, "配置档名称无效", str(e))
            return
        if clean in self.existing_names:
            QMessageBox.warning(self, "名称重复", f"配置档「{clean}」已存在，请换一个名称。")
            return
        if not self._model.text().strip():
            QMessageBox.warning(self, "缺少模型名称", "请填写模型名称（Model ID）。")
            return
        self.accept()

    def result_profile(self) -> tuple[str, dict, bool, bool]:
        name = validate_profile_name(self._name.text())
        cfg = {
            "provider": self._provider.currentText(),
            "model": self._model.text().strip(),
            "base_url": self._base_url.text().strip(),
            "api_key_env": self._key_env.text().strip(),
            "supports_vision": self._vision.isChecked(),
        }
        direct = self._api_key.text().strip()
        if direct:
            cfg["api_key"] = direct
        return name, cfg, self._set_as_chat.isChecked(), self._set_as_digest.isChecked()


class ModelsHotkeysWidget(QWidget):
    """Separated Digest Model settings, Chat/Custom Routing with collapsible details, and Hotkeys."""

    saved = Signal()

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)
        self._loading = False
        self._draft_profiles: dict[str, dict] = {}
        self._cur_edit_name: str = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        scroll = QScrollArea()
        outer.addWidget(scroll, 1)

        content = QWidget()
        _setup_transparent_scroll(scroll, content)
        root = QVBoxLayout(content)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(10)

        # ---- 第 1 部分: 日报总结模型设置
        digest_card = QFrame()
        digest_card.setObjectName("Card")
        dl = QVBoxLayout(digest_card)
        dl.setContentsMargins(16, 12, 16, 12)
        dl.setSpacing(8)

        d_title = QLabel("1. 日报总结模型设置")
        d_title.setObjectName("SectionTitle")
        dl.addWidget(d_title)

        d_desc = QLabel("用于每日自动抓报、筛选评分、头条解读以及周报/月报汇总。")
        d_desc.setObjectName("MutedLabel")
        dl.addWidget(d_desc)

        d_form = QFormLayout()
        d_form.setLabelAlignment(Qt.AlignRight)
        d_form.setSpacing(7)
        self._digest_combo = QComboBox()
        self._digest_combo.currentTextChanged.connect(self._on_route_changed)
        d_form.addRow("日报总结模型：", self._digest_combo)

        self._digest_info_lbl = QLabel()
        d_form.addRow("当前状态：", self._digest_info_lbl)
        dl.addLayout(d_form)
        root.addWidget(digest_card)

        # ---- 第 2 部分: 对话模型路由配置
        route_card = QFrame()
        route_card.setObjectName("Card")
        rl = QVBoxLayout(route_card)
        rl.setContentsMargins(16, 12, 16, 12)
        rl.setSpacing(8)

        r_title = QLabel("2. 对话模型路由配置")
        r_title.setObjectName("SectionTitle")
        rl.addWidget(r_title)

        r_desc = QLabel("指定日常对话、截图提问、文档阅读与工具调用使用的模型。")
        r_desc.setObjectName("MutedLabel")
        rl.addWidget(r_desc)

        r_form = QFormLayout()
        r_form.setLabelAlignment(Qt.AlignRight)
        r_form.setSpacing(7)
        self._chat_combo = QComboBox()
        self._chat_combo.currentTextChanged.connect(self._on_route_changed)
        r_form.addRow("对话助手模型：", self._chat_combo)

        self._chat_info_lbl = QLabel()
        r_form.addRow("路由状态：", self._chat_info_lbl)
        rl.addLayout(r_form)
        root.addWidget(route_card)

        # ---- 第 3 部分: 独立共用模型库 & 自定义模型接入
        lib_card = QFrame()
        lib_card.setObjectName("Card")
        ll = QVBoxLayout(lib_card)
        ll.setContentsMargins(16, 12, 16, 12)
        ll.setSpacing(10)

        l_title = QLabel("3. 模型库与自定义模型接入（全局共用）")
        l_title.setObjectName("SectionTitle")
        ll.addWidget(l_title)

        l_desc = QLabel("此处管理的所有模型配置同时供上方「1. 日报总结」与「2. 对话助手」共同选用。")
        l_desc.setObjectName("MutedLabel")
        ll.addWidget(l_desc)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._add_model_btn = QPushButton("接入自定义模型")
        bind_icon(self._add_model_btn, "plus", 14, theme_id=self._theme_id)
        self._add_model_btn.clicked.connect(self._open_custom_model_dialog)
        action_row.addWidget(self._add_model_btn)
        self._profiles_count_lbl = QLabel()
        self._profiles_count_lbl.setObjectName("MutedLabel")
        action_row.addWidget(self._profiles_count_lbl)
        action_row.addStretch()
        ll.addLayout(action_row)

        # 可折叠的模型详细参数编辑区（默认折叠）
        self._profiles_section = CollapsibleSection(
            "模型详细参数配置（日报与对话共用）",
            expanded=False,
            nested=True,
        )
        pl = self._profiles_section.body_layout

        sel_row = QHBoxLayout()
        sel_row.setSpacing(8)
        sel_row.addWidget(QLabel("选择配置档："))
        self._edit_profile = QComboBox()
        self._edit_profile.currentTextChanged.connect(self._on_edit_profile_changed)
        sel_row.addWidget(self._edit_profile, 1)
        self._add_btn_inner = QPushButton("新增")
        bind_icon(self._add_btn_inner, "plus", 14, theme_id=self._theme_id)
        self._add_btn_inner.clicked.connect(self._open_custom_model_dialog)
        sel_row.addWidget(self._add_btn_inner)
        self._del_profile_btn = QPushButton("删除")
        bind_icon(self._del_profile_btn, "trash", 14, theme_id=self._theme_id)
        self._del_profile_btn.clicked.connect(self._on_delete_profile_clicked)
        sel_row.addWidget(self._del_profile_btn)
        pl.addLayout(sel_row)

        p_form = QFormLayout()
        p_form.setLabelAlignment(Qt.AlignRight)
        p_form.setSpacing(7)

        self._provider_combo = QComboBox()
        self._provider_combo.addItems(["gemini", "openai_compat"])
        self._provider_combo.currentTextChanged.connect(self._on_field_edited)
        p_form.addRow("接口协议：", self._provider_combo)

        self._prof_model = QLineEdit()
        self._prof_model.textChanged.connect(self._on_field_edited)
        p_form.addRow("模型名称：", self._prof_model)

        self._prof_base_url = QLineEdit()
        self._prof_base_url.setPlaceholderText("OpenAI 兼容接口留空为官方端点，本地 Ollama 如 http://127.0.0.1:11434/v1")
        self._prof_base_url.textChanged.connect(self._on_field_edited)
        p_form.addRow("Base URL：", self._prof_base_url)

        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self._prof_api_key = QLineEdit()
        self._prof_api_key.setEchoMode(QLineEdit.Password)
        self._prof_api_key.setPlaceholderText("可选：直接填写入 config.yaml；留空则从下方环境变量读取")
        self._prof_api_key.textChanged.connect(self._on_field_edited)
        key_row.addWidget(self._prof_api_key, 1)
        self._show_key_chk = QCheckBox("显示")
        self._show_key_chk.toggled.connect(
            lambda on: self._prof_api_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password)
        )
        key_row.addWidget(self._show_key_chk)
        p_form.addRow("API Key（直填）：", key_row)

        self._prof_key_env = QLineEdit()
        self._prof_key_env.setPlaceholderText("如 GEMINI_API_KEY / DEEPSEEK_API_KEY / DASHSCOPE_API_KEY，本地 Ollama 留空")
        self._prof_key_env.textChanged.connect(self._on_field_edited)
        p_form.addRow("API Key 环境变量：", self._prof_key_env)

        self._prof_key_status = QLabel()
        p_form.addRow("密钥检测：", self._prof_key_status)

        self._prof_vision = QCheckBox("该模型支持图片/多模态视觉理解")
        self._prof_vision.toggled.connect(self._on_field_edited)
        p_form.addRow("", self._prof_vision)

        pl.addLayout(p_form)
        ll.addWidget(self._profiles_section)
        root.addWidget(lib_card)

        # ---- 第 4 部分: 全局快捷键（默认折叠）
        self._hotkeys_section = CollapsibleSection(
            "4. Windows 全局快捷键",
            expanded=False,
        )
        hl = self._hotkeys_section.body_layout

        hk_form = QFormLayout()
        hk_form.setLabelAlignment(Qt.AlignRight)
        hk_form.setSpacing(7)

        self._hk_enabled = QCheckBox("启用全局快捷键（后台驻留或桌面任意界面均可一键唤起）")
        self._hk_enabled.toggled.connect(lambda _=False: self._refresh_hotkey_summary())
        hk_form.addRow("", self._hk_enabled)

        self._hk_open_chat = QLineEdit()
        self._hk_open_chat.setPlaceholderText("例如 Alt+M")
        self._hk_open_chat.textChanged.connect(lambda _="": self._refresh_hotkey_summary())
        hk_form.addRow("唤起 MOSS 对话：", self._hk_open_chat)

        self._hk_snip_ask = QLineEdit()
        self._hk_snip_ask.setPlaceholderText("例如 Alt+Shift+M")
        self._hk_snip_ask.textChanged.connect(lambda _="": self._refresh_hotkey_summary())
        hk_form.addRow("截图问 MOSS：", self._hk_snip_ask)

        self._hk_status_lbl = QLabel("默认：Alt+M 对话 · Alt+Shift+M 截图提问")
        self._hk_status_lbl.setObjectName("MutedLabel")
        hk_form.addRow("注册状态：", self._hk_status_lbl)

        hl.addLayout(hk_form)
        root.addWidget(self._hotkeys_section)
        root.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(6, 0, 6, 4)
        btn_row.addStretch()
        self._save_btn = QPushButton("保存模型与快捷键")
        self._save_btn.setObjectName("PrimaryBtn")
        bind_icon(self._save_btn, "save", 14, color_role="primary", theme_id=self._theme_id)
        self._save_btn.clicked.connect(self._save)
        btn_row.addWidget(self._save_btn)
        outer.addLayout(btn_row)

        self.reload()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)

    def reload(self) -> None:
        self._loading = True
        try:
            profiles = list_profiles(self.cfg)
            self._draft_profiles = {k: dict(v) for k, v in profiles.items()}
            self._sync_profile_combos(
                digest_name=get_task_profile_name(self.cfg, "digest"),
                chat_name=get_task_profile_name(self.cfg, "chat"),
                edit_name=get_task_profile_name(self.cfg, "chat"),
            )

            self._hk_enabled.setChecked(bool(self.cfg.get_path("hotkeys.enabled", True)))
            self._hk_open_chat.setText(str(self.cfg.get_path("hotkeys.open_chat", "Alt+M") or ""))
            self._hk_snip_ask.setText(str(self.cfg.get_path("hotkeys.snip_ask", "Alt+Shift+M") or ""))
        finally:
            self._loading = False
        self._refresh_summaries()

    def _sync_profile_combos(
        self,
        *,
        digest_name: str | None = None,
        chat_name: str | None = None,
        edit_name: str | None = None,
    ) -> None:
        names = list(self._draft_profiles.keys())
        fallback = "gemini" if "gemini" in names else (names[0] if names else "")

        d_target = digest_name if digest_name in names else fallback
        c_target = chat_name if chat_name in names else fallback
        e_target = edit_name if edit_name in names else c_target

        prev_loading = self._loading
        self._loading = True
        try:
            for combo in (self._digest_combo, self._chat_combo, self._edit_profile):
                combo.clear()
                combo.addItems(names)
            if d_target:
                self._digest_combo.setCurrentText(d_target)
            if c_target:
                self._chat_combo.setCurrentText(c_target)
            if e_target:
                self._edit_profile.setCurrentText(e_target)
                self._load_profile_fields(e_target)
            self._del_profile_btn.setEnabled(len(names) > 1)
        finally:
            self._loading = prev_loading

    def _stash_current_profile(self) -> None:
        if not self._cur_edit_name or self._cur_edit_name not in self._draft_profiles:
            return
        entry = {
            "provider": self._provider_combo.currentText(),
            "model": self._prof_model.text().strip(),
            "base_url": self._prof_base_url.text().strip(),
            "api_key_env": self._prof_key_env.text().strip(),
            "supports_vision": self._prof_vision.isChecked(),
        }
        direct = self._prof_api_key.text().strip()
        if direct:
            entry["api_key"] = direct
        self._draft_profiles[self._cur_edit_name] = entry

    def _on_edit_profile_changed(self, name: str) -> None:
        if self._loading or not name:
            return
        self._stash_current_profile()
        self._load_profile_fields(name)
        self._refresh_summaries()

    def _on_route_changed(self, _text: str = "") -> None:
        if self._loading:
            return
        self._refresh_route_badges()

    def _on_field_edited(self, *_args) -> None:
        if self._loading:
            return
        self._stash_current_profile()
        self._update_key_badge()
        self._refresh_route_badges()

    def _load_profile_fields(self, name: str) -> None:
        self._cur_edit_name = name
        p = self._draft_profiles.get(name, {})
        self._provider_combo.setCurrentText(str(p.get("provider", "gemini")))
        self._prof_model.setText(str(p.get("model", "")))
        self._prof_base_url.setText(str(p.get("base_url", "")))
        self._prof_api_key.setText(str(p.get("api_key", "")))
        self._prof_key_env.setText(str(p.get_path("api_key_env", "") if hasattr(p, "get_path") else p.get("api_key_env", "")))
        self._prof_vision.setChecked(bool(p.get("supports_vision", False)))
        self._update_key_badge()

    def _profile_has_key(self, pcfg: dict) -> bool:
        if resolve_profile_api_key(self.cfg, pcfg):
            return True
        env = str(pcfg.get("api_key_env") or "").strip()
        if not env:
            return bool(pcfg.get("base_url") or pcfg.get("provider") == "openai_compat")
        return False

    def _update_key_badge(self) -> None:
        direct = self._prof_api_key.text().strip()
        env = self._prof_key_env.text().strip()
        if direct:
            self._prof_key_status.setText("已填写入配置直连密钥")
            _set_widget_prop(self._prof_key_status, "state", "ok")
            return
        if not env:
            self._prof_key_status.setText("无需环境变量密钥（本地接口）")
            _set_widget_prop(self._prof_key_status, "state", "info")
            return
        ok = bool(self.cfg.get_env(env))
        self._prof_key_status.setText(f"已检测到环境变量 {env}" if ok else f"未检测到环境变量 {env}")
        _set_widget_prop(self._prof_key_status, "state", "ok" if ok else "warn")

    def _refresh_route_badges(self) -> None:
        d_name = self._digest_combo.currentText()
        d_cfg = self._draft_profiles.get(d_name, {})
        d_ok = self._profile_has_key(d_cfg)
        d_model = d_cfg.get("model") or "未指定"
        d_prov = d_cfg.get("provider") or "gemini"
        self._digest_info_lbl.setText(
            f"{'已就绪' if d_ok else '缺少密钥'} · 模型 {d_model}（协议: {d_prov}）"
        )
        _set_widget_prop(self._digest_info_lbl, "state", "ok" if d_ok else "warn")

        c_name = self._chat_combo.currentText()
        c_cfg = self._draft_profiles.get(c_name, {})
        c_ok = self._profile_has_key(c_cfg)
        c_model = c_cfg.get("model") or "未指定"
        c_prov = c_cfg.get("provider") or "gemini"
        c_vis = "支持图片" if c_cfg.get("supports_vision") else "纯文本"
        self._chat_info_lbl.setText(
            f"{'已就绪' if c_ok else '缺少密钥'} · 模型 {c_model}（{c_prov} · {c_vis}）"
        )
        _set_widget_prop(self._chat_info_lbl, "state", "ok" if c_ok else "warn")

    def _refresh_hotkey_summary(self) -> None:
        if not self._hk_enabled.isChecked():
            self._hotkeys_section.set_summary("已关闭 · 点击展开")
            return
        o = self._hk_open_chat.text().strip() or "Alt+M"
        s = self._hk_snip_ask.text().strip() or "Alt+Shift+M"
        self._hotkeys_section.set_summary(f"已启用 · 对话 {o} · 截图 {s}")

    def _refresh_summaries(self) -> None:
        cnt = len(self._draft_profiles)
        cur = self._cur_edit_name or "-"
        self._profiles_count_lbl.setText(f"当前已接入 {cnt} 个模型配置")
        self._profiles_section.set_summary(f"已配置 {cnt} 个模型（当前选中: {cur}）· 点击展开编辑")
        self._refresh_route_badges()
        self._refresh_hotkey_summary()

    def add_custom_profile(
        self,
        name: str,
        profile_cfg: dict,
        *,
        set_as_chat: bool = False,
        set_as_digest: bool = False,
    ) -> None:
        clean_name = validate_profile_name(name)
        self._stash_current_profile()
        norm = {
            "provider": str(profile_cfg.get("provider") or "openai_compat").strip(),
            "model": str(profile_cfg.get("model") or "").strip(),
            "base_url": str(profile_cfg.get("base_url") or "").strip(),
            "api_key_env": str(profile_cfg.get("api_key_env") or "").strip(),
            "supports_vision": bool(profile_cfg.get("supports_vision", False)),
        }
        direct = str(profile_cfg.get("api_key") or "").strip()
        if direct:
            norm["api_key"] = direct
        self._draft_profiles[clean_name] = norm

        d_name = clean_name if set_as_digest else self._digest_combo.currentText()
        c_name = clean_name if set_as_chat else self._chat_combo.currentText()
        self._sync_profile_combos(digest_name=d_name, chat_name=c_name, edit_name=clean_name)
        self._profiles_section.set_expanded(True)
        self._refresh_summaries()

    def delete_profile_by_name(self, name: str) -> bool:
        if name not in self._draft_profiles or len(self._draft_profiles) <= 1:
            return False
        del self._draft_profiles[name]
        if self._cur_edit_name == name:
            self._cur_edit_name = ""
        names = list(self._draft_profiles.keys())
        fallback = "gemini" if "gemini" in names else names[0]
        d_name = self._digest_combo.currentText()
        c_name = self._chat_combo.currentText()
        if d_name == name:
            d_name = fallback
        if c_name == name:
            c_name = fallback
        self._sync_profile_combos(digest_name=d_name, chat_name=c_name, edit_name=c_name)
        self._refresh_summaries()
        return True

    def _open_custom_model_dialog(self) -> None:
        dlg = CustomModelDialog(set(self._draft_profiles.keys()), self)
        if dlg.exec() == QDialog.Accepted:
            name, pcfg, set_chat, set_digest = dlg.result_profile()
            self.add_custom_profile(
                name,
                pcfg,
                set_as_chat=set_chat,
                set_as_digest=set_digest,
            )

    def _on_delete_profile_clicked(self) -> None:
        name = self._edit_profile.currentText()
        if not name:
            return
        if len(self._draft_profiles) <= 1:
            QMessageBox.information(self, "无法删除", "至少需要保留一个模型配置。")
            return
        ans = QMessageBox.question(
            self,
            "删除模型配置",
            f"确定删除模型配置「{name}」吗？（保存设置后生效；若正在被路由使用将自动切换至其他可用模型）",
        )
        if ans == QMessageBox.Yes:
            self.delete_profile_by_name(name)

    def set_hotkey_statuses(self, statuses: dict[str, tuple[bool, str]]) -> None:
        if not self.cfg.get_path("hotkeys.enabled", True):
            self._hk_status_lbl.setText("全局快捷键已关闭")
            _set_widget_prop(self._hk_status_lbl, "state", "muted")
            return
        if not statuses:
            return
        parts = []
        all_ok = True
        for key, (ok, msg) in statuses.items():
            label = "对话" if key == "open_chat" else "截图"
            parts.append(f"{label}: {msg}")
            if not ok:
                all_ok = False
        self._hk_status_lbl.setText(" | ".join(parts))
        _set_widget_prop(self._hk_status_lbl, "state", "ok" if all_ok else "warn")

    def _save(self) -> None:
        self._stash_current_profile()
        enabled = self._hk_enabled.isChecked()
        open_spec = self._hk_open_chat.text().strip()
        snip_spec = self._hk_snip_ask.text().strip()
        if enabled:
            for label, spec in (("唤起对话", open_spec), ("截图提问", snip_spec)):
                if spec:
                    try:
                        parse_hotkey(spec)
                    except ValueError as e:
                        QMessageBox.warning(self, "快捷键格式错误", f"「{label}」快捷键无效：{e}")
                        return

        clean_profiles: dict[str, dict] = {}
        for k, v in self._draft_profiles.items():
            item = {
                "provider": str(v.get("provider") or "openai_compat").strip(),
                "model": str(v.get("model") or "").strip(),
                "base_url": str(v.get("base_url") or "").strip(),
                "api_key_env": str(v.get("api_key_env") or "").strip(),
                "supports_vision": bool(v.get("supports_vision", False)),
            }
            if str(v.get("api_key") or "").strip():
                item["api_key"] = str(v["api_key"]).strip()
            clean_profiles[k] = item

        self.cfg.set_path("llm.routing.digest", self._digest_combo.currentText())
        self.cfg.set_path("llm.routing.chat", self._chat_combo.currentText())
        self.cfg.set_path("llm.profiles", clean_profiles)
        gem = clean_profiles.get("gemini")
        if gem and gem.get("model"):
            self.cfg.set_path("llm.model", gem["model"])

        self.cfg.set_path("hotkeys.enabled", enabled)
        self.cfg.set_path("hotkeys.open_chat", open_spec or "Alt+M")
        self.cfg.set_path("hotkeys.snip_ask", snip_spec or "Alt+Shift+M")

        save_config(self.cfg)
        self._refresh_summaries()
        self.saved.emit()


class CompanionWidget(QWidget):
    """Pomodoro focus timer, health reminders, morning/evening greetings, and DND settings."""

    settings_saved = Signal()

    def __init__(self, cfg: Config, companion: CompanionManager, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)
        self.companion = companion

        scroll = QScrollArea(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        content = QWidget()
        _setup_transparent_scroll(scroll, content)
        root = QVBoxLayout(content)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(12)

        # ---- 卡片 1: 番茄专注钟
        pomo_card = QFrame()
        pomo_card.setObjectName("Card")
        pl = QVBoxLayout(pomo_card)
        pl.setContentsMargins(18, 16, 18, 16)
        pl.setSpacing(10)

        p_head = QHBoxLayout()
        p_title = QLabel("番茄专注钟")
        p_title.setObjectName("SectionTitle")
        p_head.addWidget(p_title)
        p_head.addStretch()
        self._pomo_cycles_lbl = QLabel()
        self._pomo_cycles_lbl.setObjectName("AccentLabel")
        p_head.addWidget(self._pomo_cycles_lbl)
        pl.addLayout(p_head)

        self._pomo_time_lbl = QLabel("25:00")
        self._pomo_time_lbl.setObjectName("PomoClock")
        self._pomo_time_lbl.setAlignment(Qt.AlignCenter)
        pl.addWidget(self._pomo_time_lbl)

        user = str(cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        self._pomo_phase_lbl = QLabel(f"待命中 · 准备好开始一段专注了吗，{user}？")
        self._pomo_phase_lbl.setAlignment(Qt.AlignCenter)
        self._pomo_phase_lbl.setObjectName("BodyLabel")
        pl.addWidget(self._pomo_phase_lbl)

        dur_row = QHBoxLayout()
        dur_row.setSpacing(10)
        dur_row.addStretch()
        dur_row.addWidget(QLabel("专注时长："))
        self._work_spin = QSpinBox()
        self._work_spin.setRange(1, 120)
        self._work_spin.setSuffix(" 分钟")
        dur_row.addWidget(self._work_spin)

        dur_row.addWidget(QLabel("休息时长："))
        self._break_spin = QSpinBox()
        self._break_spin.setRange(1, 60)
        self._break_spin.setSuffix(" 分钟")
        dur_row.addWidget(self._break_spin)
        dur_row.addStretch()
        pl.addLayout(dur_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()
        self._btn_pomo_start = QPushButton("开始专注")
        self._btn_pomo_start.setObjectName("PrimaryBtn")
        bind_icon(self._btn_pomo_start, "play", 14, color_role="primary", theme_id=self._theme_id)
        self._btn_pomo_start.clicked.connect(
            lambda: self.companion.start_pomodoro(self._work_spin.value(), self._break_spin.value())
        )
        btn_row.addWidget(self._btn_pomo_start)

        self._btn_pomo_pause = QPushButton("暂停")
        bind_icon(self._btn_pomo_pause, "pause", 14, theme_id=self._theme_id)
        self._btn_pomo_pause.clicked.connect(self.companion.toggle_pomodoro_pause)
        btn_row.addWidget(self._btn_pomo_pause)

        self._btn_pomo_reset = QPushButton("重置")
        bind_icon(self._btn_pomo_reset, "reset", 14, theme_id=self._theme_id)
        self._btn_pomo_reset.clicked.connect(self.companion.stop_pomodoro)
        btn_row.addWidget(self._btn_pomo_reset)
        btn_row.addStretch()
        pl.addLayout(btn_row)
        root.addWidget(pomo_card)

        # ---- 卡片 2: 健康提醒与主动问候
        rem_card = QFrame()
        rem_card.setObjectName("Card")
        rl = QVBoxLayout(rem_card)
        rl.setContentsMargins(18, 14, 18, 14)
        rl.setSpacing(10)

        r_title = QLabel("轻量陪伴与健康提醒")
        r_title.setObjectName("SectionTitle")
        rl.addWidget(r_title)

        self._dnd_chk = QCheckBox("开启勿扰模式（暂停久坐/喝水/护眼及早晚问候弹窗，不影响番茄钟）")
        self._dnd_chk.toggled.connect(lambda checked: self.companion.set_dnd(checked))
        rl.addWidget(self._dnd_chk)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(8)

        def _make_reminder_row(label: str, min_val: int, max_val: int) -> tuple[QCheckBox, QSpinBox]:
            row = QHBoxLayout()
            chk = QCheckBox("启用")
            spin = QSpinBox()
            spin.setRange(min_val, max_val)
            spin.setSuffix(" 分钟/次")
            row.addWidget(chk)
            row.addWidget(spin)
            row.addStretch()
            form.addRow(label, row)
            return chk, spin

        self._sedentary_chk, self._sedentary_spin = _make_reminder_row("久坐活动提醒：", 10, 240)
        self._water_chk, self._water_spin = _make_reminder_row("喝水补充提醒：", 10, 240)
        self._eye_chk, self._eye_spin = _make_reminder_row("护眼远眺提醒：", 10, 240)

        self._greetings_chk = QCheckBox("开启早安 / 午间 / 傍晚 / 深夜及节日气泡问候")
        form.addRow("节日与问候：", self._greetings_chk)
        rl.addLayout(form)

        s_row = QHBoxLayout()
        s_row.addStretch()
        self._save_btn = QPushButton("保存陪伴设置")
        self._save_btn.setObjectName("PrimaryBtn")
        bind_icon(self._save_btn, "save", 14, color_role="primary", theme_id=self._theme_id)
        self._save_btn.clicked.connect(self._save)
        s_row.addWidget(self._save_btn)
        rl.addLayout(s_row)
        root.addWidget(rem_card)
        root.addStretch(1)

        self.companion.pomodoro_tick.connect(self._on_pomo_tick)
        self.companion.pomodoro_phase_changed.connect(self._on_pomo_phase)
        self.companion.dnd_changed.connect(self._on_dnd_changed)
        self.reload()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)

    def reload(self) -> None:
        self._work_spin.setValue(int(self.cfg.get_path("companion.pomodoro_work_min", 25)))
        self._break_spin.setValue(int(self.cfg.get_path("companion.pomodoro_break_min", 5)))
        self._dnd_chk.blockSignals(True)
        self._dnd_chk.setChecked(self.companion.dnd)
        self._dnd_chk.blockSignals(False)

        self._sedentary_chk.setChecked(bool(self.cfg.get_path("companion.sedentary_enabled", True)))
        self._sedentary_spin.setValue(int(self.cfg.get_path("companion.sedentary_interval_min", 50)))
        self._water_chk.setChecked(bool(self.cfg.get_path("companion.water_enabled", True)))
        self._water_spin.setValue(int(self.cfg.get_path("companion.water_interval_min", 60)))
        self._eye_chk.setChecked(bool(self.cfg.get_path("companion.eye_enabled", True)))
        self._eye_spin.setValue(int(self.cfg.get_path("companion.eye_interval_min", 40)))
        self._greetings_chk.setChecked(bool(self.cfg.get_path("companion.greetings_enabled", True)))
        self._on_pomo_tick(self.companion.phase, self.companion.remaining_sec)

    def _on_dnd_changed(self, dnd: bool) -> None:
        self._dnd_chk.blockSignals(True)
        self._dnd_chk.setChecked(dnd)
        self._dnd_chk.blockSignals(False)

    def _on_pomo_tick(self, phase: str, remaining_sec: int) -> None:
        mins, secs = divmod(max(0, int(remaining_sec)), 60)
        self._pomo_time_lbl.setText(f"{mins:02d}:{secs:02d}")
        self._pomo_cycles_lbl.setText(f"今日已完成 {self.companion.completed_cycles} 个番茄")
        if phase == "idle":
            self._pomo_phase_lbl.setText("待命中 · 随时开始专注")
            self._btn_pomo_pause.setText("暂停")
            bind_icon(self._btn_pomo_pause, "pause", 14, theme_id=self._theme_id)
            self._btn_pomo_pause.setEnabled(False)
        elif phase == "work":
            st = "已暂停" if self.companion.paused else "专注进行中…"
            self._pomo_phase_lbl.setText(st)
            self._btn_pomo_pause.setText("继续" if self.companion.paused else "暂停")
            bind_icon(
                self._btn_pomo_pause,
                "play" if self.companion.paused else "pause",
                14,
                theme_id=self._theme_id,
            )
            self._btn_pomo_pause.setEnabled(True)
        else:
            st = "已暂停" if self.companion.paused else "休息放松中…"
            self._pomo_phase_lbl.setText(st)
            self._btn_pomo_pause.setText("继续" if self.companion.paused else "暂停")
            bind_icon(
                self._btn_pomo_pause,
                "play" if self.companion.paused else "pause",
                14,
                theme_id=self._theme_id,
            )
            self._btn_pomo_pause.setEnabled(True)

    def _on_pomo_phase(self, phase: str, msg: str) -> None:
        self._pomo_phase_lbl.setText(msg)
        self._on_pomo_tick(phase, self.companion.remaining_sec)

    def _save(self) -> None:
        self.cfg.set_path("companion.pomodoro_work_min", self._work_spin.value())
        self.cfg.set_path("companion.pomodoro_break_min", self._break_spin.value())
        self.cfg.set_path("companion.dnd", self._dnd_chk.isChecked())
        self.cfg.set_path("companion.sedentary_enabled", self._sedentary_chk.isChecked())
        self.cfg.set_path("companion.sedentary_interval_min", self._sedentary_spin.value())
        self.cfg.set_path("companion.water_enabled", self._water_chk.isChecked())
        self.cfg.set_path("companion.water_interval_min", self._water_spin.value())
        self.cfg.set_path("companion.eye_enabled", self._eye_chk.isChecked())
        self.cfg.set_path("companion.eye_interval_min", self._eye_spin.value())
        self.cfg.set_path("companion.greetings_enabled", self._greetings_chk.isChecked())
        save_config(self.cfg)
        self.settings_saved.emit()


class VoiceSettingsWidget(QWidget):
    """Pluggable TTS settings (Edge-TTS, Local ONNX voices/ import, Custom HTTP TTS)."""

    saved = Signal()
    test_speak_requested = Signal(str)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        scroll = QScrollArea()
        outer.addWidget(scroll, 1)

        content = QWidget()
        _setup_transparent_scroll(scroll, content)
        root = QVBoxLayout(content)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(10)

        # ---- 总开关与引擎选择
        main_card = QFrame()
        main_card.setObjectName("Card")
        ml = QVBoxLayout(main_card)
        ml.setContentsMargins(16, 12, 16, 12)
        ml.setSpacing(8)

        title = QLabel("语音播报 (TTS) — 默认关闭、按需启用")
        title.setObjectName("SectionTitle")
        ml.addWidget(title)

        desc = QLabel("启用后，可在「今日日报」和「和 MOSS 对话」页手动点击播报，不会主动打断。")
        desc.setObjectName("MutedLabel")
        ml.addWidget(desc)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(8)

        self._tts_enabled = QCheckBox("启用 MOSS 语音播报功能")
        form.addRow("", self._tts_enabled)

        self._engine_combo = QComboBox()
        self._engine_combo.addItem("Edge-TTS（内置在线神经网络语音）", "edge")
        self._engine_combo.addItem("本地 ONNX 语音包（voices/ 目录导入）", "local_onnx")
        self._engine_combo.addItem("自定义 HTTP 接口（GPT-SoVITS / CosyVoice 等）", "http")
        self._engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        form.addRow("语音引擎：", self._engine_combo)
        ml.addLayout(form)
        root.addWidget(main_card)

        # ---- Edge-TTS 参数
        self._edge_sec = CollapsibleSection("Edge-TTS 参数配置", expanded=True)
        ef = QFormLayout()
        ef.setLabelAlignment(Qt.AlignRight)
        ef.setSpacing(7)
        self._edge_voice = QComboBox()
        for vid, label in EDGE_VOICES:
            self._edge_voice.addItem(f"{label} [{vid}]", vid)
        self._edge_voice.setEditable(True)
        ef.addRow("音色选择：", self._edge_voice)

        self._edge_rate = QComboBox()
        self._edge_rate.addItems(EDGE_RATES)
        self._edge_rate.setEditable(True)
        ef.addRow("语速调节：", self._edge_rate)
        self._edge_sec.body_layout.addLayout(ef)
        root.addWidget(self._edge_sec)

        # ---- 本地 ONNX 语音包导入
        self._local_sec = CollapsibleSection("本地 ONNX 模型包（voices/ 目录）", expanded=False)
        lf = QFormLayout()
        lf.setLabelAlignment(Qt.AlignRight)
        lf.setSpacing(7)
        self._local_pack = QComboBox()
        lf.addRow("当前语音包：", self._local_pack)

        imp_row = QHBoxLayout()
        imp_row.setSpacing(6)
        b_dir = QPushButton("导入语音包目录")
        bind_icon(b_dir, "folder", 14, theme_id=self._theme_id)
        b_dir.clicked.connect(self._import_pack_dir)
        b_zip = QPushButton("导入 ZIP 语音包")
        bind_icon(b_zip, "upload", 14, theme_id=self._theme_id)
        b_zip.clicked.connect(self._import_pack_zip)
        b_open = QPushButton("打开 voices 目录")
        bind_icon(b_open, "external", 14, theme_id=self._theme_id)
        b_open.clicked.connect(lambda: open_folder(VOICES_DIR))
        imp_row.addWidget(b_dir)
        imp_row.addWidget(b_zip)
        imp_row.addWidget(b_open)
        imp_row.addStretch()
        lf.addRow("导入管理：", imp_row)
        self._local_sec.body_layout.addLayout(lf)
        root.addWidget(self._local_sec)

        # ---- 自定义 HTTP TTS
        self._http_sec = CollapsibleSection("自定义 HTTP TTS 接口配置", expanded=False)
        hf = QFormLayout()
        hf.setLabelAlignment(Qt.AlignRight)
        hf.setSpacing(7)
        self._http_url = QLineEdit()
        self._http_url.setPlaceholderText("例如 http://127.0.0.1:9880/tts")
        hf.addRow("接口地址：", self._http_url)

        hm_row = QHBoxLayout()
        hm_row.setSpacing(8)
        self._http_method = QComboBox()
        self._http_method.addItems(["POST", "GET"])
        self._http_fmt = QComboBox()
        self._http_fmt.addItems(["wav", "mp3", "ogg"])
        hm_row.addWidget(self._http_method)
        hm_row.addWidget(QLabel("返回音频格式："))
        hm_row.addWidget(self._http_fmt)
        hm_row.addStretch()
        hf.addRow("请求方式：", hm_row)

        self._http_body = QPlainTextEdit()
        self._http_body.setMaximumHeight(64)
        self._http_body.setPlaceholderText('{"text": "{text}", "text_lang": "zh"}')
        hf.addRow("POST Body 模板：", self._http_body)

        self._http_headers = QLineEdit()
        self._http_headers.setPlaceholderText('可选 JSON 请求头，如 {"Authorization": "Bearer xxx"}')
        hf.addRow("请求头 (JSON)：", self._http_headers)
        self._http_sec.body_layout.addLayout(hf)
        root.addWidget(self._http_sec)

        root.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(6, 0, 6, 4)
        btn_row.addStretch()
        self._test_btn = QPushButton("试听测试")
        bind_icon(self._test_btn, "volume", 14, theme_id=self._theme_id)
        self._test_btn.clicked.connect(self._on_test)
        btn_row.addWidget(self._test_btn)

        self._save_btn = QPushButton("保存语音设置")
        self._save_btn.setObjectName("PrimaryBtn")
        bind_icon(self._save_btn, "save", 14, color_role="primary", theme_id=self._theme_id)
        self._save_btn.clicked.connect(self._save)
        btn_row.addWidget(self._save_btn)
        outer.addLayout(btn_row)

        self.reload()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)

    def reload(self) -> None:
        self._tts_enabled.setChecked(bool(self.cfg.get_path("tts.enabled", False)))
        eng = str(self.cfg.get_path("tts.engine", "edge") or "edge")
        idx = self._engine_combo.findData(eng)
        self._engine_combo.setCurrentIndex(max(0, idx))

        ev = str(self.cfg.get_path("tts.edge_voice", "zh-CN-XiaoxiaoNeural") or "zh-CN-XiaoxiaoNeural")
        v_idx = self._edge_voice.findData(ev)
        if v_idx >= 0:
            self._edge_voice.setCurrentIndex(v_idx)
        else:
            self._edge_voice.setEditText(ev)
        self._edge_rate.setCurrentText(str(self.cfg.get_path("tts.edge_rate", "+0%") or "+0%"))

        self._refresh_packs(select_id=str(self.cfg.get_path("tts.local_pack", "") or ""))
        self._http_url.setText(str(self.cfg.get_path("tts.http_url", "http://127.0.0.1:9880/tts") or ""))
        self._http_method.setCurrentText(str(self.cfg.get_path("tts.http_method", "POST") or "POST"))
        self._http_fmt.setCurrentText(str(self.cfg.get_path("tts.http_response_format", "wav") or "wav"))
        self._http_body.setPlainText(
            str(self.cfg.get_path("tts.http_body_template", '{"text": "{text}", "text_lang": "zh"}') or "")
        )
        hdrs = self.cfg.get_path("tts.http_headers", {}) or {}
        self._http_headers.setText(json.dumps(hdrs, ensure_ascii=False) if hdrs else "")
        self._on_engine_changed()

    def _refresh_packs(self, *, select_id: str = "") -> None:
        self._local_pack.clear()
        packs = list_voice_packs()
        if not packs:
            self._local_pack.addItem("（尚未导入本地语音包）", "")
            self._local_sec.set_summary("未导入 · 支持本地目录或 ZIP")
            return
        for p in packs:
            self._local_pack.addItem(f"{p.name} ({p.id})", p.id)
        if select_id:
            idx = self._local_pack.findData(select_id)
            if idx >= 0:
                self._local_pack.setCurrentIndex(idx)
        self._local_sec.set_summary(f"已导入 {len(packs)} 个语音包")

    def _on_engine_changed(self) -> None:
        eng = str(self._engine_combo.currentData() or "edge")
        self._edge_sec.set_expanded(eng == "edge")
        self._local_sec.set_expanded(eng == "local_onnx")
        self._http_sec.set_expanded(eng == "http")
        self._edge_sec.set_summary(self._current_edge_voice())
        self._http_sec.set_summary(self._http_url.text().strip() or "未配置地址")

    def _current_edge_voice(self) -> str:
        idx = self._edge_voice.currentIndex()
        if idx >= 0 and self._edge_voice.itemText(idx) == self._edge_voice.currentText():
            data = self._edge_voice.itemData(idx)
            if data:
                return str(data)
        return self._edge_voice.currentText().strip() or "zh-CN-XiaoxiaoNeural"

    def _import_pack_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择包含 .onnx 模型文件的语音包目录")
        if not folder:
            return
        try:
            info = import_voice_pack(folder)
            self._refresh_packs(select_id=info.id)
            QMessageBox.information(self, "导入成功", f"已导入语音包：{info.name} ({info.id})")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "导入失败", str(e))

    def _import_pack_zip(self) -> None:
        zp, _ = QFileDialog.getOpenFileName(self, "选择语音包 ZIP 压缩包", "", "ZIP 压缩包 (*.zip)")
        if not zp:
            return
        try:
            info = import_voice_pack(zp)
            self._refresh_packs(select_id=info.id)
            QMessageBox.information(self, "导入成功", f"已导入语音包：{info.name} ({info.id})")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "导入失败", str(e))

    def collect_tts_config(self) -> dict:
        raw_hdr = self._http_headers.text().strip()
        headers: dict = {}
        if raw_hdr:
            parsed = json.loads(raw_hdr)
            if not isinstance(parsed, dict):
                raise ValueError("HTTP 请求头必须是 JSON 对象")
            headers = parsed
        return {
            "enabled": self._tts_enabled.isChecked(),
            "engine": str(self._engine_combo.currentData() or "edge"),
            "edge_voice": self._current_edge_voice(),
            "edge_rate": self._edge_rate.currentText().strip() or "+0%",
            "local_pack": str(self._local_pack.currentData() or ""),
            "http_url": self._http_url.text().strip(),
            "http_method": self._http_method.currentText(),
            "http_headers": headers,
            "http_body_template": self._http_body.toPlainText().strip() or '{"text": "{text}"}',
            "http_response_format": self._http_fmt.currentText(),
        }

    def _on_test(self) -> None:
        try:
            self.collect_tts_config()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "参数有误", str(e))
            return
        user = self.cfg.get_path("persona.user_title", "B0SS")
        self.test_speak_requested.emit(f"你好 {user}，我是 MOSS，当前语音播报测试正常。")

    def _save(self) -> None:
        try:
            tts_cfg = self.collect_tts_config()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "参数有误", f"HTTP 请求头 JSON 解析失败：{e}")
            return
        self.cfg.set_path("tts", tts_cfg)
        save_config(self.cfg)
        self.saved.emit()


class SettingsPageWidget(QWidget):
    settings_saved = Signal()
    test_speak_requested = Signal(str)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        tabs = QTabWidget()
        self._tabs = tabs
        root.addWidget(tabs, 1)

        # ---- Tab 1: 基础与兴趣偏好
        base_tab = QWidget()
        base_tab.setObjectName("TransparentHost")
        bl = QVBoxLayout(base_tab)
        bl.setContentsMargins(6, 6, 6, 6)
        bl.setSpacing(12)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 14, 18, 14)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(9)

        self._key_lbl = QLabel()
        form.addRow("API Key 状态：", self._key_lbl)

        self._theme_combo = QComboBox()
        for tid in VALID_THEMES:
            meta = THEME_META[tid]
            self._theme_combo.addItem(f"{meta['name']}（{meta['subtitle']}）", tid)
        form.addRow("界面视觉主题：", self._theme_combo)

        self._proxy = QLineEdit()
        self._proxy.setPlaceholderText("例如 http://127.0.0.1:7897，留空直连")
        form.addRow("HTTP 代理：", self._proxy)

        self._model = QLineEdit()
        form.addRow("Gemini 模型：", self._model)

        self._interests = QLineEdit()
        self._interests.setPlaceholderText("逗号分隔，命中加权并标注关注，如：Agent, 多模态, 具身智能")
        form.addRow("兴趣关注词：", self._interests)

        self._mutes = QLineEdit()
        self._mutes.setPlaceholderText("逗号分隔，命中则自动过滤，如：加密货币, 广告")
        form.addRow("内容屏蔽词：", self._mutes)

        self._reader_mode = QComboBox()
        self._reader_mode.addItem("应用内完整网页（直接在 MOSS 窗口内浏览原文）", "webview")
        self._reader_mode.addItem("外部浏览器（使用系统默认浏览器打开）", "external")
        form.addRow("原文阅读模式：", self._reader_mode)

        self._lookback = QSpinBox()
        self._lookback.setRange(6, 168)
        self._lookback.setSuffix(" 小时")
        form.addRow("资讯回溯：", self._lookback)

        self._sleep_sec = QSpinBox()
        self._sleep_sec.setRange(20, 3600)
        self._sleep_sec.setSuffix(" 秒")
        form.addRow("空闲打盹：", self._sleep_sec)

        self._startup_check = QCheckBox("启动时若今日未生成则自动搜集日报")
        form.addRow("", self._startup_check)

        self._web_search = QCheckBox("允许 MOSS 在对话中使用 Google 联网搜索")
        form.addRow("", self._web_search)

        self._autostart = QCheckBox("随 Windows 开机自动启动（静默驻留桌面）")
        form.addRow("", self._autostart)

        cl.addLayout(form)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_save = QPushButton("保存设置")
        btn_save.setObjectName("PrimaryBtn")
        bind_icon(btn_save, "save", 14, color_role="primary", theme_id=self._theme_id)
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_save)
        cl.addLayout(btn_row)
        bl.addWidget(card)

        sc_card = QFrame()
        sc_card.setObjectName("Card")
        sl = QHBoxLayout(sc_card)
        sl.setContentsMargins(18, 12, 18, 12)
        sl.addWidget(QLabel("桌面与开始菜单入口："))
        b_desk = QPushButton("创建桌面快捷方式")
        bind_icon(b_desk, "external", 14, theme_id=self._theme_id)
        b_desk.clicked.connect(self._make_desktop_sc)
        b_menu = QPushButton("添加到开始菜单")
        bind_icon(b_menu, "pin", 14, theme_id=self._theme_id)
        b_menu.clicked.connect(self._make_menu_sc)
        sl.addWidget(b_desk)
        sl.addWidget(b_menu)
        sl.addStretch()
        bl.addWidget(sc_card)
        bl.addStretch(1)
        idx_base = tabs.addTab(base_tab, "基础与兴趣偏好")
        bind_tab_icon(tabs, idx_base, "sliders", 15, theme_id=self._theme_id)

        # ---- Tab 2: 信息源管理
        self.sources_page = SourcesManagerWidget(cfg, self)
        self.sources_page.sources_saved.connect(self.settings_saved)
        idx_src = tabs.addTab(self.sources_page, "信息源管理")
        bind_tab_icon(tabs, idx_src, "rss", 15, theme_id=self._theme_id)

        # ---- Tab 3: 多模型与全局快捷键
        self.models_page = ModelsHotkeysWidget(cfg, self)
        self.models_page.saved.connect(self.settings_saved)
        idx_mod = tabs.addTab(self.models_page, "模型与快捷键")
        bind_tab_icon(tabs, idx_mod, "cpu", 15, theme_id=self._theme_id)

        # ---- Tab 4: 语音播报 (TTS)
        self.voice_page = VoiceSettingsWidget(cfg, self)
        self.voice_page.saved.connect(self.settings_saved)
        self.voice_page.test_speak_requested.connect(self.test_speak_requested)
        idx_tts = tabs.addTab(self.voice_page, "语音播报")
        bind_tab_icon(tabs, idx_tts, "volume", 15, theme_id=self._theme_id)

        self.reload()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        self.sources_page.apply_theme(self._theme_id)
        self.models_page.apply_theme(self._theme_id)
        self.voice_page.apply_theme(self._theme_id)
        refresh_icons(self, self._theme_id)

    def reload(self) -> None:
        env_name = self.cfg.get_path("llm.api_key_env", "GEMINI_API_KEY")
        has_key = has_profile_key(self.cfg, "digest")
        cur_digest = get_task_profile_name(self.cfg, "digest")
        cur_chat = get_task_profile_name(self.cfg, "chat")
        self._key_lbl.setText(
            f"路由就绪 (日报: {cur_digest} / 对话: {cur_chat})"
            if has_key
            else f"日报模型({cur_digest}) 缺少环境变量密钥（或检查 {env_name}）"
        )
        _set_widget_prop(self._key_lbl, "state", "ok" if has_key else "warn")

        tid = get_theme_id(self.cfg)
        self._theme_combo.clear()
        for spec in list_themes():
            self._theme_combo.addItem(f"{spec['name']}（{spec['subtitle']}）", spec["id"])
        t_idx = self._theme_combo.findData(tid)
        self._theme_combo.setCurrentIndex(max(0, t_idx))

        self._proxy.setText(self.cfg.get_path("network.proxy", "") or "")
        self._model.setText(self.cfg.get_path("llm.model", "gemini-3.8-flash"))
        self._interests.setText(", ".join(self.cfg.get_path("digest.interest_keywords", []) or []))
        self._mutes.setText(", ".join(self.cfg.get_path("digest.mute_keywords", []) or []))
        rm = str(self.cfg.get_path("reader.open_mode", "webview") or "webview").strip().lower()
        if rm not in ("webview", "external"):
            rm = "webview"
        r_idx = self._reader_mode.findData(rm)
        self._reader_mode.setCurrentIndex(max(0, r_idx))
        self._lookback.setValue(int(self.cfg.get_path("digest.lookback_hours", 30)))
        self._sleep_sec.setValue(int(self.cfg.get_path("pet.sleep_after_sec", 180)))
        self._startup_check.setChecked(bool(self.cfg.get_path("schedule.auto_check_on_startup", True)))
        self._web_search.setChecked(bool(self.cfg.get_path("agent.web_search_enabled", True)))
        self._autostart.setChecked(is_autostart_enabled())
        self.sources_page.reload()
        self.models_page.reload()
        self.voice_page.reload()

    def _save(self) -> None:
        self.cfg.set_path("ui.theme", normalize_theme(self._theme_combo.currentData()))
        self.cfg.set_path("network.proxy", self._proxy.text().strip())
        if self._model.text().strip():
            m = self._model.text().strip()
            self.cfg.set_path("llm.model", m)
            profiles = self.cfg.get_path("llm.profiles", {})
            if isinstance(profiles, dict) and isinstance(profiles.get("gemini"), dict):
                self.cfg.set_path("llm.profiles.gemini.model", m)
        self.cfg.set_path("digest.interest_keywords", _split_keywords(self._interests.text()))
        self.cfg.set_path("digest.mute_keywords", _split_keywords(self._mutes.text()))
        self.cfg.set_path("reader.open_mode", str(self._reader_mode.currentData() or "webview"))
        self.cfg.set_path("digest.lookback_hours", self._lookback.value())
        self.cfg.set_path("pet.sleep_after_sec", self._sleep_sec.value())
        self.cfg.set_path("schedule.auto_check_on_startup", self._startup_check.isChecked())
        self.cfg.set_path("agent.web_search_enabled", self._web_search.isChecked())
        save_config(self.cfg)
        try:
            set_autostart(self._autostart.isChecked())
        except OSError as e:
            QMessageBox.warning(self, "警告", f"设置开机自启失败：{e}")
        self.settings_saved.emit()

    def _make_desktop_sc(self) -> None:
        try:
            p = create_desktop_shortcut()
            QMessageBox.information(self, "成功", f"已在桌面创建快捷方式：\n{p}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "失败", f"创建桌面快捷方式失败：{e}")

    def _make_menu_sc(self) -> None:
        try:
            p = create_start_menu_shortcut()
            QMessageBox.information(self, "成功", f"已添加到开始菜单：\n{p}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "失败", f"添加到开始菜单失败：{e}")


class MainWindow(QMainWindow):
    refresh_requested = Signal()
    theme_selected = Signal(str)
    skin_selected = Signal(str)
    scale_changed = Signal(float)
    settings_saved = Signal()
    persona_updated = Signal()
    toggle_pet_requested = Signal()
    walk_toggled = Signal(bool)
    top_toggled = Signal(bool)
    hidden_to_tray = Signal()
    speak_requested = Signal(str)
    stop_speak_requested = Signal()
    test_speak_requested = Signal(str)

    def __init__(
        self,
        cfg: Config,
        agent: MossAgent,
        skin: Skin,
        *,
        companion: CompanionManager | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)
        self.agent = agent
        self.companion = companion or CompanionManager(cfg, parent=self)
        self._force_close = False

        self.setWindowTitle("MOSS · AI 科技情报员")
        self.setWindowIcon(QIcon(skin.icon))
        self.setMinimumSize(940, 620)
        self.resize(1100, 720)

        self._backdrop = CosmosBackdrop(self._theme_id, self)
        self.setCentralWidget(self._backdrop)
        shell = QHBoxLayout(self._backdrop)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # ---- 左侧导航栏
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(222)
        s_lay = QVBoxLayout(sidebar)
        s_lay.setContentsMargins(14, 20, 14, 16)
        s_lay.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self._avatar = QLabel()
        self._avatar.setObjectName("AvatarFrame")
        self._avatar.setFixedSize(52, 52)
        self._avatar.setAlignment(Qt.AlignCenter)
        brand_row.addWidget(self._avatar)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        b_title = QLabel(cfg.get_path("persona.name", "MOSS"))
        b_title.setObjectName("BrandTitle")
        self._brand_sub = QLabel(f"{cfg.get_path('persona.user_title', 'B0SS')} 的情报桌面")
        self._brand_sub.setObjectName("BrandSub")
        title_col.addWidget(b_title)
        title_col.addWidget(self._brand_sub)
        brand_row.addLayout(title_col, 1)
        s_lay.addLayout(brand_row)

        self._status_badge = QLabel("● 待命中")
        self._status_badge.setObjectName("StatusBadge")
        self._status_badge.setAlignment(Qt.AlignCenter)
        s_lay.addWidget(self._status_badge)
        s_lay.addSpacing(10)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: list[QPushButton] = []
        nav_items = (
            ("digest", "今日与历史日报"),
            ("chat", "和 MOSS 对话"),
            ("knowledge", "知识库检索"),
            ("memory", "记忆与人设"),
            ("timer", "陪伴与提醒"),
            ("palette", "皮肤与主题"),
            ("settings", "应用设置"),
        )
        for idx, (icon_name, text) in enumerate(nav_items):
            btn = QPushButton(text)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            bind_icon(btn, icon_name, 16, theme_id=self._theme_id)
            btn.clicked.connect(lambda _=False, i=idx: self.open_page(i))
            self._nav_group.addButton(btn, idx)
            self._nav_buttons.append(btn)
            s_lay.addWidget(btn)

        s_lay.addStretch(1)

        self._btn_pet_toggle = QPushButton("隐藏桌面小宠物")
        bind_icon(self._btn_pet_toggle, "eye_off", 15, theme_id=self._theme_id)
        self._btn_pet_toggle.clicked.connect(self.toggle_pet_requested.emit)
        s_lay.addWidget(self._btn_pet_toggle)

        btn_quick_ref = QPushButton("立即抓今日情报")
        btn_quick_ref.setObjectName("PrimaryBtn")
        bind_icon(btn_quick_ref, "refresh", 15, color_role="primary", theme_id=self._theme_id)
        btn_quick_ref.clicked.connect(self.refresh_requested.emit)
        s_lay.addWidget(btn_quick_ref)

        shell.addWidget(sidebar)

        # ---- 右侧页面栈（外层栈：0 = 导航功能页栈, 1 = 原地原文阅读器）
        content_wrap = QWidget()
        content_wrap.setObjectName("TransparentHost")
        c_lay = QVBoxLayout(content_wrap)
        c_lay.setContentsMargins(20, 18, 20, 18)
        self._outer_stack = QStackedWidget()
        self._stack = QStackedWidget()
        self.article_viewer = ArticleViewerWidget(cfg, self)
        self._outer_stack.addWidget(self._stack)
        self._outer_stack.addWidget(self.article_viewer)
        c_lay.addWidget(self._outer_stack)
        shell.addWidget(content_wrap, 1)

        self.report_page = ReportReaderWidget(cfg, self)
        self.report_page.refresh_requested.connect(self.refresh_requested)
        self.report_page.speak_requested.connect(self.speak_requested)
        self.report_page.stop_speak_requested.connect(self.stop_speak_requested)
        self.report_page.link_clicked.connect(self.open_link)

        self.chat_widget = ChatWidget(agent, self)
        self.chat_widget.speak_requested.connect(self.speak_requested)
        self.chat_widget.stop_speak_requested.connect(self.stop_speak_requested)
        self.chat_widget.link_clicked.connect(self.open_link)

        self.knowledge_widget = KnowledgeWidget(cfg, self)
        self.knowledge_widget.link_clicked.connect(self.open_link)
        self.memory_widget = MemoryWidget(agent.memory, agent.persona, self, theme_id=self._theme_id)
        self.memory_widget.persona_updated.connect(self._on_persona_updated)

        self.article_viewer.back_requested.connect(lambda: self._outer_stack.setCurrentIndex(0))
        self.article_viewer.ask_moss_requested.connect(self._on_ask_moss_article)
        self.article_viewer.bookmark_changed.connect(self._on_viewer_bookmark_changed)

        self.companion_page = CompanionWidget(cfg, self.companion, self)
        self.companion_page.settings_saved.connect(self.settings_saved)

        self.skins_page = SkinsWidget(cfg, self)
        self.skins_page.theme_selected.connect(self.theme_selected)
        self.skins_page.skin_selected.connect(self.skin_selected)
        self.skins_page.scale_changed.connect(self.scale_changed)
        self.skins_page.toggle_pet_requested.connect(self.toggle_pet_requested)
        self.skins_page.walk_toggled.connect(self.walk_toggled)
        self.skins_page.top_toggled.connect(self.top_toggled)

        self.settings_page = SettingsPageWidget(cfg, self)
        self.settings_page.settings_saved.connect(self.settings_saved)
        self.settings_page.test_speak_requested.connect(self.test_speak_requested)
        self.skins_page.themes_changed.connect(self.settings_page.reload)

        for page in (
            self.report_page,
            self.chat_widget,
            self.knowledge_widget,
            self.memory_widget,
            self.companion_page,
            self.skins_page,
            self.settings_page,
        ):
            self._stack.addWidget(page)

        self.update_skin_preview(skin)
        self.apply_theme(self._theme_id)
        self.open_page(0)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        apply_window_titlebar_theme(self, self._theme_id)

    def apply_theme(self, theme_id: str) -> None:
        tid = normalize_theme(theme_id)
        self._theme_id = tid
        self._backdrop.set_theme(tid)
        apply_window_titlebar_theme(self, tid)
        self.report_page.apply_theme(tid)
        self.chat_widget.apply_theme(tid)
        self.knowledge_widget.apply_theme(tid)
        self.memory_widget.apply_theme(tid)
        self.companion_page.apply_theme(tid)
        self.skins_page.apply_theme(tid)
        self.settings_page.apply_theme(tid)
        self.article_viewer.apply_theme(tid)
        refresh_icons(self, tid)

    def open_page(self, index: int) -> None:
        self._outer_stack.setCurrentIndex(0)
        index = max(0, min(self._stack.count() - 1, index))
        self._stack.setCurrentIndex(index)
        self._nav_buttons[index].setChecked(True)
        if index == 0:
            self.report_page.reload()
        elif index == 2:
            self.knowledge_widget.refresh_stats()
        elif index == 3:
            self.memory_widget.reload()
        elif index == 4:
            self.companion_page.reload()
        elif index == 5:
            self.skins_page.reload()
        elif index == 6:
            self.settings_page.reload()

    def open_link(self, url: str, *, title: str = "", source: str = "") -> None:
        u = (url or "").strip()
        if not u:
            return
        mode = str(self.cfg.get_path("reader.open_mode", "webview") or "webview").strip().lower()
        if not u.startswith(("http://", "https://")) or mode == "external":
            open_in_browser(u)
            return
        self._outer_stack.setCurrentIndex(1)
        self.article_viewer.open_url(u, title=title, source=source)

    def _on_ask_moss_article(self, title: str, url: str, snippet: str) -> None:
        self.open_page(1)
        self.chat_widget.ask_about_article(title, url, snippet)

    def _on_viewer_bookmark_changed(self) -> None:
        self.report_page.reload_bookmarks()
        self.report_page._render_current_digest(preserve_scroll=True)

    def set_speaking(self, speaking: bool) -> None:
        self.report_page.set_speaking(speaking)
        self.chat_widget.set_speaking(speaking)

    def set_status(self, text: str, *, busy: bool = False) -> None:
        short = text if len(text) <= 18 else text[:17] + "…"
        self._status_badge.setText(f"● {short}")
        self._status_badge.setProperty("busy", busy)
        self._status_badge.style().unpolish(self._status_badge)
        self._status_badge.style().polish(self._status_badge)
        self.report_page.set_busy(busy, text if busy else "")

    def refresh_reports(self) -> None:
        self.report_page.reload()

    def refresh_user_title(self) -> None:
        user = str(self.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"
        self._brand_sub.setText(f"{user} 的情报桌面")
        self.report_page._render_current_digest(preserve_scroll=True)
        self.companion_page.reload()

    def _on_persona_updated(self) -> None:
        self.refresh_user_title()
        self.persona_updated.emit()

    def update_skin_preview(self, skin: Skin) -> None:
        self.setWindowIcon(QIcon(skin.icon))
        pm: QPixmap = skin.icon.scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._avatar.setPixmap(pm)
        self.skins_page.reload()

    def sync_config(self, cfg: Config) -> None:
        """Keep MainWindow and every child widget bound to the active Config instance."""
        self.cfg = cfg
        self.article_viewer.cfg = cfg
        self.report_page.cfg = cfg
        self.knowledge_widget.cfg = cfg
        self.companion_page.cfg = cfg
        self.skins_page.cfg = cfg
        self.settings_page.cfg = cfg
        self.settings_page.sources_page.cfg = cfg
        self.settings_page.models_page.cfg = cfg
        self.settings_page.voice_page.cfg = cfg

    def sync_pet_toggles(self, visible: bool, walk: bool, top: bool, scale: float) -> None:
        self._btn_pet_toggle.setText("隐藏桌面小宠物" if visible else "显示桌面小宠物")
        bind_icon(
            self._btn_pet_toggle,
            "eye_off" if visible else "eye",
            15,
            theme_id=self._theme_id,
        )
        self.skins_page.sync_toggles(visible, walk, top, scale)

    def force_close(self) -> None:
        self._force_close = True
        self.article_viewer.dispose()
        self.chat_widget.stop_and_consolidate()
        self.close()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._force_close:
            super().closeEvent(event)
            return
        event.ignore()
        self.hide()
        self.hidden_to_tray.emit()
