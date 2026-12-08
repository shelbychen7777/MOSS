"""CLI: python -m moss.knowledge {stats | index-reports | import <path> | search <query>}"""
from __future__ import annotations

import argparse
import logging
import sys

from ..config import load_config
from .chroma_store import KnowledgeStore
from .importer import import_path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "google_genai", "chromadb"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    ap = argparse.ArgumentParser(description="MOSS 本地知识库工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("stats", help="查看向量库各集合统计")
    sub.add_parser("index-reports", help="把 data/reports/ 下已有日报全部写入向量库")

    p_imp = sub.add_parser("import", help="导入历史文件或文件夹（MD/HTML/TXT/PDF）")
    p_imp.add_argument("path", help="文件或目录路径")

    p_sea = sub.add_parser("search", help="语义检索历史资讯与报告")
    p_sea.add_argument("query", help="查询关键词或问题")
    p_sea.add_argument("--from", dest="date_from", help="起始日期 YYYY-MM-DD")
    p_sea.add_argument("--to", dest="date_to", help="结束日期 YYYY-MM-DD")
    p_sea.add_argument("--section", help="板块过滤（model/product/opensource/paper/industry/imported）")
    p_sea.add_argument("--source", help="来源过滤")
    p_sea.add_argument("-k", type=int, default=6, help="返回条数")

    args = ap.parse_args()
    cfg = load_config()
    store = KnowledgeStore(cfg)

    if args.cmd == "stats":
        s = store.stats()
        print(
            f"📊 知识库统计：\n"
            f"  - 资讯条目 (news): {s['news']}\n"
            f"  - 报告与导入段落 (reports): {s['reports']}\n"
            f"  - 长期记忆 (memories): {s['memories']}\n"
            f"  - 已导入文件数: {s['imported_files']}"
        )
        return 0

    if args.cmd == "index-reports":
        res = store.index_existing_reports(progress=lambda m: print(f"🤖 {m}"))
        print(f"✅ 完成：处理 {res['files']} 份日报，写入 {res['news']} 条资讯、{res['reports']} 个报告段落。")
        return 0

    if args.cmd == "import":
        res = import_path(store, args.path, cfg=cfg, progress=lambda m: print(f"📄 {m}"))
        print(
            f"✅ 导入完成：扫描 {res.files_scanned} 个文件，"
            f"成功 {res.files_imported} 个，跳过空白 {res.files_skipped} 个，写入 {res.chunks_added} 个文本块。"
        )
        for err in res.errors:
            print(f"  ⚠️ {err}")
        return 0

    if args.cmd == "search":
        hits = store.search(
            args.query,
            top_k=args.k,
            date_from=args.date_from,
            date_to=args.date_to,
            section=args.section,
            source=args.source,
        )
        if not hits:
            print("没有找到相关记录。")
            return 0
        for idx, h in enumerate(hits, start=1):
            m = h["metadata"]
            head = " ".join(x for x in (f"[{m.get('date') or '?'}]", m.get("source"), m.get("title")) if x)
            snippet = h["text"].replace("\n", " ")[:180]
            print(f"{idx}. ({h['score']:.3f} · {h['collection']}) {head}\n   {snippet}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
