"""调用 Inno Setup 6 (ISCC.exe) 构建标准 Windows 安装包 dist\\MOSS-Setup-<version>.exe。"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from moss import __version__

ROOT = Path(__file__).resolve().parent


def find_iscc() -> Path:
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError("未找到 Inno Setup 6 (ISCC.exe)，请先安装 JRSoftware.InnoSetup")


def main() -> int:
    dist_exe = ROOT / "dist" / "MOSS" / "MOSS.exe"
    if not dist_exe.exists():
        raise FileNotFoundError(f"请先运行 build_exe.py 生成 {dist_exe}")

    iscc = find_iscc()
    iss = ROOT / "installer" / "MOSS.iss"
    cmd = [str(iscc), f"/DMyAppVersion={__version__}"]
    zh_isl = iscc.parent / "Languages" / "ChineseSimplified.isl"
    if zh_isl.exists():
        cmd.append("/DHasChinese")
    cmd.append(str(iss))

    print("运行:", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)
    out = ROOT / "dist" / f"MOSS-Setup-{__version__}.exe"
    size_mb = out.stat().st_size / (1024 * 1024)
    print(f"\n✅ 安装包生成完成：{out}（{size_mb:.1f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
