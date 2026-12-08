"""把 digest 数据渲染成 Markdown 与 HTML。"""
from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from ..config import BUNDLE_DIR, Config

_TPL_DIR = Path(__file__).parent / "templates"
if not _TPL_DIR.exists():
    _TPL_DIR = BUNDLE_DIR / "moss" / "digest" / "templates"

_env = Environment(
    loader=FileSystemLoader(_TPL_DIR),
    autoescape=False,
    trim_blocks=False,
    keep_trailing_newline=True,
)
_html_env = Environment(
    loader=FileSystemLoader(_TPL_DIR),
    autoescape=True,
)


def render(digest: dict, cfg: Config) -> tuple[str, str]:
    ctx = {
        "d": digest,
        "name": cfg.get_path("persona.name", "MOSS"),
        "user": cfg.get_path("persona.user_title", "B0SS"),
    }
    md = _env.get_template("report.md.j2").render(**ctx)
    html = _html_env.get_template("report.html.j2").render(**ctx)
    return md, html
