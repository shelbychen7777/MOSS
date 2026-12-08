"""Gemini Embedding 封装（支持批量向量化、768 维 L2 归一化与代理/重试）。"""
from __future__ import annotations

import logging
import math
import time

from google import genai
from google.genai import types

from ..config import Config

log = logging.getLogger(__name__)


class EmbedError(RuntimeError):
    pass


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    return [v / norm for v in vec]


class GeminiEmbedder:
    def __init__(self, cfg: Config):
        if not cfg.api_key:
            env = cfg.get_path("llm.api_key_env", "GEMINI_API_KEY")
            raise EmbedError(f"未找到 Gemini API Key，请设置环境变量 {env}")
        self.model = cfg.get_path("knowledge.embedding_model", "gemini-embedding-001")
        self.dim = int(cfg.get_path("knowledge.embedding_dim", 768))
        self.batch_size = max(1, min(100, int(cfg.get_path("knowledge.batch_size", 64))))

        http = {"timeout": 120_000}
        if cfg.proxy:
            http["client_args"] = {"proxy": cfg.proxy}
            http["async_client_args"] = {"proxy": cfg.proxy}
        self.client = genai.Client(api_key=cfg.api_key, http_options=types.HttpOptions(**http))

    def _call_batch(self, texts: list[str], task_type: str, retries: int = 3) -> list[list[float]]:
        cleaned = [(t or "").strip()[:8000] or " " for t in texts]
        config = types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=self.dim,
        )
        last: Exception | None = None
        for attempt in range(retries):
            try:
                resp = self.client.models.embed_content(
                    model=self.model,
                    contents=cleaned,
                    config=config,
                )
                return [_normalize(list(e.values)) for e in (resp.embeddings or [])]
            except Exception as e:  # noqa: BLE001
                last = e
                code = getattr(e, "code", None)
                if isinstance(code, int) and 400 <= code < 500 and code != 429:
                    break
                if attempt == retries - 1:
                    break
                wait = 3 * (2 ** attempt)
                log.warning("Gemini Embedding 失败(%d/%d): %s；%ds 后重试", attempt + 1, retries, e, wait)
                time.sleep(wait)
        raise EmbedError(f"Gemini Embedding 失败: {last}")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            out.extend(self._call_batch(batch, "RETRIEVAL_DOCUMENT"))
        return out

    def embed_query(self, text: str) -> list[float]:
        vecs = self._call_batch([text], "RETRIEVAL_QUERY")
        if not vecs:
            raise EmbedError("Embedding 返回为空")
        return vecs[0]
