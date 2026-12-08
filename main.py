"""MOSS 桌宠入口：pythonw main.py 或 python main.py [--no-startup-check] [--smoke-test] [--self-check]"""
from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from moss.app.autostart import autostart_command
from moss.app.controller import MossController
from moss.app.default_skin import ensure_default_skin
from moss.app.skin import list_skins, load_skin
from moss.app.theme import build_palette, build_qss, get_theme_id
from moss.config import BUNDLE_DIR, IS_FROZEN, ROOT, load_config
from moss.digest.render import _TPL_DIR
from moss.knowledge.chroma_store import KnowledgeStore

SERVER_NAME = "MOSSDesktopPetSingleInstance"


def _setup_logging(log_path) -> None:
    handlers: list[logging.Handler] = [
        RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )
    for noisy in ("httpx", "httpcore", "google_genai", "chromadb"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _notify_running_instance() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(400):
        return False
    sock.write(b"SHOW")
    sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


def _run_self_check() -> int:
    """离线自检（同时写入 data/self_check.log，方便无控制台的 exe 验证）。"""
    from datetime import datetime

    lines: list[str] = []
    ok = True
    cfg = load_config()
    log_file = cfg.data_dir / "self_check.log"
    try:
        import edge_tts  # noqa: F401
        import openai  # noqa: F401
        from moss.app.article_viewer import has_webengine
        from moss.app.companion import build_greeting
        from moss.app.hotkey import parse_hotkey
        from moss.digest.bookmarks import BookmarkStore
        from moss.llm import get_task_profile_name, list_profiles
        from moss.tts import create_tts_engine, list_voice_packs

        ensure_default_skin()
        skins = list_skins()
        skin_id = cfg.get_path("pet.skin", "default")
        skin = load_skin(skin_id)
        md_ok = (_TPL_DIR / "report.md.j2").exists()
        html_ok = (_TPL_DIR / "report.html.j2").exists()
        stats = KnowledgeStore(cfg).stats()
        cmd = autostart_command()
        profiles = list(list_profiles(cfg).keys())
        digest_prof = get_task_profile_name(cfg, "digest")
        chat_prof = get_task_profile_name(cfg, "chat")
        tts_eng = create_tts_engine(cfg)
        packs = list_voice_packs()
        hk_parsed = parse_hotkey(cfg.get_path("hotkeys.open_chat", "Alt+M"))
        greet = build_greeting(datetime(2026, 1, 1, 9, 0), cfg.get_path("persona.user_title", "B0SS"))
        bms = len(BookmarkStore(cfg).list_all())
        v2_ok = bool(profiles and tts_eng and hk_parsed and greet is not None)
        web_ok = has_webengine()
        reader_mode = cfg.get_path("reader.open_mode", "webview")
        lines.extend([
            f"IS_FROZEN={IS_FROZEN}",
            f"ROOT={ROOT}",
            f"BUNDLE_DIR={BUNDLE_DIR}",
            f"TEMPLATES_OK={md_ok and html_ok} ({_TPL_DIR})",
            f"SKINS={[s[0] for s in skins]}",
            f"ACTIVE_SKIN={skin.id} actions={sorted(skin.actions.keys())}",
            f"CHROMA_STATS={stats}",
            f"AUTOSTART_CMD={cmd}",
            f"LLM_ROUTING=digest:{digest_prof},chat:{chat_prof},profiles={profiles}",
            f"TTS_ENGINE={tts_eng.name},VOICE_PACKS={len(packs)},BOOKMARKS={bms}",
            f"WEBENGINE_OK={web_ok},READER_MODE={reader_mode}",
            f"V2_MODULES_OK={v2_ok}",
            "SELF_CHECK_OK",
        ])
    except Exception as e:  # noqa: BLE001
        import traceback
        ok = False
        lines.append(f"SELF_CHECK_FAILED: {e}")
        lines.append(traceback.format_exc())

    out = "\n".join(lines) + "\n"
    log_file.write_text(out, encoding="utf-8")
    if sys.stdout is not None:
        print(out, end="")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="启动 MOSS 桌面宠物")
    ap.add_argument("--no-startup-check", action="store_true", help="启动时不自动检查生成今日日报")
    ap.add_argument("--minimized", action="store_true", help="启动时不弹出主窗口，仅驻留桌宠与托盘")
    ap.add_argument("--smoke-test", action="store_true", help="启动后验证界面 2 秒并自动退出")
    ap.add_argument("--self-check", action="store_true", help="运行打包与资源离线自检")
    args = ap.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("MOSS")
    app.setQuitOnLastWindowClosed(False)

    if args.self_check:
        return _run_self_check()

    cfg = load_config()
    tid = get_theme_id(cfg)
    app.setPalette(build_palette(tid))
    app.setStyleSheet(build_qss(tid))
    _setup_logging(cfg.data_dir / "moss.log")

    if not args.smoke_test and _notify_running_instance():
        return 0

    server: QLocalServer | None = None
    if not args.smoke_test:
        QLocalServer.removeServer(SERVER_NAME)
        server = QLocalServer()
        server.listen(SERVER_NAME)

    ensure_default_skin()
    controller = MossController(
        cfg,
        startup_check=not (args.no_startup_check or args.smoke_test),
        start_minimized=args.minimized,
    )

    if server is not None:
        def on_new_conn() -> None:
            conn = server.nextPendingConnection()
            if conn and conn.waitForReadyRead(300):
                msg = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
                controller.handle_external_message(msg or "SHOW")
                conn.close()
        server.newConnection.connect(on_new_conn)

    if args.smoke_test:
        QTimer.singleShot(1800, controller.quit_app)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
