"""宠物衣柜效果图生成（开发期一次性脚本，产物仅供设计评审）。

画两类图（输出到 E:/mkb/.artifacts/pets/design/）：
1. mockup_<pet>.png —— 桌面右下角实景效果图：Win11 风桌面 + 任务栏 +
   宠物悬浮窗（1:1 真实布局）+ 每日一句卡片；
2. lineup.png —— 10 只宠物全家福一览（选型对比用）。

复用 generate_pet_sprites.py 的物种绘制函数；还没实现画法的物种给
「同风格占位形象」（圆滚滚身体 + 该物种配色），保证能提前看阵容。

用法：``.venv/Scripts/python.exe scripts/pets/design_mockups.py``
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_pet_sprites as g  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

OUT_DIR = Path(__file__).resolve().parents[3] / ".artifacts" / "pets" / "design"

# 设计稿阵容：id →（名字，配色板；还没画完的物种用占位画法）
LINEUP: list[tuple[str, str, dict[str, tuple[int, int, int]]]] = [
    ("dolphin", "海豚·波波（默认免费）", {
        "body": (79, 196, 236), "body_dark": (23, 144, 198),
        "belly": (221, 243, 252), "eye": (18, 59, 92), "blush": (255, 159, 168),
        "limb": (18, 134, 185),
    }),
    ("capybara", "卡皮巴拉", g.CAPYBARA),
    ("cat", "橘猫", {
        "body": (245, 208, 100), "body_dark": (217, 169, 63),
        "belly": (253, 243, 215), "eye": (61, 46, 30), "blush": (240, 154, 154),
        "limb": (217, 169, 63),
    }),
    ("shiba", "柴犬", {
        "body": (235, 178, 108), "body_dark": (198, 138, 74),
        "belly": (250, 238, 220), "eye": (59, 35, 20), "blush": (233, 152, 128),
        "limb": (198, 138, 74),
    }),
    ("bunny", "垂耳兔", {
        "body": (236, 228, 222), "body_dark": (196, 182, 174),
        "belly": (250, 246, 243), "eye": (52, 42, 40), "blush": (240, 170, 165),
        "limb": (196, 182, 174),
    }),
    ("fox", "小狐狸", {
        "body": (240, 148, 82), "body_dark": (206, 112, 52),
        "belly": (253, 236, 220), "eye": (59, 35, 20), "blush": (242, 160, 140),
        "limb": (206, 112, 52),
    }),
    ("panda", "熊猫", {
        "body": (246, 246, 242), "body_dark": (58, 58, 58),
        "belly": (252, 252, 250), "eye": (40, 40, 40), "blush": (238, 168, 168),
        "limb": (58, 58, 58),
    }),
    ("penguin", "企鹅", {
        "body": (52, 62, 74), "body_dark": (36, 44, 54),
        "belly": (250, 250, 248), "eye": (24, 28, 34), "blush": (238, 158, 158),
        "limb": (240, 168, 66),
    }),
    ("birb", "圆小鸟", {
        "body": (130, 202, 246), "body_dark": (86, 156, 210),
        "belly": (236, 248, 255), "eye": (26, 52, 74), "blush": (244, 170, 170),
        "limb": (240, 168, 66),
    }),
    ("turtle", "小海龟", {
        "body": (126, 188, 150), "body_dark": (86, 142, 110),
        "belly": (232, 244, 236), "eye": (34, 56, 44), "blush": (226, 168, 168),
        "limb": (86, 142, 110),
    }),
]


# ---------------------------------------------------------------- 占位画法


def draw_placeholder(pal: dict[str, tuple[int, int, int]]) -> Image.Image:
    """还没实现专属画法的物种：同风格占位（圆滚滚+豆豆眼+腮红）。

    只保证全家福能看阵容与配色；专属形象（耳朵/翅膀/龟壳等）在
    generate_pet_sprites.py 里逐只实现后自动替换。
    """
    c = g.Canvas()
    c.ellipse((26, 38, 78, 72), pal["body"])
    c.ellipse((34, 58, 72, 70), pal["belly"])
    c.ellipse((15, 44, 45, 68), pal["body"])
    c.circle(33, 50, 3.5, pal["eye"])
    c.circle(34.4, 48.6, 1.3, (255, 255, 255))
    c.ellipse((23, 56, 32, 61), pal["blush"])
    # 占位小圆耳（后续物种专属画法会替换）
    c.circle(24, 44, 4.4, pal["body_dark"])
    c.circle(42, 42, 4.4, pal["body_dark"])
    return c.downscale()


def draw_species(species_id: str) -> Image.Image:
    if species_id == "capybara":
        return g.draw_capybara(0)
    pal = dict(LINEUP[[x[0] for x in LINEUP].index(species_id)][2])
    if species_id == "dolphin":
        # 海豚没有 palette 套路：直接贴现有资产第 9 帧（待机帧）
        sheet = Image.open(
            Path(__file__).resolve().parents[2] / "src/mkb_core/assets/pet/jump-sheet.png"
        ).convert("RGBA")
        cell_w, cell_h = sheet.width // 3, sheet.height // 3
        frame = sheet.crop((2 * cell_w, 2 * cell_h, 3 * cell_w, 3 * cell_h))
        return frame
    return draw_placeholder(pal)


# ---------------------------------------------------------------- 效果图


def make_mockup(species_id: str, label: str) -> Path:
    """桌面右下角实景：1280x720 桌面 + 任务栏 + 宠物窗 + 一句卡。"""
    w, h = 1280, 720
    board = g_preview_desktop(w, h)
    d = ImageDraw.Draw(board)

    # 宠物窗：280x300 逻辑尺寸，右下角贴工作区（HIDE_MARGIN=20）
    win_w, win_h = 280, 300
    margin = 20
    win_x = w - win_w - margin
    win_y = h - 44 - win_h - margin  # 任务栏上方

    sprite = draw_species(species_id)
    # 宠物窗内：PET 区 200x186 位于右下，精灵 120px 见方居中摆放（近似 scale）
    pet_show = 150
    sprite_big = sprite.resize((pet_show, pet_show), Image.Resampling.LANCZOS)
    pet_cx = win_x + win_w - 100
    pet_cy = win_y + win_h - 100
    board.paste(sprite_big, (pet_cx - pet_show // 2, pet_cy - pet_show // 2), sprite_big)

    # 每日一句卡片（海豚头部上方）
    card_w, card_h = 210, 64
    card_x = pet_cx - card_w // 2
    card_y = pet_cy - pet_show // 2 - card_h - 14
    d.rounded_rectangle(
        [card_x, card_y, card_x + card_w, card_y + card_h], radius=12, fill=(223, 243, 252)
    )
    d.text((card_x + 14, card_y + 10), "波波说", fill=(14, 110, 153))
    d.text((card_x + 14, card_y + 32), "慢慢来，比较快。", fill=(23, 92, 128))

    # 左上角标注
    d.rounded_rectangle([18, 18, 18 + 238, 52], radius=8, fill=(15, 32, 48))
    d.text((30, 27), f"pet wardrobe / {species_id}", fill=(190, 226, 245))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"mockup_{species_id}.png"
    board.save(path)
    return path


def g_preview_desktop(w: int, h: int) -> Image.Image:
    """极简桌面背景：青蓝渐变 + 任务栏。"""
    board = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(board)
    top, bottom = (36, 96, 134), (14, 40, 62)
    for y in range(h):
        t = y / h
        d.line(
            [(0, y), (w, y)],
            fill=(
                round(top[0] + (bottom[0] - top[0]) * t),
                round(top[1] + (bottom[1] - top[1]) * t),
                round(top[2] + (bottom[2] - top[2]) * t),
            ),
        )
    bar_h = 44
    d.rectangle([0, h - bar_h, w, h], fill=(24, 28, 34))
    d.rectangle([0, h - bar_h, w, h - bar_h + 1], fill=(64, 74, 84))
    # 中央开始按钮占位 + 右侧托盘
    d.ellipse([w // 2 - 10, h - bar_h + 12, w // 2 + 10, h - bar_h + 32], fill=(70, 150, 200))
    d.rounded_rectangle([w - 130, h - bar_h + 8, w - 14, h - 10], radius=6, fill=(44, 50, 58))
    d.text((w - 118, h - bar_h + 15), "MKB", fill=(150, 176, 192))
    return board


# ---------------------------------------------------------------- 全家福


def make_lineup() -> Path:
    """10 只宠物一排对比图：格子 + 名字 + 免费/付费角标。"""
    pad = 18
    cell = 190
    label_h = 58
    width = pad + len(LINEUP) * (cell + pad) + pad
    height = pad + cell + label_h + pad + 46
    board = Image.new("RGB", (width, height), (248, 246, 242))
    d = ImageDraw.Draw(board)
    d.text((pad, height - 34), "MKB 宠物衣柜 · 10 只候选阵容（海豚默认免费，其余授权码解锁）",
           fill=(90, 90, 96))

    for i, (sid, label, _pal) in enumerate(LINEUP):
        x = pad + i * (cell + pad)
        y = pad
        # 卡片底
        d.rounded_rectangle([x, y, x + cell, y + cell], radius=14, fill=(255, 255, 255),
                            outline=(226, 222, 214), width=2)
        sprite = draw_species(sid)
        show = 128
        big = sprite.resize((show, show), Image.Resampling.LANCZOS)
        board.paste(big, (x + (cell - show) // 2, y + (cell - show) // 2 - 6), big)
        # 角标
        if sid == "dolphin":
            badge, badge_fg = "免费", (66, 148, 106)
        else:
            badge, badge_fg = "付费", (196, 126, 42)
        bx = x + cell - 52
        d.rounded_rectangle([bx, y + 10, bx + 42, y + 32], radius=10, fill=badge_fg)
        d.text((bx + 10, y + 14), badge, fill=(255, 255, 255))
        # 名字
        d.text((x + 12, y + cell + 8), label, fill=(60, 60, 66))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "lineup.png"
    board.save(path)
    return path


def main() -> None:
    lineup = make_lineup()
    print(f"lineup={lineup}")
    for sid, label, _ in LINEUP:
        path = make_mockup(sid, label)
        print(f"mockup={path}")


if __name__ == "__main__":
    main()
