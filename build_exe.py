"""打包 MOSS 为独立 Windows 桌面应用（输出到 dist\\MOSS\\MOSS.exe）。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from moss import __version__

ROOT = Path(__file__).resolve().parent


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    path_entries = env.get("PATH", "").split(os.pathsep)
    filtered = [
        p for p in path_entries
        if not any(tok in p.lower() for tok in ("anaconda", "miniconda", "conda"))
    ]
    env["PATH"] = os.pathsep.join(filtered)
    return env


def main() -> int:
    dist_app = ROOT / "dist" / "MOSS"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "MOSS.spec"]
    print("运行:", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, env=_clean_env(), check=True)

    # 在 MOSS.exe 同级目录放置可编辑的 config.yaml（确保不引用未随包发布的自定义主题）、文档与皮肤包目录
    cfg_data = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    ui_cfg = cfg_data.get("ui")
    if isinstance(ui_cfg, dict) and str(ui_cfg.get("theme") or "cosmos").lower() not in ("cosmos", "light"):
        ui_cfg["theme"] = "cosmos"
    (dist_app / "config.yaml").write_text(
        yaml.safe_dump(cfg_data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    guide_src = ROOT / "docs" / "APPEARANCE_GUIDE.md"
    if guide_src.is_file():
        guide_dst_dir = dist_app / "docs"
        guide_dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(guide_src, guide_dst_dir / "APPEARANCE_GUIDE.md")

    skins_dst = dist_app / "skins"
    if skins_dst.exists():
        shutil.rmtree(skins_dst)
    skins_dst.mkdir(parents=True, exist_ok=True)
    for skin_name in ("default", "moss_ai"):
        src = ROOT / "skins" / skin_name
        if src.exists():
            shutil.copytree(src, skins_dst / skin_name)

    voices_dir = dist_app / "voices"
    voices_dir.mkdir(parents=True, exist_ok=True)
    (voices_dir / "README.txt").write_text(
        "MOSS 本地 ONNX 语音包目录\n"
        "========================\n"
        "默认安装包未内置本地大模型权重以控制体积。\n"
        "如需离线语音合成，可在「应用设置 -> 语音播报」中导入本地语音包目录或 ZIP 压缩包，\n"
        "或手动将包含 *.onnx 模型文件及 voice.json 配置的文件夹放置于此目录。\n",
        encoding="utf-8",
    )

    total_mb = sum(f.stat().st_size for f in dist_app.rglob("*") if f.is_file()) / (1024 * 1024)
    print(f"\n✅ v{__version__} 打包完成：{dist_app / 'MOSS.exe'}（总大小 {total_mb:.1f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
