"""后台线程：日报生成、知识库导入、知识库检索。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..config import Config
from ..digest.pipeline import run_daily


class DigestWorker(QThread):
    progress = Signal(str)
    completed = Signal(object)  # DailyResult
    failed = Signal(str)

    def __init__(self, cfg: Config, *, force: bool = False, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.force = force

    def run(self) -> None:
        try:
            res = run_daily(force=self.force, cfg=self.cfg, progress=self.progress.emit)
            self.completed.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class ImportWorker(QThread):
    progress = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, cfg: Config, *, mode: str = "import", target_path: str = "", parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.mode = mode
        self.target_path = target_path

    def run(self) -> None:
        try:
            from ..knowledge.chroma_store import KnowledgeStore
            from ..knowledge.importer import import_path

            store = KnowledgeStore(self.cfg)
            if self.mode == "sync_reports":
                res = store.index_existing_reports(progress=self.progress.emit)
            else:
                res = import_path(store, self.target_path, cfg=self.cfg, progress=self.progress.emit)
            self.completed.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class SearchWorker(QThread):
    completed = Signal(list)
    failed = Signal(str)

    def __init__(
        self,
        cfg: Config,
        *,
        query: str,
        date_from: str | None = None,
        date_to: str | None = None,
        section: str | None = None,
        top_k: int = 12,
        parent=None,
    ):
        super().__init__(parent)
        self.cfg = cfg
        self.query = query
        self.date_from = date_from
        self.date_to = date_to
        self.section = section
        self.top_k = top_k

    def run(self) -> None:
        try:
            from ..knowledge.chroma_store import KnowledgeStore

            hits = KnowledgeStore(self.cfg).search(
                self.query,
                top_k=self.top_k,
                date_from=self.date_from,
                date_to=self.date_to,
                section=self.section,
            )
            self.completed.emit(hits)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class ChatWorker(QThread):
    progress = Signal(str)
    replied = Signal(object)  # AgentReply
    failed = Signal(str)

    def __init__(
        self,
        agent,
        user_text: str,
        *,
        attachments=None,
        persist: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.agent = agent
        self.user_text = user_text
        self.attachments = list(attachments or [])
        self.persist = persist

    def run(self) -> None:
        try:
            reply = self.agent.chat(
                self.user_text,
                attachments=self.attachments,
                progress=self.progress.emit,
                persist=self.persist,
            )
            self.replied.emit(reply)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class ConsolidateWorker(QThread):
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, agent, parent=None):
        super().__init__(parent)
        self.agent = agent

    def run(self) -> None:
        try:
            res = self.agent.end_session()
            self.completed.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class PeriodicWorker(QThread):
    progress = Signal(str)
    completed = Signal(object)  # PeriodicResult
    failed = Signal(str)

    def __init__(self, cfg: Config, *, kind: str, date_from, date_to, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.kind = kind
        self.date_from = date_from
        self.date_to = date_to

    def run(self) -> None:
        try:
            from ..digest.periodic import run_periodic

            res = run_periodic(
                self.kind,
                self.date_from,
                self.date_to,
                cfg=self.cfg,
                progress=self.progress.emit,
            )
            self.completed.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class TTSWorker(QThread):
    ready = Signal(Path)
    failed = Signal(str)

    def __init__(self, cfg: Config, text: str, *, cfg_override: Config | None = None, parent=None):
        super().__init__(parent)
        self.cfg = cfg_override or cfg
        self.text = text

    def run(self) -> None:
        try:
            from ..tts import create_tts_engine

            engine = create_tts_engine(self.cfg)
            audio_dir = self.cfg.data_dir / "audio_cache"
            out = engine.synthesize(self.text, audio_dir)
            self.ready.emit(out)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))
