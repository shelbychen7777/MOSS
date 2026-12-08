"""Windows 桌面与开始菜单快捷方式创建工具。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from ..config import IS_FROZEN, ROOT


def desktop_dir() -> Path:
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as k:
                val, _ = winreg.QueryValueEx(k, "Desktop")
                expanded = Path(os.path.expandvars(str(val)))
                if expanded.exists():
                    return expanded
        except OSError:
            pass
    return Path.home() / "Desktop"


def start_menu_programs_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def default_launch_target() -> tuple[Path, Path | None]:
    if IS_FROZEN:
        exe = Path(sys.executable).resolve()
        return exe, exe
    dist_exe = ROOT / "dist" / "MOSS" / "MOSS.exe"
    if dist_exe.exists():
        return dist_exe, dist_exe
    bat = ROOT / "start_moss.bat"
    ico = ROOT / "skins" / "moss_ai" / "icon.ico"
    return bat, (ico if ico.exists() else None)


def create_shortcut(
    lnk_path: str | Path,
    target: str | Path,
    *,
    workdir: str | Path | None = None,
    arguments: str = "",
    icon: str | Path | None = None,
    description: str = "MOSS - AI 科技情报员",
) -> Path:
    lnk = Path(lnk_path).resolve()
    lnk.parent.mkdir(parents=True, exist_ok=True)
    tgt = Path(target).resolve()
    wd = Path(workdir).resolve() if workdir else tgt.parent

    def _ps(s: str) -> str:
        return s.replace("'", "''")

    lines = [
        "$ws = New-Object -ComObject WScript.Shell",
        f"$sc = $ws.CreateShortcut('{_ps(str(lnk))}')",
        f"$sc.TargetPath = '{_ps(str(tgt))}'",
        f"$sc.WorkingDirectory = '{_ps(str(wd))}'",
        f"$sc.Description = '{_ps(description)}'",
    ]
    if arguments:
        lines.append(f"$sc.Arguments = '{_ps(arguments)}'")
    if icon and Path(icon).exists():
        lines.append(f"$sc.IconLocation = '{_ps(str(Path(icon).resolve()))},0'")
    lines.append("$sc.Save()")

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "; ".join(lines)],
        check=True,
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    return lnk


def create_desktop_shortcut(target: Path | None = None, icon: Path | None = None) -> Path:
    tgt, def_ico = default_launch_target()
    tgt = target or tgt
    ico = icon or def_ico
    return create_shortcut(desktop_dir() / "MOSS.lnk", tgt, icon=ico)


def create_start_menu_shortcut(target: Path | None = None, icon: Path | None = None) -> Path:
    tgt, def_ico = default_launch_target()
    tgt = target or tgt
    ico = icon or def_ico
    return create_shortcut(start_menu_programs_dir() / "MOSS" / "MOSS.lnk", tgt, icon=ico)
