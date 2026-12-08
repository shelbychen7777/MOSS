"""v2.3 tests: pluggable TTS engines, local ONNX import, companion Pomodoro/reminders/greetings, and UI."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from moss.agent.chat_agent import MossAgent
from moss.app.companion import CompanionManager, build_greeting
from moss.app.main_window import CompanionWidget, MainWindow, ReportReaderWidget, SettingsPageWidget
from moss.app.skin import load_skin
from moss.config import Config
from moss.knowledge.chroma_store import KnowledgeStore
from moss.tts import (
    EdgeTTSEngine,
    HttpTTSEngine,
    LocalOnnxTTSEngine,
    TTSError,
    build_digest_speech_text,
    clean_text_for_tts,
    create_tts_engine,
    import_voice_pack,
    list_voice_packs,
)


def _make_cfg(root: Path) -> Config:
    return Config(
        {
            "persona": {"name": "MOSS", "user_title": "B0SS"},
            "paths": {"data_dir": str(root / "data")},
            "network": {"proxy": "", "timeout": 10},
            "llm": {
                "provider": "gemini",
                "model": "gemini-3.8-flash",
                "api_key_env": "GEMINI_API_KEY",
            },
            "tts": {
                "enabled": False,
                "engine": "edge",
                "edge_voice": "zh-CN-XiaoxiaoNeural",
                "edge_rate": "+0%",
                "local_pack": "",
                "http_url": "http://127.0.0.1:9880/tts",
                "http_method": "POST",
                "http_headers": {},
                "http_body_template": '{"text": "{text}", "text_lang": "zh"}',
                "http_response_format": "wav",
            },
            "companion": {
                "dnd": False,
                "pomodoro_work_min": 25,
                "pomodoro_break_min": 5,
                "sedentary_enabled": True,
                "sedentary_interval_min": 50,
                "water_enabled": True,
                "water_interval_min": 60,
                "eye_enabled": True,
                "eye_interval_min": 40,
                "greetings_enabled": True,
            },
        }
    )


class TestTTSEngines(unittest.TestCase):
    def test_text_cleaning_and_digest_script(self) -> None:
        raw = "# 今日头条\n- **OpenAI** 发布 [新模型](https://openai.com/x) `v2` https://example.com\n\n> 值得关注"
        cleaned = clean_text_for_tts(raw)
        self.assertNotIn("https://", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertIn("OpenAI 发布 新模型 v2", cleaned)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            cfg = _make_cfg(Path(td))
            daily = {
                "date": "2026-11-30",
                "overview": "今天大模型推理优化进展显著。",
                "top": [{"title_zh": "某开源推理引擎提速三倍", "summary_zh": "支持消费级显卡运行。"}],
                "moss_comment": "开源生态越来越卷啦。",
            }
            script = build_digest_speech_text(daily, cfg)
            self.assertIn("2026-11-30", script)
            self.assertIn("开源推理引擎提速三倍", script)

            weekly = {
                "kind": "weekly",
                "period_label": "本周周报",
                "title": "多模态与 Agent 协同提速",
                "overview": "多模态小模型进入桌面端。",
                "trends": [{"theme": "桌面 Agent", "summary": "原生多模态与快捷键集成成为常态。"}],
                "outlook": "下周关注本地语音方案。",
            }
            w_script = build_digest_speech_text(weekly, cfg)
            self.assertIn("本周周报", w_script)
            self.assertIn("桌面 Agent", w_script)

    def test_import_local_onnx_pack_and_command_runner(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            voices_dir = root / "voices"
            src_dir = root / "src_pack"
            src_dir.mkdir()
            (src_dir / "demo.onnx").write_bytes(b"onnx-placeholder")

            # 导入目录
            info = import_voice_pack(src_dir, voices_dir=voices_dir)
            self.assertEqual(info.id, "src_pack")
            self.assertEqual(info.model_file, "demo.onnx")
            self.assertTrue((info.path / "voice.json").exists())

            # 导入 ZIP（含单层父目录）
            zip_path = root / "my_zip_voice.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("nested/voice.onnx", b"zip-onnx")
            info2 = import_voice_pack(zip_path, voices_dir=voices_dir)
            self.assertEqual(info2.id, "my_zip_voice")
            self.assertEqual(len(list_voice_packs(voices_dir)), 2)

            # 无 .onnx 目录校验
            bad_dir = root / "bad_pack"
            bad_dir.mkdir()
            (bad_dir / "readme.txt").write_text("empty", encoding="utf-8")
            with self.assertRaises(TTSError):
                import_voice_pack(bad_dir, voices_dir=voices_dir)

            # 无 runtime 且未配 command 时应报错提示
            cfg = _make_cfg(root)
            cfg.set_path("tts.engine", "local_onnx")
            cfg.set_path("tts.local_pack", info.id)
            eng = LocalOnnxTTSEngine(cfg, voices_dir=voices_dir)
            with patch.dict(sys.modules, {"sherpa_onnx": None}):
                with self.assertRaises(TTSError):
                    eng.synthesize("你好 MOSS", root / "cache")

            # 通过 voice.json command 模板执行本地合成并缓存
            script = (
                f'"{sys.executable}" -c "import pathlib, sys; txt=sys.stdin.read(); '
                'pathlib.Path(r\'{out}\').write_bytes(b\'RIFFDATA:\' + txt.encode())"'
            )
            import json
            (info.path / "voice.json").write_text(
                json.dumps({"id": info.id, "name": "CmdVoice", "model_file": "demo.onnx", "command": script}),
                encoding="utf-8",
            )
            out_wav = eng.synthesize("测试本地命令语音", root / "cache")
            self.assertTrue(out_wav.exists())
            self.assertIn(b"RIFFDATA:", out_wav.read_bytes())

    def test_http_and_edge_tts_engines(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = _make_cfg(root)

            # HttpTTSEngine
            cfg.set_path("tts.engine", "http")
            http_eng = create_tts_engine(cfg)
            self.assertIsInstance(http_eng, HttpTTSEngine)
            fake_resp = SimpleNamespace(
                content=b"RIFFFAKEWAVE",
                headers={"content-type": "audio/wav"},
                raise_for_status=lambda: None,
            )
            with patch("moss.tts.http_engine.httpx.Client") as mock_cli_cls:
                mock_cli = mock_cli_cls.return_value.__enter__.return_value
                mock_cli.post.return_value = fake_resp
                out1 = http_eng.synthesize("你好 \"B0SS\"", root / "cache")
                out2 = http_eng.synthesize("你好 \"B0SS\"", root / "cache")
                mock_cli.post.assert_called_once()
            self.assertEqual(out1, out2)
            self.assertEqual(out1.read_bytes(), b"RIFFFAKEWAVE")

            # EdgeTTSEngine (mocked Communicate)
            cfg.set_path("tts.engine", "edge")
            edge_eng = create_tts_engine(cfg)
            self.assertIsInstance(edge_eng, EdgeTTSEngine)

            class _FakeComm:
                calls = 0

                def __init__(self, text, voice=None, rate=None, proxy=None):
                    _FakeComm.calls += 1
                    self.text = text
                    self.voice = voice

                async def save(self, path: str) -> None:
                    Path(path).write_bytes(b"ID3FAKEMPEG")

            with patch("edge_tts.Communicate", _FakeComm):
                mp3_1 = edge_eng.synthesize("早上好 B0SS", root / "cache")
                mp3_2 = edge_eng.synthesize("早上好 B0SS", root / "cache")
            self.assertEqual(_FakeComm.calls, 1)
            self.assertEqual(mp3_1, mp3_2)
            self.assertEqual(mp3_1.suffix, ".mp3")


class TestCompanionScheduler(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_greetings_pomodoro_and_dnd(self) -> None:
        self.assertEqual(build_greeting(datetime(2026, 1, 1, 9, 0), "B0SS")[0], "holiday:2026-01-01")
        self.assertEqual(build_greeting(datetime(2026, 10, 24, 10, 0), "B0SS")[0], "holiday:2026-10-24")
        self.assertEqual(build_greeting(datetime(2026, 3, 2, 8, 30), "B0SS")[0], "morning:2026-03-02")
        self.assertEqual(build_greeting(datetime(2026, 3, 2, 12, 15), "B0SS")[0], "noon:2026-03-02")
        self.assertEqual(build_greeting(datetime(2026, 3, 2, 19, 0), "B0SS")[0], "evening:2026-03-02")
        self.assertEqual(build_greeting(datetime(2026, 3, 2, 23, 0), "B0SS")[0], "night:2026-03-02")
        self.assertIsNone(build_greeting(datetime(2026, 3, 2, 15, 0), "B0SS"))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            cfg = _make_cfg(Path(td))
            cm = CompanionManager(cfg)
            cm.start_pomodoro(work_min=1, break_min=1)
            cm.remaining_sec = 1
            cm.step_pomodoro_second()
            self.assertEqual(cm.phase, "break")
            self.assertEqual(cm.completed_cycles, 1)

            # Fast-forward monotonic clock beyond all health intervals
            base = cm._last_health_ts["sedentary"]
            ev1 = cm.check_reminders(now=datetime(2026, 3, 2, 8, 30), monotonic_now=base + 4000)
            kinds1 = [k for k, _m in ev1]
            self.assertIn("sedentary", kinds1)
            self.assertIn("water", kinds1)
            self.assertIn("eye", kinds1)
            self.assertIn("greeting", kinds1)

            # Same greeting window does not repeat same day
            ev2 = cm.check_reminders(now=datetime(2026, 3, 2, 9, 0), monotonic_now=base + 8000)
            self.assertNotIn("greeting", [k for k, _ in ev2])

            # DND suppresses reminders & greetings
            cm.set_dnd(True, persist=False)
            ev3 = cm.check_reminders(now=datetime(2026, 3, 2, 12, 15), monotonic_now=base + 20000)
            self.assertEqual(ev3, [])
            cm.dispose()


class TestV23Widgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_companion_voice_and_main_window_ui(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            cfg = _make_cfg(root)
            store = KnowledgeStore(cfg)
            agent = MossAgent(cfg, store=store, llm=SimpleNamespace(supports_vision=False))
            skin = load_skin("default", 1.0)
            win = MainWindow(cfg, agent, skin)

            self.assertEqual(len(win._nav_buttons), 7)
            win.open_page(4)
            self.assertIsInstance(win._stack.currentWidget(), CompanionWidget)

            # Companion Pomodoro + DND (patch save_config so tests never overwrite D:\MyPet\config.yaml)
            win.companion_page._work_spin.setValue(10)
            win.companion_page._btn_pomo_start.click()
            self.assertEqual(win.companion.phase, "work")
            self.assertEqual(win.companion_page._pomo_time_lbl.text(), "10:00")
            with patch("moss.app.companion.save_config"):
                win.companion_page._dnd_chk.setChecked(True)
            self.assertTrue(win.companion.dnd)

            # VoiceSettingsWidget
            vp = win.settings_page.voice_page
            self.assertFalse(vp._tts_enabled.isChecked())
            idx_http = vp._engine_combo.findData("http")
            vp._engine_combo.setCurrentIndex(idx_http)
            self.assertTrue(vp._http_sec.is_expanded())
            vp._http_headers.setText('{"Authorization": "Bearer abc"}')
            collected = vp.collect_tts_config()
            self.assertEqual(collected["engine"], "http")
            self.assertEqual(collected["http_headers"], {"Authorization": "Bearer abc"})

            # Speak signals on ReportReaderWidget & ChatWidget
            spoken: list[str] = []
            stopped: list[bool] = []
            win.speak_requested.connect(spoken.append)
            win.stop_speak_requested.connect(lambda: stopped.append(True))

            win.report_page._current_digest = {"date": "2026-11-30", "overview": "摘要测试", "top": []}
            win.report_page._btn_speak.click()
            self.assertEqual(len(spoken), 1)
            win.set_speaking(True)
            self.assertIn("停止", win.report_page._btn_speak.text())
            self.assertIn("停止", win.chat_widget._speak_btn.text())
            win.chat_widget._speak_btn.click()
            self.assertEqual(len(stopped), 1)
            win.set_speaking(False)

            win.companion.dispose()
            win.force_close()


if __name__ == "__main__":
    unittest.main()
