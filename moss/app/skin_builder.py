"""皮肤制作器：把一组纯色背景（如 #FF00FF）的静态动作原图自动抠图、对齐、加微动效并打包为皮肤。

用法：python -m moss.app.skin_builder assets/moss_ai_raw moss_ai --name "MOSS · AI 3D 皮肤"
"""
from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .skin import SKINS_DIR

CANVAS = 280
LOGICAL_SIZE = [140, 140]

ACTION_SPECS: dict[str, dict] = {
    "idle": {"fps": 3, "loop": True, "flip_left": True},
    "walk": {"fps": 6, "loop": True, "flip_left": True},
    "sleep": {"fps": 2, "loop": True, "flip_left": True},
    "work": {"fps": 4, "loop": True, "flip_left": True},
    "done": {"fps": 4, "loop": True, "flip_left": True},
    "error": {"fps": 3, "loop": True, "flip_left": True},
    "drag": {"fps": 5, "loop": True, "flip_left": True},
    "talk": {"fps": 5, "loop": True, "flip_left": True},
}


def remove_chroma_bg(img: Image.Image, *, tol: float = 98.0, feather: float = 42.0) -> Image.Image:
    """基于边缘连通域洪泛 + 抗锯齿羽化 + 品红溢色抑制的抠图。"""
    rgba = img.convert("RGBA")
    arr = np.array(rgba, dtype=np.float32)
    h, w = arr.shape[:2]
    rgb = arr[..., :3]

    # 从四角采样背景基准色（对 #FF00FF 及轻微压缩偏差自适应）
    corners = np.array([
        rgb[2, 2], rgb[2, w - 3], rgb[h - 3, 2], rgb[h - 3, w - 3],
        rgb[0, w // 2], rgb[h - 1, w // 2],
    ], dtype=np.float32)
    bg = np.median(corners, axis=0)

    dist = np.linalg.norm(rgb - bg, axis=2)
    # 边缘洪泛确定背景连通区域，防止误伤主体内部
    candidate = dist < (tol + feather)
    visited = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()

    for x in range(w):
        for y in (0, h - 1):
            if candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))

    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and candidate[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    alpha = arr[..., 3].copy()
    # 纯背景设为全透明
    hard_bg = visited & (dist <= tol)
    alpha[hard_bg] = 0.0

    # 边界过渡像素做软羽化 + 品红溢色消除
    soft_edge = visited & (dist > tol) & (dist < tol + feather)
    factor = np.clip((dist[soft_edge] - tol) / max(1.0, feather), 0.0, 1.0)
    alpha[soft_edge] = np.minimum(alpha[soft_edge], (factor ** 1.35) * 255.0)

    # 抑制残留品红边缘（向内扩展 2px 邻域，消除边缘泛粉）
    r = arr[..., 0]
    g = arr[..., 1]
    b = arr[..., 2]
    magenta_excess = np.maximum(0.0, np.minimum(r, b) - g)
    near_bg = visited | (alpha < 252)
    # 若像素本身就是明显的品红反光边缘，直接压低 R/B 溢色
    mask_m = near_bg & (alpha > 0) & (magenta_excess > 8.0)
    if np.any(mask_m):
        cap = g[mask_m] + 6.0
        r[mask_m] = np.minimum(r[mask_m], cap)
        b[mask_m] = np.minimum(b[mask_m], cap + 8.0)
        arr[..., 0] = r
        arr[..., 2] = b

    arr[..., 3] = np.clip(alpha, 0.0, 255.0)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def normalize_sprite(
    cutout: Image.Image,
    *,
    target_h: int = 212,
    max_w: int = 232,
    baseline_y: int = 248,
    add_shadow: bool = True,
) -> Image.Image:
    """裁剪白边并等比缩放对齐到 280x280 画布底部基线。"""
    alpha = cutout.getchannel("A")
    bbox = alpha.point(lambda p: 255 if p > 18 else 0).getbbox()
    if not bbox:
        return Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    cropped = cutout.crop(bbox)
    cw, ch = cropped.size
    scale = min(target_h / max(1, ch), max_w / max(1, cw))
    nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    if add_shadow:
        shadow = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        sw = max(44, int(nw * 0.62))
        sd.ellipse(
            (CANVAS // 2 - sw // 2, baseline_y - 7, CANVAS // 2 + sw // 2, baseline_y + 10),
            fill=(15, 23, 42, 48),
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(radius=3.5))
        canvas.alpha_composite(shadow)

    x = (CANVAS - nw) // 2
    y = max(4, baseline_y - nh)
    canvas.alpha_composite(resized, (x, y))
    return canvas


def _transform_frame(
    base: Image.Image,
    *,
    dy: int = 0,
    tilt_deg: float = 0.0,
) -> Image.Image:
    out = base
    if abs(tilt_deg) > 0.1:
        out = out.rotate(
            tilt_deg,
            resample=Image.Resampling.BICUBIC,
            center=(CANVAS // 2, 165),
        )
    if dy != 0:
        shifted = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
        shifted.alpha_composite(out, (0, dy))
        out = shifted
    return out


def _draw_sparkle(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, color=(251, 191, 36, 240)) -> None:
    pts = [
        (cx, cy - r),
        (cx + r * 0.3, cy - r * 0.3),
        (cx + r, cy),
        (cx + r * 0.3, cy + r * 0.3),
        (cx, cy + r),
        (cx - r * 0.3, cy + r * 0.3),
        (cx - r, cy),
        (cx - r * 0.3, cy - r * 0.3),
    ]
    draw.polygon(pts, fill=color)


def _synthesize_frames(poses: dict[str, Image.Image]) -> dict[str, list[Image.Image]]:
    idle = poses["idle"]
    walk = poses.get("walk", idle)
    sleep = poses.get("sleep", idle)
    work = poses.get("work", idle)
    done = poses.get("done", idle)
    error = poses.get("error", idle)
    drag = poses.get("drag", idle)
    talk = poses.get("talk", idle)

    frames: dict[str, list[Image.Image]] = {}

    frames["idle"] = [_transform_frame(idle, dy=dy) for dy in (0, -3, -1, 1)]
    frames["walk"] = [
        _transform_frame(walk, dy=-3, tilt_deg=-3.0),
        _transform_frame(idle, dy=1, tilt_deg=-1.0),
        _transform_frame(walk, dy=-2, tilt_deg=2.0),
        _transform_frame(idle, dy=1, tilt_deg=0.0),
    ]

    sleep_frames: list[Image.Image] = []
    for i, dy in enumerate((2, 3, 2, 1)):
        f = _transform_frame(sleep, dy=dy, tilt_deg=2.0).copy()
        ov = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        z_y = 66 - i * 10
        for off_x, off_y, sz in ((204, z_y, 16), (222, z_y - 16, 11)):
            # 简洁矢量 Z 字母
            pts = [(off_x, off_y), (off_x + sz, off_y), (off_x, off_y + sz), (off_x + sz, off_y + sz)]
            d.line(pts, fill=(56, 189, 248, 225), width=3, joint="curve")
        f.alpha_composite(ov)
        sleep_frames.append(f)
    frames["sleep"] = sleep_frames

    work_frames: list[Image.Image] = []
    for i, dy in enumerate((0, -2, -1, 0)):
        f = _transform_frame(work, dy=dy).copy()
        if i % 2 == 1:
            ov = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            d.ellipse((128, 20, 152, 44), fill=(56, 189, 248, 70))
            ov = ov.filter(ImageFilter.GaussianBlur(radius=4))
            f.alpha_composite(ov)
        work_frames.append(f)
    frames["work"] = work_frames

    done_frames: list[Image.Image] = []
    for i, dy in enumerate((-7, -1, -5, 0)):
        f = _transform_frame(done, dy=dy).copy()
        ov = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        s1 = 10 if i % 2 == 0 else 6
        s2 = 7 if i % 2 == 0 else 11
        _draw_sparkle(d, 54, 62 - (i % 2) * 6, s1)
        _draw_sparkle(d, 224, 56 + (i % 2) * 5, s2)
        _draw_sparkle(d, 232, 134 - (i % 2) * 4, 6)
        f.alpha_composite(ov)
        done_frames.append(f)
    frames["done"] = done_frames

    error_frames: list[Image.Image] = []
    for i, tilt in enumerate((4.0, -4.0, 2.0)):
        f = _transform_frame(error, dy=1, tilt_deg=tilt).copy()
        ov = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        sy = 72 + i * 7
        d.polygon([(216, sy), (225, sy + 16), (207, sy + 16)], fill=(125, 211, 252, 230))
        d.ellipse((207, sy + 10, 225, sy + 24), fill=(125, 211, 252, 230))
        f.alpha_composite(ov)
        error_frames.append(f)
    frames["error"] = error_frames

    frames["drag"] = [
        _transform_frame(drag, dy=-4, tilt_deg=6.0),
        _transform_frame(drag, dy=-4, tilt_deg=-6.0),
    ]
    frames["talk"] = [_transform_frame(talk, dy=dy) for dy in (0, -3, -1)]
    return frames


def make_preview_sheet(poses: dict[str, Image.Image], out_path: Path) -> None:
    """生成 4x2 棋盘格预览拼图，方便检查抠图边缘与 8 个动作一致性。"""
    order = ["idle", "walk", "sleep", "work", "done", "error", "drag", "talk"]
    cell = CANVAS
    sheet = Image.new("RGBA", (cell * 4, cell * 2), (255, 255, 255, 255))
    d = ImageDraw.Draw(sheet)
    sq = 20
    for gy in range(0, sheet.height, sq):
        for gx in range(0, sheet.width, sq):
            c = (232, 236, 244, 255) if ((gx // sq + gy // sq) % 2 == 0) else (206, 214, 226, 255)
            d.rectangle((gx, gy, gx + sq, gy + sq), fill=c)

    for idx, act in enumerate(order):
        col, row = idx % 4, idx // 4
        x0, y0 = col * cell, row * cell
        sheet.alpha_composite(poses[act], (x0, y0))
        d.rectangle((x0 + 8, y0 + 8, x0 + 80, y0 + 30), fill=(15, 23, 42, 185))
        d.text((x0 + 16, y0 + 13), act, fill=(255, 255, 255, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "PNG")


def build_skin_from_raw(
    raw_dir: str | Path,
    skin_id: str,
    *,
    display_name: str,
    preview_path: str | Path | None = None,
) -> Path:
    raw_path = Path(raw_dir)
    if not ((raw_path / "idle.png").exists() or (raw_path / "idle.jpg").exists()):
        raise FileNotFoundError(f"缺少基础站立原图: {raw_path / 'idle.png'}")

    poses: dict[str, Image.Image] = {}
    for act in ACTION_SPECS:
        src = next((raw_path / f"{act}{ext}" for ext in (".png", ".jpg", ".jpeg", ".webp") if (raw_path / f"{act}{ext}").exists()), None)
        if src is None:
            continue
        cutout = remove_chroma_bg(Image.open(src))
        poses[act] = normalize_sprite(cutout, add_shadow=(act != "drag"))

    if preview_path:
        make_preview_sheet(poses, Path(preview_path))

    skin_dir = SKINS_DIR / skin_id
    skin_dir.mkdir(parents=True, exist_ok=True)
    clips = _synthesize_frames(poses)

    manifest_actions: dict[str, dict] = {}
    for act_name, frame_list in clips.items():
        act_dir = skin_dir / act_name
        act_dir.mkdir(parents=True, exist_ok=True)
        for idx, frame in enumerate(frame_list, start=1):
            frame.save(act_dir / f"{idx:02d}.png", "PNG")
        manifest_actions[act_name] = {
            "dir": act_name,
            **ACTION_SPECS[act_name],
        }

    icon_src = poses["idle"].resize((128, 128), Image.Resampling.LANCZOS)
    icon_src.save(skin_dir / "icon.png", "PNG")
    poses["idle"].save(
        skin_dir / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    manifest = {
        "name": display_name,
        "author": "MOSS AI Studio",
        "size": LOGICAL_SIZE,
        "anchor": [LOGICAL_SIZE[0] // 2, LOGICAL_SIZE[1] - 12],
        "actions": manifest_actions,
    }
    (skin_dir / "skin.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return skin_dir


def main() -> int:
    ap = argparse.ArgumentParser(description="从 AI 生成原图制作 MOSS 皮肤包")
    ap.add_argument("raw_dir", help="包含 idle.png 等原图的文件夹")
    ap.add_argument("skin_id", help="目标皮肤 ID（输出到 skins/<skin_id>）")
    ap.add_argument("--name", default="MOSS · AI 皮肤", help="皮肤显示名称")
    ap.add_argument("--preview", help="可选预览拼图输出路径")
    args = ap.parse_args()
    out = build_skin_from_raw(args.raw_dir, args.skin_id, display_name=args.name, preview_path=args.preview)
    print(f"皮肤制作完成: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
