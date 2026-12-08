"""程序化生成默认 MOSS 皮肤包（戴圆眼镜的白色小机器人 PNG 序列帧）。

用法：python -m moss.app.default_skin [--force]
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from .skin import SKINS_DIR

CANVAS = 280
LOGICAL_SIZE = [140, 140]

# 颜色定义
OUTLINE = QColor("#2D3A4F")
WHITE_TOP = QColor("#FFFFFF")
WHITE_BOT = QColor("#E2E9F5")
VISOR_TOP = QColor("#182338")
VISOR_BOT = QColor("#0F172A")
CYAN = QColor("#38BDF8")
CYAN_BRIGHT = QColor("#7DD3FC")
GREEN = QColor("#34D399")
GOLD = QColor("#FBBF24")
RED = QColor("#FB7185")
GLASS_FRAME = QColor("#1E293B")
GLASS_SHINE = QColor(255, 255, 255, 110)
JOINT = QColor("#94A3B8")


def _draw_moss_frame(
    action: str,
    frame_idx: int,
    *,
    bob_y: float = 0.0,
    tilt_deg: float = 0.0,
    left_foot_dy: float = 0.0,
    right_foot_dy: float = 0.0,
    left_arm_deg: float = 12.0,
    right_arm_deg: float = -12.0,
    eye_mode: str = "normal",       # normal | blink | sleep | happy | error | wide
    antenna_color: QColor = CYAN,
    mouth_wave: int = 0,
    prop: str | None = None,        # tablet | sparkles | zzz | sweat
) -> QImage:
    img = QImage(CANVAS, CANVAS, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    cx = CANVAS / 2.0
    ground_y = 250.0

    # 1. 地面阴影
    shadow_scale = max(0.75, 1.0 + bob_y * 0.015)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(15, 23, 42, 42))
    p.drawEllipse(QPointF(cx, ground_y), 50 * shadow_scale, 9 * shadow_scale)

    # 全局身体变换（上下浮动 + 轻微倾斜）
    p.save()
    p.translate(cx, 175.0 + bob_y)
    p.rotate(tilt_deg)
    p.translate(-cx, -175.0)

    # 2. 双脚
    p.setPen(QPen(OUTLINE, 4.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(JOINT)
    p.drawRoundedRect(QRectF(cx - 34, 224 + left_foot_dy, 22, 18), 9, 9)
    p.drawRoundedRect(QRectF(cx + 12, 224 + right_foot_dy, 22, 18), 9, 9)

    # 3. 身体（圆润白色机身）
    body_rect = QRectF(cx - 38, 166, 76, 62)
    body_grad = QLinearGradient(body_rect.topLeft(), body_rect.bottomLeft())
    body_grad.setColorAt(0.0, WHITE_TOP)
    body_grad.setColorAt(1.0, WHITE_BOT)
    p.setPen(QPen(OUTLINE, 4.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(body_grad)
    p.drawRoundedRect(body_rect, 26, 26)

    # 胸口小指示面板
    p.setPen(QPen(QColor("#CBD5E1"), 2.0))
    p.setBrush(QColor("#F1F5F9"))
    p.drawRoundedRect(QRectF(cx - 18, 184, 36, 22), 7, 7)
    p.setPen(Qt.NoPen)
    p.setBrush(antenna_color)
    p.drawEllipse(QPointF(cx - 8, 195), 4.0, 4.0)
    p.setBrush(QColor("#94A3B8"))
    p.drawRoundedRect(QRectF(cx + 1, 192, 11, 3), 1.5, 1.5)
    p.drawRoundedRect(QRectF(cx + 1, 197, 8, 3), 1.5, 1.5)

    # 4. 手臂
    def draw_arm(pivot_x: float, pivot_y: float, angle: float) -> None:
        p.save()
        p.translate(pivot_x, pivot_y)
        p.rotate(angle)
        p.setPen(QPen(OUTLINE, 4.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(WHITE_TOP)
        p.drawRoundedRect(QRectF(-9, 0, 18, 38), 9, 9)
        p.restore()

    draw_arm(cx - 43, 174, left_arm_deg)
    draw_arm(cx + 43, 174, right_arm_deg)

    # 5. 头顶天线
    p.setPen(QPen(OUTLINE, 4.5, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(cx, 66), QPointF(cx, 44))
    glow = QRadialGradient(QPointF(cx, 38), 18)
    glow.setColorAt(0.0, QColor(antenna_color.red(), antenna_color.green(), antenna_color.blue(), 140))
    glow.setColorAt(1.0, Qt.transparent)
    p.setPen(Qt.NoPen)
    p.setBrush(glow)
    p.drawEllipse(QPointF(cx, 38), 18, 18)
    p.setPen(QPen(OUTLINE, 3.8))
    p.setBrush(antenna_color)
    p.drawEllipse(QPointF(cx, 38), 8.5, 8.5)

    # 6. 头部（大号圆角白壳 + 两侧小耳罩）
    p.setPen(QPen(OUTLINE, 4.2))
    p.setBrush(JOINT)
    p.drawRoundedRect(QRectF(cx - 67, 102, 16, 32), 7, 7)
    p.drawRoundedRect(QRectF(cx + 51, 102, 16, 32), 7, 7)

    head_rect = QRectF(cx - 58, 66, 116, 98)
    head_grad = QLinearGradient(head_rect.topLeft(), head_rect.bottomLeft())
    head_grad.setColorAt(0.0, WHITE_TOP)
    head_grad.setColorAt(1.0, WHITE_BOT)
    p.setPen(QPen(OUTLINE, 4.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(head_grad)
    p.drawRoundedRect(head_rect, 38, 38)

    # 7. 面部深色显示屏
    visor_rect = QRectF(cx - 44, 82, 88, 64)
    visor_grad = QLinearGradient(visor_rect.topLeft(), visor_rect.bottomLeft())
    visor_grad.setColorAt(0.0, VISOR_TOP)
    visor_grad.setColorAt(1.0, VISOR_BOT)
    p.setPen(QPen(OUTLINE, 3.0))
    p.setBrush(visor_grad)
    p.drawRoundedRect(visor_rect, 24, 24)

    # 8. 眼睛与表情
    lx, rx, ey = cx - 19, cx + 19, 111.0
    if eye_mode == "normal":
        p.setPen(Qt.NoPen)
        p.setBrush(CYAN)
        p.drawEllipse(QPointF(lx, ey), 8.0, 9.5)
        p.drawEllipse(QPointF(rx, ey), 8.0, 9.5)
        p.setBrush(WHITE_TOP)
        p.drawEllipse(QPointF(lx - 2.5, ey - 3.0), 2.5, 2.5)
        p.drawEllipse(QPointF(rx - 2.5, ey - 3.0), 2.5, 2.5)
    elif eye_mode == "wide":
        p.setPen(Qt.NoPen)
        p.setBrush(CYAN_BRIGHT)
        p.drawEllipse(QPointF(lx, ey), 10.5, 11.5)
        p.drawEllipse(QPointF(rx, ey), 10.5, 11.5)
        p.setBrush(VISOR_BOT)
        p.drawEllipse(QPointF(lx, ey), 3.8, 3.8)
        p.drawEllipse(QPointF(rx, ey), 3.8, 3.8)
    elif eye_mode in ("blink", "sleep"):
        p.setPen(QPen(CYAN, 4.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(lx - 8, ey + 2), QPointF(lx + 8, ey + 2))
        p.drawLine(QPointF(rx - 8, ey + 2), QPointF(rx + 8, ey + 2))
    elif eye_mode == "happy":
        p.setPen(QPen(GREEN, 4.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for ex in (lx, rx):
            path = QPainterPath(QPointF(ex - 9, ey + 4))
            path.quadTo(QPointF(ex, ey - 9), QPointF(ex + 9, ey + 4))
            p.drawPath(path)
    elif eye_mode == "error":
        p.setPen(QPen(RED, 4.2, Qt.SolidLine, Qt.RoundCap))
        for ex in (lx, rx):
            p.drawLine(QPointF(ex - 7, ey - 7), QPointF(ex + 7, ey + 7))
            p.drawLine(QPointF(ex - 7, ey + 7), QPointF(ex + 7, ey - 7))

    # 说话嘴部波形
    if mouth_wave > 0:
        p.setPen(QPen(CYAN_BRIGHT, 3.0, Qt.SolidLine, Qt.RoundCap))
        heights = [2, 5, 3]
        h = heights[mouth_wave % len(heights)]
        p.drawRoundedRect(QRectF(cx - 9, 130 - h / 2, 18, max(3, h * 1.6)), 3, 3)

    # 9. 标志性圆眼镜（镜框 + 鼻梁 + 镜片微反光）
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(125, 211, 252, 28))
    p.drawEllipse(QPointF(lx, ey), 16.5, 16.5)
    p.drawEllipse(QPointF(rx, ey), 16.5, 16.5)

    p.setPen(QPen(GLASS_SHINE, 2.2, Qt.SolidLine, Qt.RoundCap))
    p.drawArc(QRectF(lx - 11, ey - 11, 14, 14), 100 * 16, 60 * 16)
    p.drawArc(QRectF(rx - 11, ey - 11, 14, 14), 100 * 16, 60 * 16)

    p.setPen(QPen(QColor("#F8FAFC"), 4.2, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(lx, ey), 17.0, 17.0)
    p.drawEllipse(QPointF(rx, ey), 17.0, 17.0)
    p.drawLine(QPointF(lx + 17, ey - 1), QPointF(rx - 17, ey - 1))
    # 内描边增强金属质感
    p.setPen(QPen(GLASS_FRAME, 2.2, Qt.SolidLine, Qt.RoundCap))
    p.drawEllipse(QPointF(lx, ey), 17.0, 17.0)
    p.drawEllipse(QPointF(rx, ey), 17.0, 17.0)
    p.drawLine(QPointF(lx + 17, ey - 1), QPointF(rx - 17, ey - 1))

    # 10. 道具（work 平板情报简报）
    if prop == "tablet":
        tab = QRectF(cx - 26, 176, 52, 38)
        p.setPen(QPen(OUTLINE, 3.6))
        p.setBrush(QColor("#0F172A"))
        p.drawRoundedRect(tab, 8, 8)
        p.setPen(QPen(CYAN, 3.0, Qt.SolidLine, Qt.RoundCap))
        offset = (frame_idx % 2) * 3
        p.drawLine(QPointF(cx - 17, 187 + offset), QPointF(cx + 15, 187 + offset))
        p.setPen(QPen(CYAN_BRIGHT, 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx - 17, 196 + offset), QPointF(cx + 8, 196 + offset))
        p.drawLine(QPointF(cx - 17, 205), QPointF(cx + 13, 205))

    p.restore()

    # 11. 外部装饰（不随身体倾斜）
    if prop == "zzz":
        p.setPen(CYAN)
        font = QFont("Segoe UI", 16, QFont.Bold)
        p.setFont(font)
        dy = (frame_idx % 4) * 9
        p.drawText(QPointF(cx + 52, 74 - dy), "Z")
        font.setPointSize(11)
        p.setFont(font)
        p.drawText(QPointF(cx + 70, 56 - dy * 0.7), "z")
    elif prop == "sparkles":
        p.setPen(Qt.NoPen)
        p.setBrush(GOLD)
        pts = [
            (cx - 66, 62 - (frame_idx % 2) * 6, 7),
            (cx + 68, 56 + (frame_idx % 2) * 5, 8),
            (cx + 74, 128 - (frame_idx % 2) * 4, 5),
        ]
        for sx, sy, r in pts:
            star = QPainterPath()
            star.moveTo(sx, sy - r)
            star.lineTo(sx + r * 0.32, sy - r * 0.32)
            star.lineTo(sx + r, sy)
            star.lineTo(sx + r * 0.32, sy + r * 0.32)
            star.lineTo(sx, sy + r)
            star.lineTo(sx - r * 0.32, sy + r * 0.32)
            star.lineTo(sx - r, sy)
            star.lineTo(sx - r * 0.32, sy - r * 0.32)
            star.closeSubpath()
            p.drawPath(star)
    elif prop == "sweat":
        p.setPen(QPen(OUTLINE, 2.5))
        p.setBrush(CYAN_BRIGHT)
        sy = 78 + (frame_idx % 3) * 5
        drop = QPainterPath(QPointF(cx + 62, sy))
        drop.quadTo(QPointF(cx + 71, sy + 14), QPointF(cx + 62, sy + 18))
        drop.quadTo(QPointF(cx + 53, sy + 14), QPointF(cx + 62, sy))
        p.drawPath(drop)

    p.end()
    return img


def _build_actions() -> dict[str, dict]:
    return {
        "idle": {
            "fps": 3, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("idle", 0, bob_y=0.0),
                _draw_moss_frame("idle", 1, bob_y=-3.0),
                _draw_moss_frame("idle", 2, bob_y=-1.5),
                _draw_moss_frame("idle", 3, bob_y=1.0, eye_mode="blink"),
            ],
        },
        "walk": {
            "fps": 6, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("walk", 0, bob_y=-2.0, tilt_deg=4.0, left_foot_dy=-6, right_foot_dy=2, left_arm_deg=28, right_arm_deg=-26),
                _draw_moss_frame("walk", 1, bob_y=1.0, tilt_deg=2.0, left_foot_dy=0, right_foot_dy=0, left_arm_deg=10, right_arm_deg=-10),
                _draw_moss_frame("walk", 2, bob_y=-2.0, tilt_deg=4.0, left_foot_dy=2, right_foot_dy=-6, left_arm_deg=-22, right_arm_deg=22),
                _draw_moss_frame("walk", 3, bob_y=1.0, tilt_deg=2.0, left_foot_dy=0, right_foot_dy=0, left_arm_deg=10, right_arm_deg=-10),
            ],
        },
        "sleep": {
            "fps": 2, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("sleep", i, bob_y=6.0 + math.sin(i) * 1.5, tilt_deg=-4.0, eye_mode="sleep",
                                 antenna_color=QColor("#64748B"), prop="zzz")
                for i in range(4)
            ],
        },
        "work": {
            "fps": 4, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("work", i, bob_y=-1.5 * (i % 2), tilt_deg=2.0,
                                 left_arm_deg=-35, right_arm_deg=35,
                                 antenna_color=GOLD if i % 2 else CYAN, prop="tablet")
                for i in range(4)
            ],
        },
        "done": {
            "fps": 4, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("done", i, bob_y=-6.0 if i % 2 == 0 else -1.0,
                                 left_arm_deg=135 if i % 2 == 0 else 115,
                                 right_arm_deg=-135 if i % 2 == 0 else -115,
                                 eye_mode="happy", antenna_color=GREEN, prop="sparkles")
                for i in range(4)
            ],
        },
        "error": {
            "fps": 3, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("error", i, bob_y=2.0, tilt_deg=-5.0 if i % 2 else 5.0,
                                 eye_mode="error", antenna_color=RED, prop="sweat")
                for i in range(3)
            ],
        },
        "drag": {
            "fps": 5, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("drag", 0, bob_y=-4.0, tilt_deg=-6.0, left_foot_dy=7, right_foot_dy=-3,
                                 left_arm_deg=75, right_arm_deg=-55, eye_mode="wide"),
                _draw_moss_frame("drag", 1, bob_y=-4.0, tilt_deg=6.0, left_foot_dy=-3, right_foot_dy=7,
                                 left_arm_deg=55, right_arm_deg=-75, eye_mode="wide"),
            ],
        },
        "talk": {
            "fps": 5, "loop": True, "flip_left": True,
            "frames": [
                _draw_moss_frame("talk", i, bob_y=-2.0 if i % 2 else 0.0,
                                 left_arm_deg=24 if i % 2 else 12,
                                 mouth_wave=i + 1)
                for i in range(3)
            ],
        },
    }


def ensure_default_skin(force: bool = False) -> Path:
    skin_dir = SKINS_DIR / "default"
    manifest_path = skin_dir / "skin.json"
    if manifest_path.exists() and not force:
        return skin_dir

    app = QGuiApplication.instance()
    created_app = False
    if app is None:
        app = QGuiApplication([])
        created_app = True

    skin_dir.mkdir(parents=True, exist_ok=True)
    actions = _build_actions()
    manifest_actions: dict[str, dict] = {}
    for act_name, spec in actions.items():
        act_dir = skin_dir / act_name
        act_dir.mkdir(parents=True, exist_ok=True)
        for idx, frame in enumerate(spec["frames"], start=1):
            frame.save(str(act_dir / f"{idx:02d}.png"), "PNG")
        manifest_actions[act_name] = {
            "dir": act_name,
            "fps": spec["fps"],
            "loop": spec["loop"],
            "flip_left": spec["flip_left"],
        }

    # 托盘/窗口图标
    icon_img = actions["idle"]["frames"][0].scaled(128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    icon_img.save(str(skin_dir / "icon.png"), "PNG")

    manifest = {
        "name": "MOSS · 默认皮肤",
        "author": "MOSS",
        "size": LOGICAL_SIZE,
        "anchor": [LOGICAL_SIZE[0] // 2, LOGICAL_SIZE[1] - 12],
        "actions": manifest_actions,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    if created_app:
        app.quit()
    return skin_dir


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 MOSS 默认皮肤素材")
    ap.add_argument("--force", action="store_true", help="强制重新生成所有帧")
    args = ap.parse_args()
    out = ensure_default_skin(force=args.force)
    print(f"默认皮肤已就绪: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
