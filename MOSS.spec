# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

chroma_datas, chroma_bins, chroma_hidden = collect_all("chromadb")
cert_datas = collect_data_files("certifi")
genai_hidden = collect_submodules("google.genai")
openai_hidden = collect_submodules("openai")
edge_datas = collect_data_files("edge_tts")
edge_hidden = collect_submodules("edge_tts") + collect_submodules("aiohttp")

datas = [
    ("moss/digest/templates", "moss/digest/templates"),
    ("docs/APPEARANCE_GUIDE.md", "docs"),
    ("config.yaml", "."),
    *chroma_datas,
    *cert_datas,
    *edge_datas,
]

hiddenimports = [
    *chroma_hidden,
    *genai_hidden,
    *openai_hidden,
    *edge_hidden,
    "sqlite3",
    "pydantic",
    "feedparser",
    "bs4",
    "pypdf",
    "PIL",
    "yaml",
    "jinja2",
    "moss.llm",
    "moss.llm.base",
    "moss.llm.factory",
    "moss.llm.gemini_provider",
    "moss.llm.openai_compat",
    "moss.tts",
    "moss.tts.base",
    "moss.tts.factory",
    "moss.tts.edge_engine",
    "moss.tts.http_engine",
    "moss.tts.local_onnx_engine",
    "moss.tts.player",
    "moss.digest.periodic",
    "moss.digest.bookmarks",
    "moss.agent.reader",
    "moss.app.snipper",
    "moss.app.hotkey",
    "moss.app.companion",
    "moss.app.article_viewer",
    "moss.app.icons",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebChannel",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=chroma_bins,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pytest", "IPython"],
    noarchive=False,
)

# 防止从 Anaconda/系统桩目录带入不兼容的 icuuc/api-ms-win/ucrtbase DLL
a.binaries = [
    b for b in a.binaries
    if not any(tag in str(b[1]).lower() for tag in ("anaconda", "miniconda"))
    and not b[0].lower().startswith(("api-ms-win-", "icuuc", "icudt"))
    and b[0].lower() != "ucrtbase.dll"
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MOSS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="skins/moss_ai/icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MOSS",
)
