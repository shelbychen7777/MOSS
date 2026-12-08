"""按域名分流的 HTTP 客户端：国内域名直连，其余走代理。"""
from __future__ import annotations

import logging
from urllib.parse import urlparse

import httpx

from .config import Config

log = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36 MOSS/0.1"
)


class Net:
    def __init__(self, cfg: Config):
        timeout = cfg.get_path("network.timeout", 25)
        self.direct_domains: list[str] = [
            d.lower().lstrip(".") for d in cfg.get_path("network.direct_domains", []) or []
        ]
        common = dict(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": UA},
            trust_env=False,
        )
        self._direct = httpx.Client(**common)
        self._proxied = httpx.Client(proxy=cfg.proxy, **common) if cfg.proxy else self._direct

    def _client_for(self, url: str) -> httpx.Client:
        host = (urlparse(url).hostname or "").lower()
        for d in self.direct_domains:
            if host == d or host.endswith("." + d):
                return self._direct
        return self._proxied

    def get(self, url: str, **kw) -> httpx.Response:
        resp = self._client_for(url).get(url, **kw)
        resp.raise_for_status()
        return resp

    def close(self) -> None:
        self._direct.close()
        if self._proxied is not self._direct:
            self._proxied.close()
