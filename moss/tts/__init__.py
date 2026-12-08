"""Pluggable Text-to-Speech package for MOSS."""
from .base import BaseTTSEngine, TTSError, VoicePackInfo, build_digest_speech_text, clean_text_for_tts
from .edge_engine import EDGE_RATES, EDGE_VOICES, EdgeTTSEngine
from .factory import create_tts_engine
from .http_engine import HttpTTSEngine
from .local_onnx_engine import VOICES_DIR, LocalOnnxTTSEngine, import_voice_pack, list_voice_packs
from .player import AudioPlayer

__all__ = [
    "AudioPlayer",
    "BaseTTSEngine",
    "EDGE_RATES",
    "EDGE_VOICES",
    "EdgeTTSEngine",
    "HttpTTSEngine",
    "LocalOnnxTTSEngine",
    "TTSError",
    "VOICES_DIR",
    "VoicePackInfo",
    "build_digest_speech_text",
    "clean_text_for_tts",
    "create_tts_engine",
    "import_voice_pack",
    "list_voice_packs",
]
