"""In-app article viewer backed by persistent QWebEngineView and AI companion bar."""
from __future__ import annotations

import logging
from urllib.parse import urlparse

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtNetwork import QNetworkProxy
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import Config, save_config
from ..digest.bookmarks import BookmarkStore, bookmark_id_for
from ..utils import open_in_browser
from .icons import bind_icon, refresh_icons
from .theme import get_theme_id, normalize_theme

log = logging.getLogger(__name__)


def has_webengine() -> bool:
    """Return True if PySide6.QtWebEngineWidgets is importable."""
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def apply_qt_proxy_from_config(cfg: Config) -> None:
    """Configure Qt application-wide proxy (shared by QWebEngineView) from config.yaml."""
    raw = str(cfg.proxy or "").strip()
    if not raw:
        QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        return
    parsed = urlparse(raw if "://" in raw else f"http://{raw}")
    host = parsed.hostname or ""
    port = parsed.port or 0
    if not host or not port:
        return
    ptype = QNetworkProxy.Socks5Proxy if parsed.scheme.lower().startswith("socks") else QNetworkProxy.HttpProxy
    QNetworkProxy.setApplicationProxy(QNetworkProxy(ptype, host, port))


class ArticleViewerWidget(QWidget):
    """In-place WebView article viewer with AI Companion toolbar."""

    back_requested = Signal()
    ask_moss_requested = Signal(str, str, str)  # (title, url, snippet)
    bookmark_changed = Signal()

    def __init__(self, cfg: Config, parent: QWidget | None = None):
        super().__init__(parent)
        self.cfg = cfg
        self._theme_id = get_theme_id(cfg)
        self._bookmarks = BookmarkStore(cfg)

        self._current_url: str = ""
        self._current_title: str = ""
        self._current_source: str = ""
        self._current_domain: str = ""
        self._current_text: str = ""
        self._font_scale: float = max(0.75, min(1.8, float(cfg.get_path("reader.font_scale", 1.0) or 1.0)))

        self._web_profile = None
        self._web_view = None
        self._child_pages: list = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---- 顶部导航 & 伴读工具栏
        nav_card = QFrame()
        nav_card.setObjectName("Card")
        nl = QVBoxLayout(nav_card)
        nl.setContentsMargins(12, 8, 12, 8)
        nl.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(6)

        self._btn_back = QPushButton("返回")
        self._btn_back.setObjectName("PrimaryBtn")
        bind_icon(self._btn_back, "back", 14, color_role="primary", theme_id=self._theme_id)
        self._btn_back.clicked.connect(self.back_requested.emit)
        bar.addWidget(self._btn_back)

        self._btn_web_back = QPushButton("后退")
        self._btn_web_back.setObjectName("CompactBtn")
        bind_icon(self._btn_web_back, "chevron_left", 14, theme_id=self._theme_id)
        self._btn_web_back.setToolTip("网页后退")
        self._btn_web_back.clicked.connect(self._web_back)
        bar.addWidget(self._btn_web_back)

        self._btn_web_fwd = QPushButton("前进")
        self._btn_web_fwd.setObjectName("CompactBtn")
        bind_icon(self._btn_web_fwd, "chevron_right", 14, theme_id=self._theme_id)
        self._btn_web_fwd.setToolTip("网页前进")
        self._btn_web_fwd.clicked.connect(self._web_forward)
        bar.addWidget(self._btn_web_fwd)

        self._btn_reload = QPushButton("刷新")
        self._btn_reload.setObjectName("CompactBtn")
        bind_icon(self._btn_reload, "refresh", 14, theme_id=self._theme_id)
        self._btn_reload.setToolTip("重新加载当前网页")
        self._btn_reload.clicked.connect(self.reload_current)
        bar.addWidget(self._btn_reload)

        bar.addStretch(1)

        self._btn_ask = QPushButton("问 MOSS 这篇")
        self._btn_ask.setObjectName("CompactBtn")
        bind_icon(self._btn_ask, "sparkle", 14, color_role="accent", theme_id=self._theme_id)
        self._btn_ask.setToolTip("把这篇文章发给 MOSS 总结或翻译")
        self._btn_ask.clicked.connect(self._on_ask_moss)
        bar.addWidget(self._btn_ask)

        self._btn_fav = QPushButton("收藏")
        self._btn_fav.setObjectName("CompactBtn")
        bind_icon(self._btn_fav, "star", 14, theme_id=self._theme_id)
        self._btn_fav.setToolTip("加入或移出 MOSS 收藏夹")
        self._btn_fav.clicked.connect(self._on_toggle_bookmark)
        bar.addWidget(self._btn_fav)

        self._btn_zoom_out = QPushButton("－ 缩小")
        self._btn_zoom_out.setObjectName("CompactBtn")
        self._btn_zoom_out.setToolTip("缩小页面显示比例")
        self._btn_zoom_out.clicked.connect(lambda: self.adjust_zoom(-0.1))
        bar.addWidget(self._btn_zoom_out)

        self._btn_zoom_reset = QPushButton("100%")
        self._btn_zoom_reset.setObjectName("ZoomResetBtn")
        self._btn_zoom_reset.setToolTip("点击重置为 100% 默认比例")
        self._btn_zoom_reset.clicked.connect(self.reset_zoom)
        bar.addWidget(self._btn_zoom_reset)

        self._btn_zoom_in = QPushButton("＋ 放大")
        self._btn_zoom_in.setObjectName("CompactBtn")
        self._btn_zoom_in.setToolTip("放大页面显示比例")
        self._btn_zoom_in.clicked.connect(lambda: self.adjust_zoom(0.1))
        bar.addWidget(self._btn_zoom_in)

        self._btn_external = QPushButton("外部浏览器")
        self._btn_external.setObjectName("CompactBtn")
        bind_icon(self._btn_external, "external", 14, theme_id=self._theme_id)
        self._btn_external.setToolTip("使用系统默认浏览器打开原文")
        self._btn_external.clicked.connect(lambda: open_in_browser(self._current_url) if self._current_url else None)
        bar.addWidget(self._btn_external)
        nl.addLayout(bar)

        # 标题与来源栏
        info_row = QHBoxLayout()
        info_row.setSpacing(8)
        self._title_lbl = QLabel("原文阅读")
        self._title_lbl.setObjectName("SectionTitle")
        self._title_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info_row.addWidget(self._title_lbl, 1)

        self._meta_lbl = QLabel("")
        self._meta_lbl.setObjectName("MutedLabel")
        info_row.addWidget(self._meta_lbl)
        nl.addLayout(info_row)

        root.addWidget(nav_card)

        # ---- 完整网页容器
        self._web_container = QWidget()
        self._web_container.setObjectName("TransparentHost")
        self._web_layout = QVBoxLayout(self._web_container)
        self._web_layout.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._web_container, 1)

        self._sync_zoom_label()
        self._sync_nav_buttons()

    def apply_theme(self, theme_id: str) -> None:
        self._theme_id = normalize_theme(theme_id)
        refresh_icons(self, self._theme_id)

    # ---------------------------------------------------------------- 公共接口
    def open_url(
        self,
        url: str,
        *,
        title: str = "",
        source: str = "",
    ) -> None:
        clean_url = (url or "").strip()
        if not clean_url:
            return
        self._bookmarks = BookmarkStore(self.cfg)
        self._current_url = clean_url
        self._current_title = title.strip() or clean_url
        self._current_source = source.strip()
        self._current_domain = urlparse(clean_url).netloc
        self._current_text = ""

        self._title_lbl.setText(self._current_title)
        self._meta_lbl.setText(self._current_domain)
        self._sync_bookmark_btn()
        self._show_webview(clean_url)

    def reload_current(self) -> None:
        if not self._current_url:
            return
        if self._web_view is not None:
            self._web_view.reload()
        else:
            self._show_webview(self._current_url)

    def adjust_zoom(self, delta: float) -> None:
        self._set_zoom(self._font_scale + delta)

    def reset_zoom(self) -> None:
        self._set_zoom(1.0)

    def _set_zoom(self, value: float) -> None:
        self._font_scale = round(max(0.75, min(1.8, float(value))), 2)
        self.cfg.set_path("reader.font_scale", self._font_scale)
        if self.cfg.get_path("paths.data_dir", "data") == "data":
            save_config(self.cfg)
        self._sync_zoom_label()
        if self._web_view is not None:
            self._web_view.setZoomFactor(self._font_scale)

    def _sync_zoom_label(self) -> None:
        self._btn_zoom_reset.setText(f"{int(round(self._font_scale * 100))}%")

    def dispose(self) -> None:
        if self._web_view is not None:
            try:
                self._web_view.stop()
                self._web_view.setPage(None)
                self._web_view.deleteLater()
            except Exception:  # noqa: BLE001
                pass
            self._web_view = None
        self._child_pages.clear()

    # ---------------------------------------------------------------- 内部实现
    def _sync_nav_buttons(self) -> None:
        can_back = bool(self._web_view is not None and self._web_view.history().canGoBack())
        can_fwd = bool(self._web_view is not None and self._web_view.history().canGoForward())
        self._btn_web_back.setEnabled(can_back)
        self._btn_web_fwd.setEnabled(can_fwd)

    def _ensure_webview(self) -> bool:
        if self._web_view is not None:
            return True
        if not has_webengine():
            return False

        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from PySide6.QtWebEngineWidgets import QWebEngineView

        profile_dir = self.cfg.data_dir / "web_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        self._web_profile = QWebEngineProfile("moss_reader", self)
        self._web_profile.setPersistentStoragePath(str(profile_dir))
        self._web_profile.setCachePath(str(profile_dir / "cache"))

        viewer = self

        class _InPlacePage(QWebEnginePage):
            def createWindow(self, _wtype):  # type: ignore[override]
                tmp = QWebEnginePage(viewer._web_profile, viewer)
                viewer._child_pages.append(tmp)

                def _redirect(new_url: QUrl) -> None:
                    if new_url.isValid() and new_url.toString().startswith(("http://", "https://")):
                        if viewer._web_view is not None:
                            viewer._web_view.setUrl(new_url)
                    if tmp in viewer._child_pages:
                        viewer._child_pages.remove(tmp)
                    tmp.deleteLater()

                tmp.urlChanged.connect(_redirect)
                return tmp

        view = QWebEngineView(self._web_container)
        view.setPage(_InPlacePage(self._web_profile, view))
        view.setZoomFactor(self._font_scale)
        view.titleChanged.connect(self._on_web_title_changed)
        view.urlChanged.connect(self._on_web_url_changed)
        view.loadFinished.connect(self._on_web_load_finished)

        while self._web_layout.count():
            item = self._web_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._web_layout.addWidget(view)
        self._web_view = view
        return True

    def _show_webview(self, url: str) -> None:
        if not self._ensure_webview():
            while self._web_layout.count():
                item = self._web_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            fallback = QLabel(
                "当前环境未安装 QtWebEngine 组件，无法在应用内显示完整网页。\n"
                "请点击右上角「外部浏览器」在系统默认浏览器打开。"
            )
            fallback.setAlignment(Qt.AlignCenter)
            fallback.setObjectName("PreviewBox")
            self._web_layout.addWidget(fallback)
            self._sync_nav_buttons()
            return

        apply_qt_proxy_from_config(self.cfg)
        self._web_view.setZoomFactor(self._font_scale)
        self._web_view.setUrl(QUrl(url))
        self._sync_nav_buttons()

    def _on_web_title_changed(self, title: str) -> None:
        if title.strip():
            self._current_title = title.strip()
            self._title_lbl.setText(self._current_title)
            self._sync_bookmark_btn()

    def _on_web_url_changed(self, qurl: QUrl) -> None:
        if qurl.isValid():
            u = qurl.toString()
            if u.startswith(("http://", "https://")):
                self._current_url = u
                self._current_domain = urlparse(u).netloc
                self._meta_lbl.setText(self._current_domain)
                self._sync_bookmark_btn()
                self._sync_nav_buttons()

    def _on_web_load_finished(self, ok: bool) -> None:
        self._sync_nav_buttons()
        if ok and self._web_view is not None:
            self._web_view.page().toPlainText(self._cache_web_plain_text)

    def _cache_web_plain_text(self, text: str) -> None:
        if text and text.strip():
            self._current_text = text.strip()[:30000]

    def _web_back(self) -> None:
        if self._web_view is not None:
            self._web_view.back()

    def _web_forward(self) -> None:
        if self._web_view is not None:
            self._web_view.forward()

    # ---------------------------------------------------------------- 伴读工具动作
    def _bookmark_entry(self) -> dict:
        return {
            "title": self._current_title or self._current_url,
            "url": self._current_url,
            "source": self._current_source or self._current_domain,
            "summary_zh": self._current_text[:220],
        }

    def _sync_bookmark_btn(self) -> None:
        if not self._current_url:
            self._btn_fav.setText("收藏")
            bind_icon(self._btn_fav, "star", 14, theme_id=self._theme_id)
            return
        bid = bookmark_id_for(self._bookmark_entry())
        saved = self._bookmarks.is_saved(bid)
        self._btn_fav.setText("已收藏" if saved else "收藏")
        bind_icon(
            self._btn_fav,
            "star_filled" if saved else "star",
            14,
            color_role="gold" if saved else "default",
            theme_id=self._theme_id,
        )

    def _on_toggle_bookmark(self) -> None:
        if not self._current_url:
            return
        entry = self._bookmark_entry()
        self._bookmarks.toggle(entry)
        self._sync_bookmark_btn()
        self.bookmark_changed.emit()

    def _on_ask_moss(self) -> None:
        if not self._current_url:
            return
        title = self._current_title or self._current_url
        if not self._current_text and self._web_view is not None:
            def _after(txt: str) -> None:
                self._cache_web_plain_text(txt)
                self.ask_moss_requested.emit(title, self._current_url, (txt or "")[:4000])

            self._web_view.page().toPlainText(_after)
            return
        self.ask_moss_requested.emit(title, self._current_url, self._current_text[:4000])
