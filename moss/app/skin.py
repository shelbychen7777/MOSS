"""皮肤包加载器：支持从 skins/<name>/ 加载多动作 PNG 序列帧。"""
from __future__ import annotations

import json
import logging
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QTransform

from ..config import ROOT
from .theme import _safe_extract_zip, _slugify_id

log = logging.getLogger(__name__)

SKINS_DIR = ROOT / "skins"
BUILTIN_SKINS = ("default", "moss_ai")
_ACTION_DEFAULTS: dict[str, int] = {
    "idle": 3,
    "walk": 6,
    "sleep": 2,
    "work": 4,
    "done": 4,
    "error": 3,
    "drag": 5,
    "talk": 5,
}
_SKIN_IMAGE_EXTS = {".png", ".webp", ".jpg", ".jpeg"}


@dataclass
class ActionClip:
    name: str
    frames: list[QPixmap]
    frames_left: list[QPixmap]
    fps: int = 4
    loop: bool = True


@dataclass
class Skin:
    id: str
    name: str
    size: tuple[int, int]
    anchor: tuple[int, int]
    actions: dict[str, ActionClip]
    icon: QPixmap

    def get_action(self, name: str) -> ActionClip:
        if name in self.actions and self.actions[name].frames:
            return self.actions[name]
        if "idle" in self.actions and self.actions["idle"].frames:
            return self.actions["idle"]
        return next(iter(self.actions.values()))


def list_skins(skins_dir: Path | None = None) -> list[tuple[str, str]]:
    """返回 [(skin_id, display_name), ...]。"""
    base = Path(skins_dir) if skins_dir is not None else SKINS_DIR
    if not base.exists():
        return []
    out: list[tuple[str, str]] = []
    for p in sorted(base.iterdir()):
        manifest = p / "skin.json"
        if not p.is_dir() or not manifest.exists():
            continue
        try:
            meta = json.loads(manifest.read_text(encoding="utf-8"))
            out.append((p.name, str(meta.get("name") or p.name)))
        except Exception as e:  # noqa: BLE001
            log.warning("读取皮肤配置失败 %s: %s", manifest, e)
    return out


def _load_frames(folder: Path, logical_size: tuple[int, int]) -> list[QPixmap]:
    if not folder.exists():
        return []
    files = sorted(
        [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in {".png", ".webp"}]
    )
    w, h = logical_size
    # 以 2x 物理像素加载并设置 devicePixelRatio=2.0，在高分屏下保持锐利
    px_w, px_h = max(16, int(round(w * 2))), max(16, int(round(h * 2)))
    frames: list[QPixmap] = []
    for f in files:
        pm = QPixmap(str(f))
        if pm.isNull():
            continue
        scaled = pm.scaled(px_w, px_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        scaled.setDevicePixelRatio(2.0)
        frames.append(scaled)
    return frames


def load_skin(skin_id: str = "default", scale: float = 1.0, *, skins_dir: Path | None = None) -> Skin:
    base = Path(skins_dir) if skins_dir is not None else SKINS_DIR
    skin_dir = base / skin_id
    manifest_path = skin_dir / "skin.json"
    if not manifest_path.exists():
        if skin_id != "default" and (base / "default" / "skin.json").exists():
            log.warning("皮肤 %s 不存在，回退到 default", skin_id)
            skin_id = "default"
            skin_dir = base / "default"
            manifest_path = skin_dir / "skin.json"
        else:
            raise FileNotFoundError(f"未找到皮肤包: {manifest_path}")

    meta = json.loads(manifest_path.read_text(encoding="utf-8"))
    base_w, base_h = meta.get("size", [140, 140])
    scale = max(0.4, min(3.0, float(scale)))
    logical_size = (max(32, int(round(base_w * scale))), max(32, int(round(base_h * scale))))
    ax, ay = meta.get("anchor", [base_w // 2, base_h])
    anchor = (int(round(ax * scale)), int(round(ay * scale)))

    actions: dict[str, ActionClip] = {}
    flip_tx = QTransform().scale(-1, 1)
    for act_name, spec in (meta.get("actions") or {}).items():
        rel_dir = spec.get("dir", act_name)
        frames = _load_frames(skin_dir / rel_dir, logical_size)
        if not frames:
            continue
        left_dir = spec.get("dir_left")
        if left_dir and (skin_dir / left_dir).exists():
            frames_left = _load_frames(skin_dir / left_dir, logical_size)
        elif spec.get("flip_left", True):
            frames_left = []
            for f in frames:
                mirrored = f.transformed(flip_tx, Qt.SmoothTransformation)
                mirrored.setDevicePixelRatio(f.devicePixelRatio())
                frames_left.append(mirrored)
        else:
            frames_left = list(frames)

        actions[act_name] = ActionClip(
            name=act_name,
            frames=frames,
            frames_left=frames_left,
            fps=max(1, int(spec.get("fps", 4))),
            loop=bool(spec.get("loop", True)),
        )

    if not actions:
        raise ValueError(f"皮肤包 {skin_id} 没有任何有效动作帧")

    icon_path = skin_dir / "icon.png"
    icon = QPixmap(str(icon_path)) if icon_path.exists() else QPixmap()
    if icon.isNull():
        first_clip = actions.get("idle") or next(iter(actions.values()))
        icon = first_clip.frames[0]

    return Skin(
        id=skin_id,
        name=str(meta.get("name") or skin_id),
        size=logical_size,
        anchor=anchor,
        actions=actions,
        icon=icon,
    )


def _save_as_png_or_copy(src: Path, dst_dir: Path, stem: str | None = None) -> Path:
    """Copy PNG/WEBP directly, or convert JPG/JPEG to PNG so sequence frame loader supports it."""
    suf = src.suffix.lower()
    out_stem = stem or src.stem
    if suf in {".png", ".webp"}:
        dst = dst_dir / f"{out_stem}{suf}"
        shutil.copy2(src, dst)
        return dst
    from PIL import Image

    dst = dst_dir / f"{out_stem}.png"
    with Image.open(src) as im:
        im.convert("RGBA").save(dst, format="PNG")
    return dst


def _build_icon_from_frame(frame_path: Path, out_icon: Path) -> None:
    from PIL import Image

    with Image.open(frame_path) as im:
        rgba = im.convert("RGBA")
        rgba.thumbnail((224, 224), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        ox = (256 - rgba.width) // 2
        oy = (256 - rgba.height) // 2
        canvas.paste(rgba, (ox, oy), rgba)
        canvas.save(out_icon, format="PNG")


def import_skin_pack(
    src_path: str | Path,
    *,
    name: str = "",
    skins_dir: Path | None = None,
) -> tuple[str, str]:
    """Import a single image, skin directory, or .zip skin pack into skins/<skin_id>/."""
    src = Path(src_path)
    if not src.exists():
        raise FileNotFoundError(f"皮肤素材不存在: {src}")

    dest_root = Path(skins_dir) if skins_dir is not None else SKINS_DIR
    dest_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tmp_dir = Path(td)
        src_folder: Path | None = None
        single_image: Path | None = None
        meta: dict = {}

        if src.is_file() and src.suffix.lower() in _SKIN_IMAGE_EXTS:
            single_image = src
            raw_id = src.stem
        elif src.is_file() and src.suffix.lower() == ".zip":
            src_folder = _safe_extract_zip(src, tmp_dir / "unzipped")
            raw_id = src.stem
        elif src.is_dir():
            src_folder = src
            raw_id = src.name
        else:
            raise ValueError("仅支持上传角色图片 (.png/.webp/.jpg)、皮肤文件夹或 .zip 皮肤包")

        if src_folder is not None:
            manifest_src = src_folder / "skin.json"
            if manifest_src.is_file():
                try:
                    parsed = json.loads(manifest_src.read_text(encoding="utf-8"))
                except Exception as e:  # noqa: BLE001
                    raise ValueError(f"skin.json 解析失败: {e}") from e
                if not isinstance(parsed, dict):
                    raise ValueError("skin.json 必须是 JSON 对象")
                meta = parsed

        display_name = (name or str(meta.get("name") or "") or raw_id).strip()
        slug = _slugify_id(str(meta.get("id") or raw_id), fallback="custom_skin")
        if slug in BUILTIN_SKINS:
            slug = f"custom_{slug}"
        candidate = slug
        idx = 2
        while (dest_root / candidate).exists():
            candidate = f"{slug}_{idx}"
            idx += 1

        final_dir = dest_root / candidate
        final_dir.mkdir(parents=True, exist_ok=True)
        try:
            first_frame: Path | None = None
            if single_image is not None:
                idle_dir = final_dir / "idle"
                idle_dir.mkdir(parents=True, exist_ok=True)
                first_frame = _save_as_png_or_copy(single_image, idle_dir, stem="01")
                out_meta = {
                    "name": display_name,
                    "author": "Custom",
                    "size": [140, 140],
                    "anchor": [70, 128],
                    "actions": {
                        "idle": {"dir": "idle", "fps": 3, "loop": True, "flip_left": True},
                    },
                }
                (final_dir / "skin.json").write_text(
                    json.dumps(out_meta, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                _build_icon_from_frame(first_frame, final_dir / "icon.png")
            else:
                assert src_folder is not None
                if meta:
                    shutil.copytree(src_folder, final_dir, dirs_exist_ok=True)
                    if name.strip():
                        meta["name"] = display_name
                    (final_dir / "skin.json").write_text(
                        json.dumps(meta, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    if not (final_dir / "icon.png").is_file():
                        # Try finding first action frame for icon.png
                        for spec in (meta.get("actions") or {}).values():
                            rel = final_dir / str(spec.get("dir", ""))
                            if rel.is_dir():
                                imgs = sorted(
                                    f for f in rel.iterdir()
                                    if f.is_file() and f.suffix.lower() in {".png", ".webp"}
                                )
                                if imgs:
                                    first_frame = imgs[0]
                                    break
                        if first_frame is not None:
                            _build_icon_from_frame(first_frame, final_dir / "icon.png")
                else:
                    # Auto-build manifest from action subfolders or root-level images
                    actions_meta: dict[str, dict] = {}
                    for act_name, fps in _ACTION_DEFAULTS.items():
                        act_src = src_folder / act_name
                        if not act_src.is_dir():
                            continue
                        imgs = sorted(
                            f for f in act_src.iterdir()
                            if f.is_file() and f.suffix.lower() in _SKIN_IMAGE_EXTS
                        )
                        if not imgs:
                            continue
                        act_dst = final_dir / act_name
                        act_dst.mkdir(parents=True, exist_ok=True)
                        for im_file in imgs:
                            saved = _save_as_png_or_copy(im_file, act_dst)
                            if first_frame is None:
                                first_frame = saved
                        actions_meta[act_name] = {
                            "dir": act_name,
                            "fps": fps,
                            "loop": True,
                            "flip_left": True,
                        }

                    if not actions_meta:
                        root_imgs = sorted(
                            f for f in src_folder.iterdir()
                            if f.is_file() and f.suffix.lower() in _SKIN_IMAGE_EXTS and f.stem.lower() != "icon"
                        )
                        if not root_imgs:
                            raise ValueError("所选目录或压缩包内未找到 skin.json 或有效 PNG/WEBP/JPG 角色帧图")
                        idle_dir = final_dir / "idle"
                        idle_dir.mkdir(parents=True, exist_ok=True)
                        for i, im_file in enumerate(root_imgs, start=1):
                            saved = _save_as_png_or_copy(im_file, idle_dir, stem=f"{i:02d}")
                            if first_frame is None:
                                first_frame = saved
                        actions_meta["idle"] = {
                            "dir": "idle",
                            "fps": 3,
                            "loop": True,
                            "flip_left": True,
                        }

                    out_meta = {
                        "name": display_name,
                        "author": "Custom",
                        "size": [140, 140],
                        "anchor": [70, 128],
                        "actions": actions_meta,
                    }
                    (final_dir / "skin.json").write_text(
                        json.dumps(out_meta, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    icon_src = src_folder / "icon.png"
                    if icon_src.is_file():
                        shutil.copy2(icon_src, final_dir / "icon.png")
                    elif first_frame is not None:
                        _build_icon_from_frame(first_frame, final_dir / "icon.png")

            loaded = load_skin(candidate, 1.0, skins_dir=dest_root)
            return candidate, loaded.name
        except Exception:
            shutil.rmtree(final_dir, ignore_errors=True)
            raise


def delete_custom_skin(skin_id: str, skins_dir: Path | None = None) -> bool:
    """Delete a user-installed custom skin directory; built-in skins cannot be removed."""
    sid = str(skin_id or "").strip()
    if not sid or sid in BUILTIN_SKINS or "/" in sid or "\\" in sid or ".." in sid:
        return False
    base = Path(skins_dir) if skins_dir is not None else SKINS_DIR
    target = (base / sid).resolve()
    if not target.is_dir() or not target.is_relative_to(base.resolve()):
        return False
    shutil.rmtree(target)
    return True
