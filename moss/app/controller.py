"""MOSS 主控制器：双形态联动（现代桌面应用主窗口 + 桌面小宠物 + 托盘）。"""
from __future__ import annotations

import copy
import json
import logging
from datetime import date
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from ..agent.chat_agent import MossAgent
from ..config import Config, reload_config, save_config
from ..digest.pipeline import DailyResult, find_daily_report_paths, needs_daily_report
from ..tts import AudioPlayer
from ..utils import open_folder, open_in_browser
from .autostart import is_autostart_enabled, set_autostart
from .article_viewer import apply_qt_proxy_from_config
from .bubble import SpeechBubble
from .companion import CompanionManager
from .hotkey import GlobalHotkeyManager
from .icons import bind_icon, refresh_icons
from .main_window import MainWindow
from .pet_window import PetWindow
from .skin import SKINS_DIR, Skin, list_skins, load_skin
from .snipper import ScreenSnipper
from .state_machine import PetStateMachine
from .theme import THEME_META, build_palette, build_qss, get_theme_id, get_theme_meta, normalize_theme
from .worker import DigestWorker, TTSWorker

log = logging.getLogger(__name__)


class MossController(QObject):
    def __init__(
        self,
        cfg: Config,
        *,
        startup_check: bool = True,
        start_minimized: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.cfg = cfg
        self._startup_check = startup_check
        self._worker: DigestWorker | None = None
        self._tts_worker: TTSWorker | None = None
        self._unread_report: Path | None = None
        self._last_progress = "正在搜集情报…"
        self._hide_hint_shown = False
        self.agent = MossAgent(cfg)
        # 启动时若 persona.yaml 已有自定义称呼，确保与内存配置保持一致
        p_data = self.agent.persona.load()
        p_title = str(p_data.get("user_title") or "").strip()
        if p_title and p_title != str(self.cfg.get_path("persona.user_title", "B0SS") or "").strip():
            self.cfg.set_path("persona.user_title", p_title)

        self.audio_player = AudioPlayer(self)
        self.audio_player.started.connect(self._on_tts_started)
        self.audio_player.finished.connect(self._on_tts_finished)
        self.audio_player.failed.connect(self._on_tts_failed)

        self.companion = CompanionManager(self.cfg, parent=self)
        self.companion.reminder_triggered.connect(self._on_companion_reminder)
        self.companion.dnd_changed.connect(lambda _dnd: self._sync_all_toggles())
        apply_qt_proxy_from_config(self.cfg)

        self.skin: Skin = load_skin(
            cfg.get_path("pet.skin", "default"),
            float(cfg.get_path("pet.scale", 1.0)),
        )
        QApplication.setWindowIcon(QIcon(self.skin.icon))

        self.pet = PetWindow(
            self.skin,
            always_on_top=bool(cfg.get_path("pet.always_on_top", True)),
        )
        self.bubble = SpeechBubble(theme_id=get_theme_id(self.cfg))
        self.sm = PetStateMachine(
            autonomous_walk=bool(cfg.get_path("pet.autonomous_walk", True)),
            sleep_after_sec=int(cfg.get_path("pet.sleep_after_sec", 180)),
            user_title=self._user_title(),
            parent=self,
        )

        self._restore_position()
        self.sm.sync_geometry(self.pet.pos(), self.skin.size)

        # 桌面应用主窗口
        self.main_win = MainWindow(self.cfg, self.agent, self.skin, companion=self.companion)
        self.main_win.refresh_requested.connect(lambda: self.trigger_digest(force=True))
        self.main_win.theme_selected.connect(self.switch_theme)
        self.main_win.skin_selected.connect(self.switch_skin)
        self.main_win.scale_changed.connect(self._on_scale_changed)
        self.main_win.settings_saved.connect(self._apply_reloaded_settings)
        self.main_win.persona_updated.connect(self._on_persona_updated)
        self.main_win.toggle_pet_requested.connect(self.toggle_pet_visible)
        self.main_win.walk_toggled.connect(self._toggle_walk)
        self.main_win.top_toggled.connect(self._toggle_always_on_top)
        self.main_win.speak_requested.connect(lambda txt: self.speak_text(txt, force=False))
        self.main_win.stop_speak_requested.connect(self.audio_player.stop)
        self.main_win.test_speak_requested.connect(self._on_test_speak)
        self.main_win.chat_widget.replied_ready.connect(lambda: self.sm.set_talk(3000))
        self.main_win.chat_widget.memory_manager_requested.connect(lambda: self.show_main_window(3))
        self.main_win.chat_widget.snip_requested.connect(self.start_snip)
        self.main_win.hidden_to_tray.connect(self._on_main_hidden)

        # 截图 & 全局快捷键
        self.snipper = ScreenSnipper(self.cfg.data_dir / "snips")
        self.snipper.captured.connect(self._on_snip_captured)
        self.hotkeys = GlobalHotkeyManager(self)

        # 状态机 <-> 桌宠窗口
        self.sm.state_changed.connect(self.pet.set_action)
        self.sm.move_requested.connect(self.pet.move_clamped)
        self.sm.quip_requested.connect(self._on_quip)

        self.pet.position_changed.connect(self._on_pet_moved)
        self.pet.drag_started.connect(self._on_drag_started)
        self.pet.drag_ended.connect(self._on_drag_ended)
        self.pet.clicked.connect(self._on_pet_clicked)
        self.pet.double_clicked.connect(self.open_today_or_generate)
        self.pet.context_menu_requested.connect(self._show_context_menu)
        self.pet.files_dropped.connect(self._on_files_dropped)

        # 托盘图标 & 菜单
        self._menu = self._build_menu()
        self.tray = QSystemTrayIcon(QIcon(self.skin.icon), self)
        self.tray.setToolTip(f"{self.cfg.get_path('persona.name', 'MOSS')} · AI 科技情报员")
        self.tray.setContextMenu(self._menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        self.pet.show()
        self._apply_theme(get_theme_id(self.cfg))
        self._sync_all_toggles()
        self._apply_hotkeys()
        if not start_minimized:
            self.main_win.show()

        # 定期跨日检查
        interval_min = max(5, int(cfg.get_path("schedule.check_interval_min", 30)))
        self._rollover_timer = QTimer(self)
        self._rollover_timer.setInterval(interval_min * 60 * 1000)
        self._rollover_timer.timeout.connect(self._on_rollover_check)
        self._rollover_timer.start()

        if self._startup_check and cfg.get_path("schedule.auto_check_on_startup", True):
            delay_ms = max(300, int(cfg.get_path("schedule.startup_delay_sec", 3)) * 1000)
            QTimer.singleShot(delay_ms, self._on_startup_check)

    # ---------------------------------------------------------------- 位置记忆
    @property
    def _ui_state_path(self) -> Path:
        return self.cfg.data_dir / "ui_state.json"

    def _restore_position(self) -> None:
        pos: QPoint | None = None
        if self._ui_state_path.exists():
            try:
                data = json.loads(self._ui_state_path.read_text(encoding="utf-8"))
                pos = QPoint(int(data["x"]), int(data["y"]))
            except Exception:  # noqa: BLE001
                pos = None
        if pos is None:
            screen = QGuiApplication.primaryScreen()
            avail = screen.availableGeometry() if screen else None
            if avail:
                pos = QPoint(
                    avail.right() - self.skin.size[0] - 28,
                    avail.bottom() - self.skin.size[1] - 24,
                )
            else:
                pos = QPoint(200, 200)
        self.pet.move_clamped(pos.x(), pos.y())

    def _save_position(self) -> None:
        try:
            self._ui_state_path.write_text(
                json.dumps({"x": self.pet.x(), "y": self.pet.y()}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass

    # ---------------------------------------------------------------- 菜单与托盘
    def _build_menu(self) -> QMenu:
        tid = get_theme_id(self.cfg)
        menu = QMenu()
        act_main = menu.addAction("打开 MOSS 主界面")
        f = act_main.font()
        f.setBold(True)
        act_main.setFont(f)
        bind_icon(act_main, "planet", 15, theme_id=tid)
        act_main.triggered.connect(lambda: self.show_main_window(0))

        act_chat = menu.addAction("和 MOSS 对话")
        bind_icon(act_chat, "chat", 15, theme_id=tid)
        act_chat.triggered.connect(lambda: self.show_main_window(1))

        act_snip = menu.addAction("截图问 MOSS")
        bind_icon(act_snip, "scissors", 15, theme_id=tid)
        act_snip.triggered.connect(self.start_snip)

        act_open = menu.addAction("今日 AI 日报")
        bind_icon(act_open, "digest", 15, theme_id=tid)
        act_open.triggered.connect(self.open_today_or_generate)

        self._act_refresh = menu.addAction("立即刷新日报")
        bind_icon(self._act_refresh, "refresh", 15, theme_id=tid)
        self._act_refresh.triggered.connect(lambda: self.trigger_digest(force=True))

        act_kb = menu.addAction("知识库检索与导入")
        bind_icon(act_kb, "knowledge", 15, theme_id=tid)
        act_kb.triggered.connect(lambda: self.show_main_window(2))

        act_mem = menu.addAction("记忆与人设管理")
        bind_icon(act_mem, "memory", 15, theme_id=tid)
        act_mem.triggered.connect(lambda: self.show_main_window(3))

        act_comp = menu.addAction("陪伴与番茄钟")
        bind_icon(act_comp, "timer", 15, theme_id=tid)
        act_comp.triggered.connect(lambda: self.show_main_window(4))

        menu.addSeparator()

        self._act_walk = QAction("允许自由走动", menu, checkable=True)
        bind_icon(self._act_walk, "walk", 15, theme_id=tid)
        self._act_walk.toggled.connect(self._toggle_walk)
        menu.addAction(self._act_walk)

        self._act_top = QAction("始终置顶", menu, checkable=True)
        bind_icon(self._act_top, "pin", 15, theme_id=tid)
        self._act_top.toggled.connect(self._toggle_always_on_top)
        menu.addAction(self._act_top)

        self._act_dnd = QAction("勿扰模式", menu, checkable=True)
        bind_icon(self._act_dnd, "bell_off", 15, theme_id=tid)
        self._act_dnd.toggled.connect(self._toggle_dnd)
        menu.addAction(self._act_dnd)

        self._act_vis = QAction("隐藏 / 显示桌面小宠物", menu)
        bind_icon(self._act_vis, "eye", 15, theme_id=tid)
        self._act_vis.triggered.connect(self.toggle_pet_visible)
        menu.addAction(self._act_vis)

        menu.addSeparator()

        self._skin_menu = menu.addMenu("切换皮肤")
        bind_icon(self._skin_menu.menuAction(), "palette", 15, theme_id=tid)
        self._skin_menu.aboutToShow.connect(self._populate_skin_menu)

        self._act_autostart = QAction("开机自动启动", menu, checkable=True)
        bind_icon(self._act_autostart, "power", 15, theme_id=tid)
        self._act_autostart.toggled.connect(self._toggle_autostart)
        menu.addAction(self._act_autostart)

        act_settings = menu.addAction("应用设置")
        bind_icon(act_settings, "settings", 15, theme_id=tid)
        act_settings.triggered.connect(lambda: self.show_main_window(6))

        act_dir = menu.addAction("打开报告目录")
        bind_icon(act_dir, "folder", 15, theme_id=tid)
        act_dir.triggered.connect(lambda: open_folder(self.cfg.data_dir / "reports"))

        menu.addSeparator()
        act_quit = menu.addAction("退出 MOSS")
        bind_icon(act_quit, "power", 15, theme_id=tid)
        act_quit.triggered.connect(self.quit_app)
        return menu

    def _sync_all_toggles(self) -> None:
        walk = bool(self.cfg.get_path("pet.autonomous_walk", True))
        top = bool(self.cfg.get_path("pet.always_on_top", True))
        scale = float(self.cfg.get_path("pet.scale", 1.0))

        self._act_walk.blockSignals(True)
        self._act_walk.setChecked(walk)
        self._act_walk.blockSignals(False)

        self._act_top.blockSignals(True)
        self._act_top.setChecked(top)
        self._act_top.blockSignals(False)

        self._act_autostart.blockSignals(True)
        self._act_autostart.setChecked(is_autostart_enabled())
        self._act_autostart.blockSignals(False)

        self._act_dnd.blockSignals(True)
        self._act_dnd.setChecked(self.companion.dnd)
        self._act_dnd.blockSignals(False)

        self.main_win.sync_pet_toggles(self.pet.isVisible(), walk, top, scale)

    def _populate_skin_menu(self) -> None:
        self._skin_menu.clear()
        cur_id = self.cfg.get_path("pet.skin", "default")
        for sid, sname in list_skins():
            act = self._skin_menu.addAction(sname)
            act.setCheckable(True)
            act.setChecked(sid == cur_id)
            act.triggered.connect(lambda _=False, target=sid: self.switch_skin(target))
        self._skin_menu.addSeparator()
        act_dir = self._skin_menu.addAction("打开皮肤目录")
        bind_icon(act_dir, "folder", 15, theme_id=get_theme_id(self.cfg))
        act_dir.triggered.connect(lambda: open_folder(SKINS_DIR))

    def _apply_theme(self, theme_id: str) -> None:
        tid = normalize_theme(theme_id)
        app = QApplication.instance()
        if app is not None:
            app.setPalette(build_palette(tid))
            app.setStyleSheet(build_qss(tid))
        self.bubble.set_theme(tid)
        self.main_win.apply_theme(tid)
        refresh_icons(self._menu, tid)

    def _user_title(self) -> str:
        return str(self.cfg.get_path("persona.user_title", "B0SS") or "B0SS").strip() or "B0SS"

    def _on_persona_updated(self) -> None:
        user = self._user_title()
        self.sm.set_user_title(user)
        self.companion.reload_config(self.cfg)
        self._say(f"{user}，我记住你的新称呼啦！", duration_ms=4000)

    def switch_theme(self, theme_id: str) -> None:
        tid = normalize_theme(theme_id)
        self.cfg.set_path("ui.theme", tid)
        try:
            save_config(self.cfg)
        except OSError as e:
            log.warning("保存主题配置失败: %s", e)
            QMessageBox.warning(None, "保存主题失败", f"无法写入配置文件：{e}")
        self._apply_theme(tid)
        self.main_win.settings_page.reload()
        label = get_theme_meta(tid)["name"]
        self._say(f"{self._user_title()}，已切换为「{label}」界面主题！", duration_ms=4000)

    def switch_skin(self, skin_id: str) -> None:
        try:
            scale = float(self.cfg.get_path("pet.scale", 1.0))
            new_skin = load_skin(skin_id, scale)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(None, "切换皮肤失败", f"加载皮肤 {skin_id} 失败：{e}")
            return
        self.cfg.set_path("pet.skin", skin_id)
        try:
            save_config(self.cfg)
        except OSError as e:
            log.warning("保存皮肤配置失败: %s", e)
            QMessageBox.warning(None, "保存皮肤配置失败", f"无法写入配置文件：{e}")
        self.skin = new_skin
        self.pet.set_skin(self.skin)
        icon = QIcon(self.skin.icon)
        QApplication.setWindowIcon(icon)
        self.tray.setIcon(icon)
        self.main_win.update_skin_preview(self.skin)
        self._say(f"{self._user_title()}，换上新皮肤「{self.skin.name}」啦！", duration_ms=4500)

    def _on_scale_changed(self, scale: float) -> None:
        self.cfg.set_path("pet.scale", scale)
        try:
            save_config(self.cfg)
        except OSError as e:
            log.warning("保存缩放配置失败: %s", e)
        self.skin = load_skin(self.cfg.get_path("pet.skin", "default"), scale)
        self.pet.set_skin(self.skin)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        self.sm.wake_up()
        self._sync_all_toggles()
        self._menu.popup(global_pos)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_main_window(0)

    def show_main_window(self, page_index: int = 0) -> None:
        self.main_win.open_page(page_index)
        self.main_win.showNormal()
        self.main_win.raise_()
        self.main_win.activateWindow()

    def _on_main_hidden(self) -> None:
        if not self._hide_hint_shown:
            self._hide_hint_shown = True
            self._say(f"{self._user_title()}，主界面已收起，点我或托盘随时回来～", duration_ms=5000)

    def toggle_pet_visible(self) -> None:
        if self.pet.isVisible():
            self.bubble.hide()
            self.pet.hide()
        else:
            self.bring_to_front()
        self._sync_all_toggles()

    def bring_to_front(self) -> None:
        self.pet.show()
        self.pet.raise_()
        self.sm.wake_up()
        self._sync_all_toggles()

    # ---------------------------------------------------------------- 窗口 & 状态机事件
    def _on_pet_moved(self, rect) -> None:
        self.sm.sync_geometry(rect.topLeft(), self.skin.size)
        if self.bubble.isVisible():
            self.bubble.reposition(rect)

    def _on_drag_started(self) -> None:
        self.sm.begin_drag()
        if self.bubble.isVisible():
            self.bubble.reposition(self.pet.frameGeometry())

    def _on_drag_ended(self, _pos: QPoint) -> None:
        self.sm.end_drag()
        self._save_position()

    def _on_quip(self, text: str) -> None:
        if self.companion.dnd:
            return
        if self.pet.isVisible() and not self.bubble.isVisible() and not self.main_win.isVisible():
            self._say(text, duration_ms=5500)

    def _on_pet_clicked(self) -> None:
        if self.sm.wake_up():
            self.sm.set_talk(2500)
            self._say(f"唔…我没睡着！随时在帮 {self._user_title()} 盯着呢。", duration_ms=4500)
            return
        if self._worker and self._worker.isRunning():
            self._say(self._last_progress, duration_ms=4500)
            return
        if self._unread_report and self._unread_report.exists():
            self._unread_report = None
            self.show_main_window(0)
            return
        self.show_main_window(1)

    # ---------------------------------------------------------------- 日报生成与打开
    def _on_startup_check(self) -> None:
        if needs_daily_report(self.cfg):
            self.trigger_digest(force=False)
        else:
            self.main_win.set_status("今日日报已就绪", busy=False)
            self._say(
                f"{self._user_title()} 回来啦！今日 AI 日报已经备好～",
                duration_ms=6500,
                on_click=lambda: self.show_main_window(0),
                hint="👉 点击打开 MOSS 阅读日报",
            )

    def _on_rollover_check(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        if needs_daily_report(self.cfg):
            self.trigger_digest(force=False)

    def open_today_or_generate(self) -> None:
        _, html_p, _ = find_daily_report_paths(self.cfg, date.today())
        if html_p.exists() and not needs_daily_report(self.cfg):
            self._unread_report = None
            self.show_main_window(0)
        else:
            self.show_main_window(0)
            self.trigger_digest(force=False)

    def trigger_digest(self, *, force: bool = False) -> None:
        if self._worker and self._worker.isRunning():
            self._say(f"{self._user_title()} 别急，我已经在搜集今天的资讯啦！", duration_ms=4000)
            return
        self._unread_report = None
        self._act_refresh.setEnabled(False)
        self.sm.start_work()
        self._last_progress = f"{self._user_title()}，我开始搜集今天的 AI 情报啦！"
        self.main_win.set_status(self._last_progress, busy=True)
        self._say(self._last_progress, duration_ms=0)

        self._worker = DigestWorker(self.cfg, force=force, parent=self)
        self._worker.progress.connect(self._on_digest_progress)
        self._worker.completed.connect(self._on_digest_completed)
        self._worker.failed.connect(self._on_digest_failed)
        self._worker.start()

    def _on_digest_progress(self, msg: str) -> None:
        self._last_progress = msg
        self.main_win.set_status(msg, busy=True)
        if self.pet.isVisible():
            self._say(msg, duration_ms=0)

    def _on_digest_completed(self, res: DailyResult) -> None:
        self._act_refresh.setEnabled(True)
        self.main_win.refresh_reports()
        if res.skipped:
            self.sm.finish_work(ok=True)
            self.main_win.set_status("今日日报已是最新", busy=False)
            self._say(
                f"{self._user_title()}，今天的 AI 日报已经是最新的啦！",
                duration_ms=6500,
                on_click=lambda: self.show_main_window(0),
                hint="👉 点击查看今日日报",
            )
            return

        self._unread_report = res.html_path
        if res.error:
            self.sm.finish_work(ok=False)
            self.main_win.set_status("生成完成（原始列表）", busy=False)
            self._say(
                "情报抓取完毕，但 AI 总结遇到了点状况（已保留原始列表）。",
                duration_ms=15000,
                on_click=lambda: self.show_main_window(0),
                hint="👉 点击查看原始版日报",
            )
        else:
            self.sm.finish_work(ok=True)
            self.main_win.set_status("今日日报已就绪", busy=False)
            self._say(
                f"{self._user_title()}，今日 AI 早报已就绪！",
                duration_ms=30000,
                on_click=lambda: self._open_unread_in_app(),
                hint="👉 点击打开今日日报",
            )
            if not self.pet.isVisible():
                self.tray.showMessage("MOSS", f"{self._user_title()}，今日 AI 早报已就绪！", QSystemTrayIcon.Information, 5000)

    def _open_unread_in_app(self) -> None:
        self._unread_report = None
        self.show_main_window(0)

    def _on_digest_failed(self, err: str) -> None:
        self._act_refresh.setEnabled(True)
        self.sm.finish_work(ok=False)
        self.main_win.set_status("抓取失败", busy=False)
        log.error("后台生成日报异常: %s", err)
        self._say(f"糟糕 {self._user_title()}，搜集情报失败了：{err[:90]}", duration_ms=12000)

    # ---------------------------------------------------------------- 设置 & 开关
    def _toggle_walk(self, checked: bool) -> None:
        self.cfg.set_path("pet.autonomous_walk", checked)
        save_config(self.cfg)
        self.sm.set_autonomous_walk(checked)
        self._sync_all_toggles()

    def _toggle_always_on_top(self, checked: bool) -> None:
        self.cfg.set_path("pet.always_on_top", checked)
        save_config(self.cfg)
        self.pet.set_always_on_top(checked)
        self._sync_all_toggles()

    def _toggle_autostart(self, checked: bool) -> None:
        try:
            set_autostart(checked)
            self._say("已开启开机自动启动！" if checked else "已关闭开机自动启动。", duration_ms=4000)
        except OSError as e:
            QMessageBox.warning(None, "警告", f"修改开机自启失败：{e}")
        self._sync_all_toggles()
        self.main_win.settings_page.reload()

    def _apply_reloaded_settings(self) -> None:
        fresh = reload_config()
        self.cfg.clear()
        self.cfg.update(fresh)
        self.agent.cfg = self.cfg
        self.agent.reset_llm()
        self.snipper.save_dir = self.cfg.data_dir / "snips"
        self.main_win.sync_config(self.cfg)
        apply_qt_proxy_from_config(self.cfg)
        self.skin = load_skin(
            self.cfg.get_path("pet.skin", "default"),
            float(self.cfg.get_path("pet.scale", 1.0)),
        )
        self.pet.set_skin(self.skin)
        self.pet.set_always_on_top(bool(self.cfg.get_path("pet.always_on_top", True)))
        icon = QIcon(self.skin.icon)
        QApplication.setWindowIcon(icon)
        self.tray.setIcon(icon)
        self.main_win.update_skin_preview(self.skin)
        self.sm.set_autonomous_walk(bool(self.cfg.get_path("pet.autonomous_walk", True)))
        self.sm.sleep_after_sec = max(15, int(self.cfg.get_path("pet.sleep_after_sec", 180)))
        self.sm.set_user_title(self._user_title())
        self.main_win.refresh_user_title()
        self.companion.reload_config(self.cfg)
        self._apply_theme(get_theme_id(self.cfg))
        self._apply_hotkeys()
        self._sync_all_toggles()
        self._say(f"设置已更新，{self._user_title()}！", duration_ms=4000)

    # ---------------------------------------------------------------- 语音播报与陪伴提醒
    def _toggle_dnd(self, checked: bool) -> None:
        self.companion.set_dnd(checked)
        self._sync_all_toggles()

    def _on_companion_reminder(self, kind: str, msg: str) -> None:
        if self.pet.isVisible():
            self.sm.wake_up()
            self.sm.set_talk(4500)
            self._say(
                msg,
                duration_ms=10000,
                on_click=(lambda: self.show_main_window(4)) if kind == "pomodoro" else None,
            )
        else:
            self.tray.showMessage("MOSS 提醒", msg, QSystemTrayIcon.Information, 6000)

    def speak_text(
        self,
        text: str,
        *,
        force: bool = False,
        tts_override: dict | None = None,
    ) -> None:
        if not force and not self.cfg.get_path("tts.enabled", False):
            ans = QMessageBox.question(
                self.main_win,
                "语音播报未启用",
                "语音播报默认处于关闭状态。\n是否前往「应用设置 → 🔊 语音播报」开启并选择引擎？",
            )
            if ans == QMessageBox.Yes:
                self.show_main_window(6)
                tabs = getattr(self.main_win.settings_page, "_tabs", None)
                if tabs is not None and tabs.count() >= 4:
                    tabs.setCurrentIndex(3)
            return

        if self._tts_worker and self._tts_worker.isRunning():
            return

        self.audio_player.stop()
        self.main_win.set_speaking(True)
        self.main_win.set_status("🔊 正在合成语音…", busy=False)

        cfg_override = None
        if tts_override is not None:
            cfg_override = Config(copy.deepcopy(dict(self.cfg)))
            cfg_override.set_path("tts", tts_override)

        self._tts_worker = TTSWorker(self.cfg, text, cfg_override=cfg_override, parent=self)
        self._tts_worker.ready.connect(self.audio_player.play)
        self._tts_worker.failed.connect(self._on_tts_failed)
        self._tts_worker.start()

    def _on_test_speak(self, text: str) -> None:
        try:
            tts_cfg = self.main_win.settings_page.voice_page.collect_tts_config()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self.main_win, "参数有误", str(e))
            return
        self.speak_text(text, force=True, tts_override=tts_cfg)

    def _on_tts_started(self, _path: Path) -> None:
        self.main_win.set_speaking(True)
        self.main_win.set_status("🔊 正在播报…", busy=False)
        self.sm.set_talk(6000)

    def _on_tts_finished(self) -> None:
        self.main_win.set_speaking(False)
        self.main_win.set_status("待命中", busy=False)

    def _on_tts_failed(self, err: str) -> None:
        self.main_win.set_speaking(False)
        self.main_win.set_status("语音播报失败", busy=False)
        QMessageBox.warning(self.main_win, "语音播报失败", err)

    # ---------------------------------------------------------------- 截图、拖放与热键
    def _apply_hotkeys(self) -> None:
        statuses = self.hotkeys.apply_config(
            self.cfg,
            {
                "open_chat": self._hotkey_open_chat,
                "snip_ask": self.start_snip,
            },
        )
        models_page = getattr(self.main_win.settings_page, "models_page", None)
        if models_page is not None:
            models_page.set_hotkey_statuses(statuses)

    def _hotkey_open_chat(self) -> None:
        self.show_main_window(1)
        self.bring_to_front()
        self.main_win.chat_widget._input.setFocus()

    def start_snip(self) -> None:
        QTimer.singleShot(120, self.snipper.start)

    def _on_snip_captured(self, img_path: Path) -> None:
        self.show_main_window(1)
        self.bring_to_front()
        self.main_win.chat_widget.add_attachments([img_path])

    def _on_files_dropped(self, paths: list[Path]) -> None:
        self.show_main_window(1)
        self.bring_to_front()
        self.main_win.chat_widget.add_attachments(paths)

    def _say(self, text: str, *, duration_ms: int = 6000, on_click=None, hint: str = "") -> None:
        if not self.pet.isVisible():
            return
        self.bubble.show_message(
            text,
            anchor_rect=self.pet.frameGeometry(),
            duration_ms=duration_ms,
            on_click=on_click,
            hint=hint,
        )

    def handle_external_message(self, msg: str) -> None:
        if msg == "SHOW":
            self.show_main_window(0)
            self.bring_to_front()
            self._say(f"{self._user_title()}，我已经在桌面上啦！", duration_ms=4000)

    def quit_app(self) -> None:
        self.hotkeys.dispose()
        self.audio_player.stop()
        self.companion.dispose()
        self.snipper.close()
        self._save_position()
        self.main_win.force_close()
        self.bubble.close()
        self.pet.close()
        self.tray.hide()
        if self._worker and self._worker.isRunning():
            self._worker.wait(1500)
        if self._tts_worker and self._tts_worker.isRunning():
            self._tts_worker.wait(1000)
        cw = self.main_win.chat_widget._chat_worker
        if cw and cw.isRunning():
            cw.wait(1000)
        mw = self.main_win.chat_widget._consolidate_worker
        if mw and mw.isRunning():
            mw.wait(2000)
        QApplication.quit()
