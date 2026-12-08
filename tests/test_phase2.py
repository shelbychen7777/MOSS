"""阶段 2 自动化验证测试。"""
from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moss.app.autostart import autostart_command
from moss.app.bubble import SpeechBubble
from moss.app.default_skin import ensure_default_skin
from moss.app.dialogs import HistoryDialog, SettingsDialog
from moss.app.pet_window import PetWindow
from moss.app.skin import list_skins, load_skin
from moss.app.state_machine import PetState, PetStateMachine
from moss.config import load_config
from moss.digest.pipeline import list_reports, needs_daily_report

_APP = QApplication.instance() or QApplication([])


class Phase2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_default_skin()
        cls.cfg = load_config()

    def test_skin_loader(self) -> None:
        skins = list_skins()
        self.assertTrue(any(sid == "default" for sid, _ in skins))
        skin = load_skin("default", scale=1.0)
        for act in ("idle", "walk", "sleep", "work", "done", "error", "drag", "talk"):
            self.assertIn(act, skin.actions)
            clip = skin.get_action(act)
            self.assertGreater(len(clip.frames), 0)
            self.assertEqual(len(clip.frames), len(clip.frames_left))
            self.assertFalse(clip.frames[0].isNull())
        self.assertEqual(skin.get_action("nonexistent").name, "idle")
        self.assertFalse(skin.icon.isNull())

    def test_state_machine_transitions(self) -> None:
        sm = PetStateMachine(autonomous_walk=True, sleep_after_sec=60)
        sm.sync_geometry(QPoint(300, 300), (140, 140))
        events: list[tuple[str, bool]] = []
        sm.state_changed.connect(lambda a, left: events.append((a, left)))

        sm.start_work()
        self.assertEqual(sm.state, PetState.WORK)
        self.assertTrue(sm.job_active)

        sm.begin_drag()
        self.assertEqual(sm.state, PetState.DRAG)
        sm.end_drag()
        self.assertEqual(sm.state, PetState.WORK)

        sm.finish_work(True)
        self.assertEqual(sm.state, PetState.DONE)
        self.assertFalse(sm.job_active)

        sm.finish_work(False)
        self.assertEqual(sm.state, PetState.ERROR)

        sm._transition(PetState.SLEEP)
        self.assertTrue(sm.wake_up())
        self.assertEqual(sm.state, PetState.IDLE)
        self.assertGreaterEqual(len(events), 5)

    def test_digest_helpers(self) -> None:
        today = date(2026, 11, 30)
        self.assertFalse(needs_daily_report(self.cfg, today))
        self.assertTrue(needs_daily_report(self.cfg, today + timedelta(days=365)))
        reports = list_reports(self.cfg)
        self.assertTrue(any(r["date"] == "2026-11-30" and r["overview"] for r in reports))

    def test_autostart_command(self) -> None:
        cmd = autostart_command()
        self.assertIn("main.py", cmd)
        self.assertTrue("pythonw.exe" in cmd.lower() or "python.exe" in cmd.lower())

    def test_widgets_instantiate(self) -> None:
        skin = load_skin("default", scale=1.0)
        pet = PetWindow(skin, always_on_top=True)
        bubble = SpeechBubble()
        hist = HistoryDialog(self.cfg)
        settings = SettingsDialog(self.cfg)
        bubble.show_message("Hello B0SS", anchor_rect=pet.frameGeometry(), duration_ms=1000, hint="查看")
        self.assertTrue(bubble.isVisible())
        bubble.close()
        pet.close()
        hist.close()
        settings.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
