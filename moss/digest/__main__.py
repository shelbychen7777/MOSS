"""CLI: python -m moss.digest [--force] [--date YYYY-MM-DD] [--open]"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from ..utils import open_in_browser
from .pipeline import run_daily


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 MOSS 的 AI 科技日报")
    ap.add_argument("--force", action="store_true", help="即使当天报告已存在也重新生成")
    ap.add_argument("--date", type=date.fromisoformat, help="报告日期（默认今天）")
    ap.add_argument("--open", action="store_true", help="生成后用浏览器打开 HTML")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    res = run_daily(force=args.force, day=args.date, progress=lambda s: print(f"🤖 {s}"))
    if res.skipped:
        print(f"今日报告已存在（使用 --force 重新生成）：{res.md_path}")
    else:
        print(f"✅ 报告已生成：\n  {res.md_path}\n  {res.html_path}")
        if res.error:
            print(f"⚠️ {res.error}")
    if args.open:
        open_in_browser(res.html_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
