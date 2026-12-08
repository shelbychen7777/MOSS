"""Local ONNX voice pack manager and runner (directory/zip import under voices/)."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import wave
import zipfile
from pathlib import Path
from typing import Any

from ..config import ROOT, Config
from .base import BaseTTSEngine, TTSError, VoicePackInfo, clean_text_for_tts

VOICES_DIR = ROOT / "voices"


def _slugify(raw: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip()).strip("_")
    return s or "voice_pack"


def list_voice_packs(voices_dir: Path | None = None) -> list[VoicePackInfo]:
    """Scan voices/ subdirectories for local ONNX voice packs."""
    base = Path(voices_dir) if voices_dir else VOICES_DIR
    if not base.exists():
        return []
    packs: list[VoicePackInfo] = []
    for sub in sorted(base.iterdir()):
        if not sub.is_dir():
            continue
        manifest = sub / "voice.json"
        meta: dict[str, Any] = {}
        if manifest.exists():
            try:
                meta = json.loads(manifest.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        onnx_files = sorted(sub.glob("*.onnx"))
        if not meta and not onnx_files:
            continue

        model_file = str(meta.get("model_file") or (onnx_files[0].name if onnx_files else ""))
        config_file = str(meta.get("config_file") or "")
        if not config_file:
            cfgs = [p for p in sorted(sub.glob("*.json")) if p.name != "voice.json"]
            if cfgs:
                config_file = cfgs[0].name
        tokens_file = str(meta.get("tokens_file") or "")
        if not tokens_file and (sub / "tokens.txt").exists():
            tokens_file = "tokens.txt"

        packs.append(
            VoicePackInfo(
                id=sub.name,
                name=str(meta.get("name") or sub.name),
                path=sub,
                engine_hint=str(meta.get("engine") or "onnx"),
                model_file=model_file,
                config_file=config_file,
                tokens_file=tokens_file,
                command=str(meta.get("command") or ""),
                description=str(meta.get("description") or ""),
            )
        )
    return packs


def _resolve_pack_root(folder: Path) -> Path:
    entries = list(folder.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return folder


def import_voice_pack(src_path: str | Path, voices_dir: Path | None = None) -> VoicePackInfo:
    """Import a local ONNX directory or .zip package into voices/<pack_id>/."""
    src = Path(src_path)
    if not src.exists():
        raise FileNotFoundError(f"语音包路径不存在: {src}")

    base = Path(voices_dir) if voices_dir else VOICES_DIR
    base.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        if src.is_file() and src.suffix.lower() == ".zip":
            extract_dir = Path(td) / "unzipped"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(src, "r") as zf:
                zf.extractall(extract_dir)
            pack_src = _resolve_pack_root(extract_dir)
            raw_id = src.stem
        elif src.is_dir():
            pack_src = src
            raw_id = src.name
        else:
            raise TTSError("仅支持导入本地语音包目录或 .zip 压缩包")

        onnx_files = list(pack_src.glob("*.onnx"))
        manifest_src = pack_src / "voice.json"
        meta: dict[str, Any] = {}
        if manifest_src.exists():
            try:
                meta = json.loads(manifest_src.read_text(encoding="utf-8"))
            except Exception as e:  # noqa: BLE001
                raise TTSError(f"voice.json 解析失败: {e}") from e

        if not onnx_files and not str(meta.get("command") or "").strip():
            raise TTSError("未在目录或压缩包内检测到 *.onnx 模型文件或 voice.json command 配置")

        pack_id = _slugify(str(meta.get("id") or raw_id))
        dest = base / pack_id
        if dest.exists():
            idx = 2
            while (base / f"{pack_id}_{idx}").exists():
                idx += 1
            pack_id = f"{pack_id}_{idx}"
            dest = base / pack_id

        shutil.copytree(pack_src, dest)
        dest_manifest = dest / "voice.json"
        if not dest_manifest.exists():
            first_onnx = sorted(dest.glob("*.onnx"))[0].name
            cfgs = [p.name for p in sorted(dest.glob("*.json")) if p.name != "voice.json"]
            default_meta = {
                "id": pack_id,
                "name": raw_id,
                "engine": "onnx",
                "model_file": first_onnx,
                "config_file": cfgs[0] if cfgs else "",
                "tokens_file": "tokens.txt" if (dest / "tokens.txt").exists() else "",
                "command": "",
            }
            dest_manifest.write_text(
                json.dumps(default_meta, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    for info in list_voice_packs(base):
        if info.id == pack_id:
            return info
    raise TTSError(f"导入后无法识别语音包: {pack_id}")


class LocalOnnxTTSEngine(BaseTTSEngine):
    """Runs imported local ONNX voice packs via custom CLI command or optional sherpa-onnx."""

    name = "local_onnx"

    def __init__(self, cfg: Config, *, voices_dir: Path | None = None):
        self.cfg = cfg
        self.voices_dir = voices_dir or VOICES_DIR

    def _pick_pack(self) -> VoicePackInfo:
        packs = list_voice_packs(self.voices_dir)
        if not packs:
            raise TTSError("本地 voices 目录暂无可用语音包，请先在「应用设置 → 语音播报」导入 ONNX 语音包。")
        target_id = str(self.cfg.get_path("tts.local_pack", "") or "").strip()
        if target_id:
            for p in packs:
                if p.id == target_id:
                    return p
            raise TTSError(f"未找到配置的本地语音包「{target_id}」，请在设置中重新选择。")
        return packs[0]

    def synthesize(self, text: str, out_dir: Path) -> Path:
        cleaned = clean_text_for_tts(text)
        if not cleaned:
            raise TTSError("没有可朗读的文本内容")

        pack = self._pick_pack()
        out_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(f"{pack.id}|{cleaned}".encode("utf-8")).hexdigest()[:16]
        out_path = out_dir / f"onnx_{pack.id}_{digest}.wav"
        if out_path.exists() and out_path.stat().st_size > 0:
            return out_path

        if pack.command.strip():
            return self._run_command_pack(pack, cleaned, out_path)

        return self._run_sherpa_onnx(pack, cleaned, out_path)

    def _run_command_pack(self, pack: VoicePackInfo, text: str, out_path: Path) -> Path:
        model_p = str(pack.path / pack.model_file) if pack.model_file else ""
        cfg_p = str(pack.path / pack.config_file) if pack.config_file else ""
        tok_p = str(pack.path / pack.tokens_file) if pack.tokens_file else ""
        cmd = (
            pack.command.replace("{model}", model_p)
            .replace("{config}", cfg_p)
            .replace("{tokens}", tok_p)
            .replace("{out}", str(out_path))
            .replace("{text}", text)
        )
        proc = subprocess.run(
            cmd,
            input=text,
            text=True,
            encoding="utf-8",
            capture_output=True,
            shell=True,
            cwd=str(pack.path),
            timeout=90,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            raise TTSError(f"本地语音命令行合成失败: {err[:200]}")
        if not out_path.exists() or out_path.stat().st_size == 0:
            raise TTSError(f"本地语音命令未生成有效音频文件: {out_path.name}")
        return out_path

    def _run_sherpa_onnx(self, pack: VoicePackInfo, text: str, out_path: Path) -> Path:
        try:
            import sherpa_onnx  # type: ignore[import-not-found]
        except ImportError as e:
            raise TTSError(
                f"已加载语音包「{pack.name}」，但缺少本地推理引擎：请在语音包的 voice.json 中设置 command（如 Piper CLI），"
                "或安装可选依赖 sherpa-onnx。"
            ) from e

        model_path = pack.path / pack.model_file if pack.model_file else None
        if not model_path or not model_path.exists():
            raise TTSError(f"语音包「{pack.name}」缺少 .onnx 模型文件")

        tokens_path = pack.path / (pack.tokens_file or "tokens.txt")
        if not tokens_path.exists():
            raise TTSError(f"sherpa-onnx 需要语音包内包含 tokens.txt（或改用 voice.json command 配置）")

        vits_cfg = sherpa_onnx.OfflineTtsVitsModelConfig(
            model=str(model_path),
            tokens=str(tokens_path),
        )
        tts_cfg = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(vits=vits_cfg, num_threads=2),
        )
        tts = sherpa_onnx.OfflineTts(tts_cfg)
        audio = tts.generate(text, sid=0, speed=1.0)
        samples = audio.samples
        sr = int(audio.sample_rate)
        pcm = bytearray()
        for s in samples:
            val = max(-1.0, min(1.0, float(s)))
            pcm.extend(int(val * 32767).to_bytes(2, "little", signed=True))
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(bytes(pcm))
        return out_path
