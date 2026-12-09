"""生成每只宠物的应用图标（品牌标 + 托盘 ico）。

从 pets.json 登记的豆包原图上裁代表帧（跳跃腾空帧，第 4 帧），等比缩放、
铺原图背景色成圆角方块图标，输出：
- assets/pet/danmaku/icons/<pet_id>.png      102px（前端侧边栏品牌标）
- assets/pet/danmaku/icons/<pet_id>.ico      16/24/32/48/64（托盘动态加载）

海豚沿用现有 brand-icon.png / icon.ico，不生成。

用法：``.venv/Scripts/python.exe -I scripts/pets/generate_pet_icons.py [pet_id ...]``
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[2]
DANMAKU_DIR = REPO / "src" / "mkb_core" / "assets" / "pet" / "danmaku"
ICON_DIR = DANMAKU_DIR / "icons"

ICON_SIZE = 102          # 前端品牌标尺寸（App.tsx 里 34px 显示 @2x 屏）
ICO_SIZES = [16, 24, 32, 48, 64]
CORNER = 22              # 图标圆角（跟 brand-icon 的圆角方块风格一致）
FRAME_INDEX = 4          # 跳跃腾空帧（最有代表性的姿态）


def build_icon(pet_id: str) -> None:
    meta_path = DANMAKU_DIR / "pets.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    info = meta.get(pet_id)
    if not info:
        raise SystemExit(f"pets.json 里没有 {pet_id}，先跑 register_pet.py")
    sheet = Image.open(DANMAKU_DIR / str(info["image"])).convert("RGB")
    x0, y0, x1, y1 = (int(v) for v in info["boxes"][FRAME_INDEX])
    frame = sheet.crop((x0, y0, x1, y1))

    # 等比缩进 ICON_SIZE，透明底（托盘要求无背景色，与海豚图标同款）
    from PIL import Image as _Image
    import numpy as _np

    # 原图帧带米白底：键色转透明（四角采背景色）
    arr = _np.asarray(frame.convert("RGB")).astype(int)
    corners = _np.concatenate(
        [arr[:6, :6].reshape(-1, 3), arr[:6, -6:].reshape(-1, 3),
         arr[-6:, :6].reshape(-1, 3), arr[-6:, -6:].reshape(-1, 3)]
    )
    bg = _np.median(corners, axis=0)
    alpha = (_np.abs(arr - bg).sum(axis=2) > 60).astype("uint8") * 255
    rgba = frame.convert("RGBA")
    rgba.putalpha(_Image.fromarray(alpha))
    bbox = rgba.getchannel("A").getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    ratio = (ICON_SIZE - 12) / max(rgba.width, rgba.height)
    fitted = rgba.resize(
        (max(1, round(rgba.width * ratio)), max(1, round(rgba.height * ratio))),
        Image.Resampling.LANCZOS,
    )
    canvas = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    canvas.paste(
        fitted,
        ((ICON_SIZE - fitted.width) // 2, (ICON_SIZE - fitted.height) // 2),
        fitted,
    )
    # 圆角蒙版
    mask = Image.new("L", (ICON_SIZE, ICON_SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, ICON_SIZE, ICON_SIZE), radius=CORNER, fill=255)
    out = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    out.paste(canvas, (0, 0), mask)

    ICON_DIR.mkdir(parents=True, exist_ok=True)
    out.save(ICON_DIR / f"{pet_id}.png")
    out.save(
        ICON_DIR / f"{pet_id}.ico",
        sizes=[(s, s) for s in ICO_SIZES],
    )
    print(f"[{pet_id}] icon={ICON_DIR / pet_id}.png + .ico")


def main(argv: list[str]) -> None:
    meta = json.loads((DANMAKU_DIR / "pets.json").read_text(encoding="utf-8"))
    targets = argv or [k for k in meta if k != "dolphin"]
    for pet_id in targets:
        build_icon(pet_id)


if __name__ == "__main__":
    main(sys.argv[1:])
