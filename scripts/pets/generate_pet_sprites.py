"""桌面宠物精灵表生成器（开发期工具，不参与运行时）。

动画规格（2026-11-09 用户定稿）：每组 3 帧，共 3 组 9 帧，按海豚
jump-sheet.png 同款 3×3 网排布：

- 第 1 行：原地跑动（腿交替 + 身体小幅起伏，不位移）
- 第 2 行：跳跃（蹲下 → 腾空 → 落地压缩）
- 第 3 行：摸头晃动（抬爪 → 爪放头顶歪头 → 眯眼开心）

造型按用户提供的卡皮巴拉参考图：竖立 pear 身形、奶油口鼻、豆豆眼+
白高光、腮红、深棕细描边（贴参考图的软描边风）。海豚沿用现有资产。

输出：
- 运行时资产：src/mkb_core/assets/pet/danmaku/<pet_id>.png（3×3，96px 格）
- 设计预览：E:/mkb/.artifacts/pets/ 下的 *_sheet.png（放大带标注）、
  *_run.gif / *_jump.gif / *_pat.gif（三组动画）、*_mockup.png（桌面实景）

用法：``.venv/Scripts/python.exe -I scripts/pets/generate_pet_sprites.py [pet_id ...]``
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[2]
OUT_DIR = REPO / "src" / "mkb_core" / "assets" / "pet" / "danmaku"
PREVIEW_DIR = REPO.parent / ".artifacts" / "pets"

CELL = 96   # 单帧逻辑画布（运行时按需缩放）
ROWS = 3    # 3 组动画
COLS = 3    # 每组 3 帧
SS = 4      # 超采样倍率（画大图再缩小，抗锯齿）

RUN_MS = 130   # 原地跑帧间隔
JUMP_MS = 150  # 跳跃帧间隔
PAT_MS = 220   # 摸头帧间隔（慢一点更可爱）

_FONT_PATH = "C:/Windows/Fonts/msyh.ttc"


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_FONT_PATH, size)


# ---------------------------------------------------------------- 调色板工具


def hx(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def mix(
    c1: tuple[int, int, int], c2: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    """把 c2 按 t 比例混进 c1。"""
    return tuple(round(a + (b - a) * t) for a, b in zip(c1, c2))  # type: ignore[return-value]


# ---------------------------------------------------------------- 物种调色板

CAPYBARA = {
    "body": hx("#CBA268"),
    "body_dark": hx("#A87F4C"),
    "outline": hx("#6B4A2E"),
    "belly": hx("#F2E4C8"),
    "muzzle": hx("#F2E4C8"),
    "eye": hx("#3B2314"),
    "blush": hx("#E7988A"),
    "limb": hx("#8F6B3D"),
    "inner_ear": hx("#E8CDA6"),
}

# （其余物种在卡皮巴拉过审后按同一结构补充）


# ---------------------------------------------------------------- 画布基元


class Canvas:
    """超采样画布小封装：坐标一律逻辑值，内部乘 SS；支持细描边。"""

    def __init__(self) -> None:
        self.img = Image.new("RGBA", (CELL * SS, CELL * SS), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)

    def ellipse(
        self,
        bbox: tuple[float, float, float, float],
        fill,
        outline=None,
        width: float = 1.4,
    ) -> None:
        x0, y0, x1, y1 = bbox
        self.d.ellipse(
            [x0 * SS, y0 * SS, x1 * SS, y1 * SS],
            fill=fill,
            outline=outline,
            width=max(1, round(width * SS)) if outline else 0,
        )

    def circle(
        self, cx: float, cy: float, r: float, fill, outline=None, width: float = 1.4
    ) -> None:
        self.ellipse((cx - r, cy - r, cx + r, cy + r), fill, outline, width)

    def capsule(
        self, x0: float, y0: float, x1: float, y1: float, w: float, fill, outline=None
    ) -> None:
        """两端圆头的粗线段（前后爪）。"""
        self.d.line(
            [(x0 * SS, y0 * SS), (x1 * SS, y1 * SS)], fill=fill, width=max(1, round(w * SS))
        )
        r = w / 2
        self.circle(x0, y0, r, fill)
        self.circle(x1, y1, r, fill)
        if outline:  # 简化描边：两端各画一圈
            self.circle(x0, y0, r, None, outline)
            self.circle(x1, y1, r, None, outline)

    def arc(
        self,
        bbox: tuple[float, float, float, float],
        start: int,
        end: int,
        fill,
        width: float = 1.6,
    ) -> None:
        x0, y0, x1, y1 = bbox
        self.d.arc(
            [x0 * SS, y0 * SS, x1 * SS, y1 * SS],
            start,
            end,
            fill=fill,
            width=max(1, round(width * SS)),
        )

    def downscale(self) -> Image.Image:
        return self.img.resize((CELL, CELL), Image.Resampling.LANCZOS)


# ---------------------------------------------------------------- 卡皮巴拉
#
# 竖立 pear 身形（贴参考图）：下宽上窄的圆身体 + 顶部圆头 + 前置奶油口鼻；
# 正面小短爪垂在胸前，后脚蹲在身下。描边 1.4px 深棕。


def _capybara_base(c: Canvas, p: dict, *, dy: float, squash: float, lean: float) -> dict:
    """画身体（不带爪和表情），返回各锚点供后续部件挂靠。

    dy      整体纵向位移（正=向下蹲）
    squash  纵向压缩系数（<1 蹲扁，>1 拉伸腾空）
    lean    身体左右倾斜（逻辑像素，头部横移量）
    """
    out = p["outline"]
    cy = 62 + dy          # 身体中心 y
    half_h = 22 * squash  # 身体半高
    half_w = 21 - 2 * max(0.0, 1 - squash)  # 蹲时略变宽

    # 后脚（蹲在身下两侧，先画压在身体后面）
    foot_y = cy + half_h - 2
    c.ellipse((34, foot_y - 5, 48, foot_y + 4), p["limb"], out, 1.2)
    c.ellipse((56, foot_y - 5, 70, foot_y + 4), p["limb"], out, 1.2)

    # 身体：上窄下宽两段椭圆叠成 pear
    c.ellipse((28, cy - half_h + 6, 72, cy + half_h + 4), p["body"], out, 1.4)
    c.ellipse(
        (34 + lean * 0.6, cy - half_h - 8, 66 + lean * 0.6, cy - half_h + 14),
        p["body"], out, 1.4,
    )

    # 头（顶部圆，随 lean 平移）
    hx = 50 + lean
    hy = cy - half_h - 4
    c.circle(hx, hy, 15, p["body"], out, 1.4)
    # 口鼻（前置奶油色大椭圆）
    c.ellipse((hx - 14, hy + 1, hx + 4, hy + 13), p["muzzle"], out, 1.2)
    c.circle(hx - 9, hy + 5, 1.3, mix(p["muzzle"], p["eye"], 0.55))   # 鼻孔
    c.arc((hx - 8, hy + 6, hx - 1, hy + 11), 20, 160, mix(p["muzzle"], p["eye"], 0.4), 1.2)

    # 耳朵（头顶两侧小圆，内耳浅色）
    c.circle(hx - 9, hy - 13, 4.6, p["body_dark"], out, 1.2)
    c.circle(hx + 9, hy - 13, 4.6, p["body_dark"], out, 1.2)
    c.circle(hx - 9, hy - 13, 2.2, p["inner_ear"])
    c.circle(hx + 9, hy - 13, 2.2, p["inner_ear"])

    return {
        "head_cx": hx,
        "head_cy": hy,
        "body_cy": cy,
        "half_h": half_h,
        "foot_y": foot_y,
    }


def _capybara_face(
    c: Canvas, p: dict, ax: dict, *, blink: bool, blush_boost: float = 0.0
) -> None:
    """眼睛 + 腮红。blink=True 画眯眯眼弧线（摸头开心态）。"""
    hx, hy = ax["head_cx"], ax["head_cy"]
    if blink:
        c.arc((hx + 2, hy - 6, hx + 10, hy + 1), 200, 340, p["eye"], 1.8)
    else:
        c.circle(hx + 6, hy - 3, 3.6, p["eye"])
        c.circle(hx + 7.3, hy - 4.3, 1.3, (255, 255, 255))
    blush = mix(p["body"], p["blush"], min(1.0, 0.55 + blush_boost))
    c.ellipse((hx - 17, hy + 2, hx - 10, hy + 7), blush)
    c.ellipse((hx + 9, hy + 3, hx + 16, hy + 8), blush)


def draw_capybara(frame: int) -> Image.Image:
    """9 帧：0-2 原地跑，3-5 跳跃，6-8 摸头晃动。"""
    p = CAPYBARA
    out = p["outline"]
    c = Canvas()

    if frame <= 2:  # ------------------------------------------------ 原地跑
        phase = frame / 3 * 2 * math.pi
        dy = math.sin(phase * 2) * 1.2
        ax = _capybara_base(c, p, dy=dy, squash=1.0, lean=math.sin(phase) * 1.5)
        _capybara_face(c, p, ax, blink=False)
        # 前爪贴胸小幅交替（原地小碎步）：短圆爪，端头略鼓
        swing = math.sin(phase)
        shoulder_y = ax["body_cy"] - ax["half_h"] * 0.55
        c.capsule(41, shoulder_y, 39 + swing * 2.5, shoulder_y + 10, 6.4, p["limb"], out)
        c.capsule(59, shoulder_y, 61 - swing * 2.5, shoulder_y + 10, 6.4, p["limb"], out)
        # 后脚交替点地（对应摆动）
        lift = swing * 2.2
        c.ellipse((33, ax["foot_y"] - 5 - max(0.0, lift), 47, ax["foot_y"] + 4 - max(0.0, lift)), p["limb"], out, 1.2)
        c.ellipse((57, ax["foot_y"] - 5 - max(0.0, -lift), 71, ax["foot_y"] + 4 - max(0.0, -lift)), p["limb"], out, 1.2)

    elif frame <= 5:  # --------------------------------------------- 跳跃
        step = frame - 3  # 0 蹲 1 腾空 2 落地
        if step == 0:
            ax = _capybara_base(c, p, dy=4, squash=0.82, lean=0)
            _capybara_face(c, p, ax, blink=False)
        elif step == 1:
            ax = _capybara_base(c, p, dy=-9, squash=1.12, lean=0)
            _capybara_face(c, p, ax, blink=False)
            # 腾空：身下两道小气流线（深一点才看得清）
            air = mix(p["limb"], (255, 255, 255), 0.15)
            c.arc((36, ax["foot_y"] + 3, 52, ax["foot_y"] + 10), 200, 340, air, 1.8)
            c.arc((54, ax["foot_y"] + 3, 70, ax["foot_y"] + 10), 200, 340, air, 1.8)
        else:
            ax = _capybara_base(c, p, dy=5, squash=0.76, lean=0)
            _capybara_face(c, p, ax, blink=False)
        # 三帧前爪都乖乖垂着（贴胸短圆爪）
        shoulder_y = ax["body_cy"] - ax["half_h"] * 0.55
        c.capsule(41, shoulder_y, 39, shoulder_y + 10, 6.4, p["limb"], out)
        c.capsule(59, shoulder_y, 61, shoulder_y + 10, 6.4, p["limb"], out)

    else:  # -------------------------------------------------------- 摸头晃动
        step = frame - 6  # 0 抬爪 1 爪放头顶歪头 2 眯眼开心
        tilt = {0: 0.0, 1: 3.0, 2: 3.0}[step]
        ax = _capybara_base(c, p, dy=1.5, squash=0.96, lean=tilt)
        _capybara_face(c, p, ax, blink=(step == 2), blush_boost=0.25 if step == 2 else 0.0)
        shoulder_y = ax["body_cy"] - ax["half_h"] * 0.55
        # 一只爪贴胸垂着（左），另一只从右肩抬起摸头（口鼻朝左，手在头右上方，互不遮挡）
        c.capsule(41, shoulder_y, 39, shoulder_y + 10, 6.4, p["limb"], out)
        hx, hy = ax["head_cx"], ax["head_cy"]
        if step == 0:  # 抬爪到脸颊右侧
            c.capsule(60, ax["body_cy"] - ax["half_h"] - 2, 66, hy + 6, 6.2, p["limb"], out)
        else:          # 右臂上举，爪搭头顶右侧
            c.capsule(60, ax["body_cy"] - ax["half_h"] - 2, 67, hy - 4, 6.2, p["limb"], out)
            c.capsule(67, hy - 4, hx + 8, hy - 18, 5.8, p["limb"], out)
        if step == 2:  # 开心小嘴（口鼻下方一道弧）
            c.arc((ax["head_cx"] - 7, ax["head_cy"] + 7, ax["head_cx"] - 1, ax["head_cy"] + 12), 20, 160, p["eye"], 1.4)

    return c.downscale()


DRAWERS = {"capybara": draw_capybara}

GROUPS = {
    "run": (0, 2, RUN_MS),
    "jump": (3, 5, JUMP_MS),
    "pat": (6, 8, PAT_MS),
}
GROUP_LABELS = {"run": "原地跑动", "jump": "跳跃", "pat": "摸头晃动"}


# ---------------------------------------------------------------- 输出


def frames_of(pet_id: str) -> list[Image.Image]:
    return [DRAWERS[pet_id](i) for i in range(ROWS * COLS)]


def save_sheet(pet_id: str, frames: list[Image.Image]) -> Path:
    """运行时资产：3×3 精灵表 + pets.json 元数据。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGBA", (CELL * COLS, CELL * ROWS), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        sheet.paste(f, ((i % COLS) * CELL, (i // COLS) * CELL))
    path = OUT_DIR / f"{pet_id}.png"
    sheet.save(path)
    meta_path = OUT_DIR / "pets.json"
    meta: dict[str, object] = {}
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta[pet_id] = {
        "label": "卡皮巴拉",
        "groups": {k: {"frames": [v[0], v[1]], "frame_ms": v[2]} for k, v in GROUPS.items()},
        "cell": CELL,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def save_strip(pet_id: str, frames: list[Image.Image]) -> Path:
    """设计预览：3×9 放大图 + 中文组名标注（棋盘格底）。"""
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    pad, label_h = 10, 26
    show = CELL * 2
    light, dark = (246, 243, 236), (232, 228, 218)
    width = pad + COLS * (show + pad) + pad + 90
    height = pad + ROWS * (show + label_h + pad) + pad
    board = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(board)
    for gy in range(0, height, 16):
        for gx in range(0, width, 16):
            if (gx // 16 + gy // 16) % 2 == 0:
                d.rectangle([gx, gy, gx + 15, gy + 15], fill=light)
    font = _font(15)
    for row, (key, (start, end, _ms)) in enumerate(GROUPS.items()):
        y = pad + row * (show + label_h + pad)
        d.text((pad, y + show // 2 - 30), f"{GROUP_LABELS[key]}", font=font, fill=(90, 76, 60))
        for col in range(COLS):
            f = frames[start + col].resize((show, show), Image.Resampling.NEAREST)
            x = pad + 90 + col * (show + pad)
            board.paste(f, (x, y), f)
            d.text(
                (x + show // 2 - 30, y + show + 4),
                f"f{start + col}",
                font=_font(12),
                fill=(140, 130, 118),
            )
    path = PREVIEW_DIR / f"{pet_id}_sheet.png"
    board.save(path)
    return path


def _to_gif_frames(frames: list[Image.Image], bg: tuple[int, int, int] | None) -> list[Image.Image]:
    out: list[Image.Image] = []
    for f in frames:
        if bg is None:
            base = f.copy()
            alpha = base.getchannel("A")
            base = base.convert("RGB").convert("P", palette=Image.Palette.ADAPTIVE, colors=255)
            base.paste(255, mask=alpha.point(lambda a: 255 if a <= 8 else 0))
            base.info["transparency"] = 255
        else:
            base = Image.new("RGB", f.size, bg)
            base.paste(f, (0, 0), f)
            base = base.convert("P", palette=Image.Palette.ADAPTIVE)
        out.append(base)
    return out


def save_group_gifs(pet_id: str, frames: list[Image.Image]) -> list[Path]:
    """三组动画各出一只循环 GIF（米白底）。"""
    bg = (247, 245, 240)
    paths = []
    scale = 3
    for key, (start, end, ms) in GROUPS.items():
        seq = [frames[i] for i in (start, start + 1, start + 2, start + 1)]  # 来回循环更顺
        seq = [f.resize((CELL * scale, CELL * scale), Image.Resampling.LANCZOS) for f in seq]
        path = PREVIEW_DIR / f"{pet_id}_{key}.gif"
        _to_gif_frames(seq, bg)
        heads = _to_gif_frames(seq, bg)
        heads[0].save(path, save_all=True, append_images=heads[1:], duration=ms, loop=0)
        paths.append(path)
    return paths


def main(argv: list[str]) -> None:
    targets = argv or list(DRAWERS)
    for pet_id in targets:
        if pet_id not in DRAWERS:
            raise SystemExit(f"未知物种：{pet_id}（可选：{', '.join(DRAWERS)}）")
        frames = frames_of(pet_id)
        print(f"[{pet_id}] sheet={save_sheet(pet_id, frames)}")
        print(f"[{pet_id}] preview={save_strip(pet_id, frames)}")
        for path in save_group_gifs(pet_id, frames):
            print(f"[{pet_id}] gif={path}")


if __name__ == "__main__":
    import sys

    main(sys.argv[1:])
