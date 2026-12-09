"""从豆包 AI 动画条/九宫格原图生成宠物元数据（原图保持原样，不修改任何像素）。

原则（2026-11-09 用户定规）：AI 生成的原图是最终视觉稿，**一个像素都不动**
——不抠背景、不重采样、不重排。本脚本只做两件事：
1. 把原图原样复制进运行时资产目录（<pet_id>-src.png）；
2. 用投影分析定位 9 只动物在原图上的包围盒，写进 pets.json；
   渲染端按这些坐标从原图裁帧显示（窗口铺原图背景色，帧内像素零改动）。

支持两种布局（自动识别）：
- 单行 9 列横条（豆包原生输出，推荐）；
- 3×3 九宫格（每行最左的中文标注列自动剔除）。

用法：``.venv/Scripts/python.exe -I scripts/pets/register_pet.py <pet_id> <原图路径> [显示名]``
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from PIL import Image

import numpy as np

REPO = Path(__file__).resolve().parents[2]
OUT_DIR = REPO / "src" / "mkb_core" / "assets" / "pet" / "danmaku"

GROUPS = {
    "run": [0, 1, 2],
    "jump": [3, 4, 5],
    "pat": [6, 7, 8],
}
GROUP_MS = {"run": 130, "jump": 150, "pat": 220}

LABELS = {
    "capybara": "卡皮巴拉",
    "cat": "橘猫",
    "shiba": "柴犬",
    "bunny": "垂耳兔",
    "fox": "小狐狸",
    "panda": "熊猫",
    "penguin": "企鹅",
    "birb": "圆小鸟",
    "turtle": "小海龟",
    "dolphin": "海豚波波",
}


def _bands(proj: np.ndarray, min_len: int) -> list[tuple[int, int]]:
    out, start = [], None
    for i, v in enumerate(proj):
        if v > 1 and start is None:
            start = i
        elif v <= 1 and start is not None:
            if i - start >= min_len:
                out.append((start, i))
            start = None
    if start is not None and len(proj) - start >= min_len:
        out.append((start, len(proj)))
    return out


def _fg_mask(sheet: Image.Image) -> np.ndarray:
    a = np.asarray(sheet.convert("RGB")).astype(int)
    corners = np.concatenate(
        [
            a[:8, :8].reshape(-1, 3), a[:8, -8:].reshape(-1, 3),
            a[-8:, :8].reshape(-1, 3), a[-8:, -8:].reshape(-1, 3),
        ]
    )
    bg = np.median(corners, axis=0)
    return np.abs(a - bg).sum(axis=2) > 40


def detect_boxes(sheet: Image.Image) -> tuple[list[tuple[int, int, int, int]], str]:
    """返回（9 个包围盒行优先，布局名）。"""
    mask = _fg_mask(sheet)
    h, w = mask.shape
    if w > h * 1.6:  # 单行横条：9 列
        col_bands = _bands(mask.sum(axis=0), 60)
        row_bands = _bands(mask.sum(axis=1), 80)
        if len(row_bands) != 1 or len(col_bands) != 9:
            raise SystemExit(f"横条布局检出 {len(row_bands)} 行 × {len(col_bands)} 列（应为 1×9）")
        r0, r1 = row_bands[0]
        return [(c0, r0, c1, r1) for c0, c1 in col_bands], "strip9"
    # 3×3：剔除每行最左的中文标注列（x<100 区域）
    cells = []
    for r0, r1 in _bands(mask.sum(axis=1), 80):
        col_bands = [b for b in _bands(mask[r0:r1].sum(axis=0), 60) if b[0] > 100]
        if len(col_bands) != 3:
            raise SystemExit(f"行 {r0}-{r1} 检出 {len(col_bands)} 个动物列带（应为 3）：{col_bands}")
        for c0, c1 in col_bands:
            cells.append((c0, r0, c1, r1))
    if len(cells) != 9:
        raise SystemExit(f"共检出 {len(cells)} 个格子（应为 9）")
    return cells, "grid3x3"


def main(argv: list[str]) -> None:
    if len(argv) not in (2, 3):
        raise SystemExit("用法: register_pet.py <pet_id> <原图路径> [显示名]")
    pet_id, src = argv[0], argv[1]
    label = argv[2] if len(argv) == 3 else LABELS.get(pet_id, pet_id)
    src_path = Path(src)
    if not src_path.is_file():
        raise SystemExit(f"原图不存在：{src_path}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    asset_path = OUT_DIR / f"{pet_id}-src.png"
    shutil.copyfile(src_path, asset_path)  # 原样复制，不碰像素

    sheet = Image.open(asset_path)
    boxes, layout = detect_boxes(sheet)
    meta_path = OUT_DIR / "pets.json"
    meta: dict[str, object] = {}
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta[pet_id] = {
        "label": label,
        "source": "doubao",
        # 原图保真：渲染端按 src_box 从原图裁帧，背景色 sheet_bg 铺底
        "image": asset_path.name,
        "image_size": [sheet.width, sheet.height],
        "layout": layout,
        "sheet_bg": "#FAF9F5",
        "boxes": [list(b) for b in boxes],
        "groups": {k: {"frames": v, "frame_ms": GROUP_MS[k]} for k, v in GROUPS.items()},
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"asset={asset_path}")
    print(f"layout={layout} boxes={boxes}")
    print(f"meta={meta_path}")


if __name__ == "__main__":
    main(sys.argv[1:])
