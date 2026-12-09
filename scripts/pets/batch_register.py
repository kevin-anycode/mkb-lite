"""批量把 E:/mkb/resource 下的豆包宠物接入运行时资产。

对每只宠物执行三步（幂等，可重跑）：
1. 切片：XX.png → assets/pet/<id>/{jump-sheet,front.json,front-*,bubble,drop-*}
2. 栖息地：XX_消息框.png → assets/pet/danmaku/<id>-habitat.png（裁上半场景带）
3. 图标：站立帧 → assets/pet/danmaku/icons/<id>.{png,ico}（透明底 102px + 多尺寸 ico）

用法：``.venv/Scripts/python.exe -I scripts/pets/batch_register.py [id ...]``
不带参数时处理全部 13 只新宠物。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
RESOURCE = REPO.parent / "resource"
DANMAKU = REPO / "src" / "mkb_core" / "assets" / "pet" / "danmaku"
ICON_DIR = DANMAKU / "icons"

# id → 中文文件名（无扩展名）
PETS = {
    "marmot": "土拨鼠",
    "penguin": "小企鹅",
    "raccoon": "小浣熊",
    "redpanda": "小熊猫",
    "alpaca": "小羊驼",
    "koala": "小考拉",
    "leopard": "小花豹",
    "mole": "小鼹鼠",
    "honeybadger": "平头哥",
    "sloth": "树懒",
    "simba": "辛巴",
}

sys.path.insert(0, str(REPO / "scripts" / "pets"))
from slice_doubao_pet import build_pet  # noqa: E402


def crop_habitat(pet_id: str, src: Path) -> None:
    im = Image.open(src).convert("RGB")
    w, h = im.size
    a = np.asarray(im).astype(int)
    bright = (a[..., 0] > 200) & (a[..., 1] > 210) & (a[..., 2] > 215)
    rows = bright.sum(axis=1)
    card_top = next((y for y in range(h) if rows[y] > w * 0.5), int(h * 0.42))
    band = im.crop((0, 0, w, card_top))
    # 去左右黑边：豆包消息框图两侧常留黑色背景边。从左右向内扫，
    # 整列近黑（亮度<40 且不随场景变化）的列剥掉。
    ba = np.asarray(band).astype(int)
    lum = ba.mean(axis=(0, 2))  # 每列平均亮度
    dark = lum < 40
    left = 0
    while left < w // 3 and dark[left]:
        left += 1
    right = band.width - 1
    while right > band.width * 2 // 3 and dark[right]:
        right -= 1
    if left > 4 or band.width - 1 - right > 4:
        band = band.crop((left, 0, right + 1, band.height))
    band.save(DANMAKU / f"{pet_id}-habitat.png")
    print(f"[{pet_id}] habitat {band.size} (左裁{left}px 右裁{band.width - 1 - right if False else 0}px)")


def gen_icon(pet_id: str) -> None:
    sheet_path = REPO / "src" / "mkb_core" / "assets" / "pet" / pet_id / "jump-sheet.png"
    sheet = Image.open(sheet_path).convert("RGBA")
    cw, ch = sheet.width // 3, sheet.height // 3
    frame = sheet.crop((2 * cw, 2 * ch, 3 * cw, 3 * ch))  # 帧 8 = 站立待机
    ICON = 102
    bbox = frame.getchannel("A").getbbox()
    if bbox:
        frame = frame.crop(bbox)
    ratio = (ICON - 12) / max(frame.width, frame.height)
    fitted = frame.resize(
        (max(1, round(frame.width * ratio)), max(1, round(frame.height * ratio))),
        Image.Resampling.LANCZOS,
    )
    canvas = Image.new("RGBA", (ICON, ICON), (0, 0, 0, 0))
    canvas.paste(fitted, ((ICON - fitted.width) // 2, (ICON - fitted.height) // 2), fitted)
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    canvas.save(ICON_DIR / f"{pet_id}.png")
    canvas.save(ICON_DIR / f"{pet_id}.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
    print(f"[{pet_id}] icon done")


def main(argv: list[str]) -> None:
    targets = argv or list(PETS)
    ok, fail = [], []
    for pet_id in targets:
        cn = PETS[pet_id]
        frame_src = RESOURCE / f"{cn}.png"
        habitat_src = RESOURCE / f"{cn}_消息框.png"
        try:
            if not frame_src.is_file():
                raise SystemExit(f"缺帧图 {frame_src}")
            build_pet(pet_id, frame_src)
            if habitat_src.is_file():
                if pet_id == "simba":
                    print(f"[{pet_id}] 栖息地为手动指定新图，跳过重裁")
                else:
                    crop_habitat(pet_id, habitat_src)
            else:
                print(f"[{pet_id}] 无消息框图，跳过栖息地")
            gen_icon(pet_id)
            ok.append(pet_id)
        except Exception as e:
            print(f"[{pet_id}] 失败: {e}")
            fail.append((pet_id, str(e)))
    print(f"\n完成 {len(ok)}/{len(targets)}: {ok}")
    if fail:
        print(f"失败: {fail}")


if __name__ == "__main__":
    main(sys.argv[1:])
