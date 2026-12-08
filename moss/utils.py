"""通用工具。"""
from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

_FALLBACK_BROWSERS = [
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
]


def _default_browser_command() -> str | None:
    """读取 http 协议的默认浏览器命令行（比 .html 文件关联更可靠）。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice") as k:
            prog_id = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog_id}\shell\open\command") as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def _normalize_browser_target(target: str | Path) -> str:
    s = str(target).strip()
    if s.lower().startswith(("http://", "https://")):
        return s
    return str(Path(s).resolve())


def open_in_browser(path: str | Path) -> bool:
    """用浏览器打开网页 URL 或本地 HTML。依次尝试：默认浏览器 → 文件关联 → 常见浏览器。"""
    arg = _normalize_browser_target(path)
    cmd = _default_browser_command()
    if cmd:
        try:
            if "%1" in cmd:
                cmd = cmd.replace('"%1"', f'"{arg}"').replace("%1", f'"{arg}"')
            else:
                cmd = f'{cmd} "{arg}"'
            subprocess.Popen(cmd, shell=False)
            return True
        except OSError as e:
            log.debug("默认浏览器启动失败: %s", e)
    try:
        os.startfile(arg)  # type: ignore[attr-defined]
        return True
    except OSError:
        pass
    for b in _FALLBACK_BROWSERS:
        exe = os.path.expandvars(b)
        if os.path.exists(exe):
            subprocess.Popen([exe, arg])
            return True
    log.warning("找不到可用浏览器，请手动打开：%s", arg)
    return False


def open_folder(path: str | Path) -> None:
    """在资源管理器中打开文件夹。"""
    target = Path(path).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        subprocess.Popen(["explorer", str(target)])
    else:
        os.startfile(target)  # type: ignore[attr-defined]


def open_file(path: str | Path) -> bool:
    """打开本地文件（.md/.txt 无关联时回退记事本）。"""
    target = Path(path).resolve()
    if not target.exists():
        return False
    try:
        os.startfile(str(target))  # type: ignore[attr-defined]
        return True
    except OSError:
        if os.name == "nt" and target.suffix.lower() in {".md", ".txt", ".json", ".yaml", ".yml", ".log"}:
            subprocess.Popen(["notepad.exe", str(target)])
            return True
        log.warning("无法打开文件：%s", target)
        return False

