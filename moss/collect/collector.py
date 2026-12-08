"""并发调度所有信息源，返回去重后的条目与各源状态。"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Callable

from ..config import Config
from ..net import Net
from .models import Item
from .sources import REGISTRY, _fetch_one_feed

log = logging.getLogger(__name__)


def collect(cfg: Config, since: datetime | None = None) -> tuple[list[Item], list[dict]]:
    """返回 (items, source_status)。source_status: [{name, ok, count, error, seconds}]"""
    if since is None:
        since = datetime.now(timezone.utc) - timedelta(hours=cfg.get_path("digest.lookback_hours", 30))

    net = Net(cfg)
    tasks: list[tuple[str, Callable[[], list[Item]]]] = []
    for key, conf in (cfg.get("sources") or {}).items():
        if not conf or not conf.get("enabled", True):
            continue
        if key == "rss":  # 每个 feed 独立任务
            for f in conf.get("feeds", []):
                if not f.get("enabled", True):
                    continue
                tasks.append((f["name"], lambda f=f, conf=conf: _fetch_one_feed(
                    net, f["name"], f["url"], since, conf.get("max_per_feed", 25))))
        elif key in REGISTRY:
            tasks.append((key, lambda fn=REGISTRY[key], conf=conf: fn(net, conf, since)))
        else:
            log.warning("未知信息源: %s", key)

    items: list[Item] = []
    status: list[dict] = []

    def run(name: str, fn: Callable[[], list[Item]]):
        t0 = time.perf_counter()
        try:
            res = fn()
            return name, res, None, time.perf_counter() - t0
        except Exception as e:  # noqa: BLE001 单源失败不影响整体
            return name, [], f"{type(e).__name__}: {e}", time.perf_counter() - t0

    try:
        with ThreadPoolExecutor(max_workers=10) as pool:
            futs = [pool.submit(run, n, f) for n, f in tasks]
            for fut in as_completed(futs):
                name, res, err, secs = fut.result()
                status.append({"name": name, "ok": err is None, "count": len(res),
                               "error": err, "seconds": round(secs, 1)})
                if err:
                    log.warning("[%s] 失败: %s", name, err)
                else:
                    log.info("[%s] %d 条 (%.1fs)", name, len(res), secs)
                items += res
    finally:
        net.close()

    # 按 id(URL 哈希) 去重
    seen: dict[str, Item] = {}
    for it in items:
        if it.title and it.url and it.id not in seen:
            seen[it.id] = it
    status.sort(key=lambda s: s["name"])
    return list(seen.values()), status
