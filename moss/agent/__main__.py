"""CLI: python -m moss.agent [--once "问题"] [--no-save] [--consolidate]"""
from __future__ import annotations

import argparse
import logging
import sys

from ..config import load_config
from .chat_agent import MossAgent


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")

    ap = argparse.ArgumentParser(description="在终端与 MOSS 对话")
    ap.add_argument("--once", help="单次提问并退出")
    ap.add_argument("--no-save", action="store_true", help="不写入聊天记录与长期记忆")
    ap.add_argument("--consolidate", action="store_true", help="单次提问后立刻提炼记忆（默认仅交互模式退出时提炼）")
    args = ap.parse_args()

    cfg = load_config()
    agent = MossAgent(cfg)
    persist = not args.no_save

    if args.once:
        reply = agent.chat(args.once, progress=lambda s: print(f"  [{s}]"), persist=persist)
        print(f"🤖 MOSS：{reply.text}")
        if reply.tools_used:
            print(f"   (使用工具: {', '.join(reply.tools_used)})")
        if reply.sources:
            print("   参考来源：")
            for s in reply.sources[:4]:
                print(f"   - {s.get('title')}: {s.get('url')}")
        if persist and args.consolidate:
            res = agent.end_session()
            print(f"   (记忆整理: {res})")
        return 0

    print("🤖 MOSS 已上线！输入内容与 MOSS 对话；输入 /mem 查看记忆，/quit 退出并整理记忆。")
    while True:
        try:
            user_in = input("\nB0SS> ").strip()
        except (EOFError, KeyboardInterrupt):
            user_in = "/quit"
        if not user_in:
            continue
        if user_in in ("/quit", "/exit", "quit", "exit"):
            if persist:
                res = agent.end_session()
                print(f"🧠 已整理本次记忆：新增 {res['added']} 条，更新 {res['updated']} 条，人设微调={res['evolved']}")
            break
        if user_in == "/mem":
            mems = agent.memory.list_all()
            if not mems:
                print("（暂无长期记忆）")
            for m in mems:
                print(f"- [{m['metadata'].get('kind')}] {m['text']}")
            continue

        reply = agent.chat(user_in, progress=lambda s: print(f"  [{s}]"), persist=persist)
        print(f"\nMOSS> {reply.text}")
        if reply.sources:
            for s in reply.sources[:3]:
                print(f"   🔗 {s.get('title')}: {s.get('url')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
