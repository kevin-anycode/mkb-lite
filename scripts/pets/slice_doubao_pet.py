"""豆包宠物帧图 → 运行时精灵资产切片器（自适应布局）。

输入豆包生成的帧图（任意 N 帧：单行横条 / 3×3 九宫格，白底），
投影法定位每帧的包围盒，输出运行时需要的：
- <pet>/jump-sheet.png  3×3 网格（透明底，帧按 animate 映射补齐）
- <pet>/front.json + front-center/left/right.png  正面三姿态
- <pet>/bubble.png  气泡（用海豚同款）
- <pet>/drop-0/1/2.png  水珠（用海豚同款）

帧映射（9 帧骨架，对齐 pet_anim 的 IDLE/JUMP 语义）：
- 陆生物种用 LAND_JUMP_FRAMES=(0,1,2)，IDLE=8。
- 输入 N 帧：取前 3 帧填跳跃(0,1,2)，取代表姿态帧填 idle(8)，
  其余帧位 3-7 用重复/镜像补齐（陆生物种实际只用 0,1,2 和 8，其余不读）。
- 正面三姿态（center/left/right）：从输入帧里挑一张正面或最接近正面的帧
  裁出，center 用该帧，left/right 用水平偏移裁切近似（不够再镜像）。

布局自适应：
- w > h*1.6 视为横条（N 列）；
- 否则 3×3 网格（每行剔除最左中文标注列 x<100）。
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[2]
PET_ROOT = REPO / "src" / "mkb_core" / "assets" / "pet"
DOLPHIN_DIR = PET_ROOT / "dolphin"

# 运行时目标尺寸（对齐 PetAssets：cell_w=width//3, cell_h=height//3）
CELL_W, CELL_H = 400, 372  # 3×3 → sheet 1200×1116（与海豚 jump-sheet 同尺寸）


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


def _fg_mask(sheet: Image.Image, thr: int = 40) -> np.ndarray:
    a = np.asarray(sheet.convert("RGB")).astype(int)
    corners = np.concatenate(
        [a[:8, :8].reshape(-1, 3), a[:8, -8:].reshape(-1, 3),
         a[-8:, :8].reshape(-1, 3), a[-8:, -8:].reshape(-1, 3)]
    )
    bg = np.median(corners, axis=0)
    return np.abs(a - bg).sum(axis=2) > thr


def detect_frames(sheet: Image.Image) -> list[tuple[int, int, int, int]]:
    """小核连通域：每只动物（和它的气泡）各自独立成块。

    气泡（悬空白底黑描边）是独立块，会在 crop_transparent 的碎屑过滤里
    被清掉——「啊」是原画对叫喊帧的表达，但作为宠物贴图必须去掉（运行时
    悬停有自己的菜单卡片）。过滤后每帧只剩动物本体。
    返回按阅读顺序（先上后下、先左后右）排列的包围盒。
    """
    import cv2

    mask = _fg_mask(sheet).astype("uint8")
    h, w = mask.shape
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    num, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    min_area = (w * h) * 0.004
    raw = []
    for i in range(1, num):
        x, y, bw, bh, area = stats[i]
        if area < min_area:
            continue
        raw.append((int(x), int(y), int(x + bw), int(y + bh)))
    # 巨块切分：脚下地面阴影把多只动物连成一块（宽 > 画面 45% 时嫌疑）。
    # 在块内按列前景密度找「贯穿空隙列」切开。
    boxes = []
    for x0, y0, x1, y1 in raw:
        if x1 - x0 <= w * 0.45:
            boxes.append((x0, y0, x1, y1))
            continue
        sub = mask[y0:y1, x0:x1]
        # 列占用率 < 8% 视为空隙（允许阴影残丝的零星像素），动物列通常 >20%
        col_ratio = sub.mean(axis=0)
        col_occupied = col_ratio > 0.08
        segs = []
        s = None
        for i, v in enumerate(col_occupied):
            if v and s is None:
                s = i
            elif not v and s is not None:
                if i - s >= (x1 - x0) * 0.05:  # 段太窄（阴影残丝）丢弃
                    segs.append((x0 + s, x0 + i))
                s = None
        if s is not None and (x1 - x0) - s >= (x1 - x0) * 0.05:
            segs.append((x0 + s, x1))
        if len(segs) > 1:
            for sx0, sx1 in segs:
                boxes.append((sx0, y0, sx1, y1))
        else:
            boxes.append((x0, y0, x1, y1))
    boxes.sort(key=lambda b: (b[1] // max(1, h // 3), b[0]))
    return boxes


def crop_transparent(sheet: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    """裁一帧并转透明：边缘洪水填充去背景，保留主体内部浅色像素。

    浅色动物（羊驼/白兔）的奶白肚皮与白色背景同色，全局键色会误抠身体；
    改为从边缘向内的背景连通域填充——只有与画面边缘相连的背景色才透明，
    主体内部封闭区域（肚皮、脸部浅色）完整保留。
    """
    import cv2 as _cv2

    x0, y0, x1, y1 = box
    frame = sheet.crop((x0, y0, x1, y1)).convert("RGB")
    arr = np.asarray(frame).astype(int)
    h, w = arr.shape[:2]
    corners = np.concatenate(
        [arr[:6, :6].reshape(-1, 3), arr[:6, -6:].reshape(-1, 3),
         arr[-6:, :6].reshape(-1, 3), arr[-6:, -6:].reshape(-1, 3)]
    )
    bg = np.median(corners, axis=0)
    dist_bg = np.abs(arr - bg).sum(axis=2)
    # 候选背景（阈值 120 穿过腿间窄缝的抗锯齿墙）。防渗漏：先识别前景障碍
    # （dist>90，含细轮廓线），膨胀 2px 堵住轮廓线上的抗锯齿缺口，再在加固
    # 图上做边缘 flood-fill——细耳廓线（2-4px）也能挡住填充，浅色耳廓内部
    # 的白不再被啃掉。
    obstacle = (dist_bg > 90).astype("uint8")
    obstacle = _cv2.dilate(obstacle, np.ones((5, 5), np.uint8))
    same = (dist_bg <= 120) & (obstacle == 0)
    # 从四边做洪水填充，标记「与边缘连通的背景」
    visited = np.zeros((h, w), dtype=bool)
    stack = []
    for xx in range(w):
        for yy in (0, h - 1):
            if same[yy, xx] and not visited[yy, xx]:
                stack.append((yy, xx))
    for yy in range(h):
        for xx in (0, w - 1):
            if same[yy, xx] and not visited[yy, xx]:
                stack.append((yy, xx))
    while stack:
        yy, xx = stack.pop()
        if visited[yy, xx] or not same[yy, xx]:
            continue
        visited[yy, xx] = True
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = yy + dy, xx + dx
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and same[ny, nx]:
                stack.append((ny, nx))
    # 背景=边缘连通的 same 区域；其余全部保留为不透明
    alpha = np.where(visited, 0, 255).astype("uint8")

    # 帧内碎屑过滤 v2：只删「既小又远离主体」的游离笔触（如兔子右侧的
    # 孤立耳朵碎片）。断开的耳朵/尾巴虽然像素不连通，但紧贴主体外扩框，
    # 属于同一动物，必须保留——所以判定要同时满足：面积 < 主体 25%，
    # 且该块外扩 8px 后仍与主体框无接触。
    if (alpha > 0).any():
        n_frag, lab_frag, stats_frag, _ = _cv2.connectedComponentsWithStats(
            (alpha > 0).astype("uint8"), 8
        )
        if n_frag > 2:  # 0=背景，1=最大主体，2+=候选碎屑
            areas = stats_frag[1:, 4]
            main_idx = 1 + int(np.argmax(areas))
            main_area = int(stats_frag[main_idx][4])
            mx, my, mw, mh = (
                int(stats_frag[main_idx][0]), int(stats_frag[main_idx][1]),
                int(stats_frag[main_idx][2]), int(stats_frag[main_idx][3]),
            )
            for i in range(1, n_frag):
                if i == main_idx:
                    continue
                fx, fy, fw2, fh2, farea = stats_frag[i]
                if farea >= main_area * 0.25:
                    continue  # 大块不删（可能是断开的耳朵/尾巴）
                # 形状判定：豆包噪点是细长条（长宽比>3）或极小块；动物的
                # 断开部分（耳朵/尾巴尖）接近椭圆，长宽比 <= 3
                aspect = max(fw2, fh2) / max(1, min(fw2, fh2))
                tiny = farea < 3000  # 极小块直接算碎屑
                if tiny or aspect > 3:
                    alpha[lab_frag == i] = 0

    # 双腿间/臂弯封闭白腔清除（实测校准版）：这类腔是豆包把背景白画进了
    # 两腿之间。判定全部来自实测（树懒腿间腔=1705px@y0.85、53x43 小块）：
    # 1. 颜色与背景高度一致（±60 求和——覆盖背景渐变和抗锯齿过渡）；
    # 2. 块在身体下半部（中心 y > 帧高 55%）——腿间/脚下位置；
    # 3. 块小（< 帧面积 5%——企鹅白肚皮占 25%+，不会被命中）；
    # 4. 不接触帧边缘（接边的归 flood-fill 管）。
    # 企鹅白肚皮：中心 y≈0.45、面积 8%+，三条全不满足，安全保留。
    dist_bg = np.abs(arr - bg).sum(axis=2)
    candidate = (dist_bg <= 60) & (alpha > 0)
    if candidate.any():
        n_cav, lab_cav, st_cav, _ = _cv2.connectedComponentsWithStats(
            candidate.astype("uint8"), 8
        )
        fh, fw = alpha.shape
        ys = np.where((alpha > 0).any(axis=1))[0]
        body_top = int(ys.min()) if len(ys) else 0
        body_h = max(1, int(ys.max()) - body_top)
        for i in range(1, n_cav):
            x, y, bw, bh, area = st_cav[i]
            if area < max(80, (fh * fw) * 0.002):
                continue
            if x <= 1 or y <= 1 or x + bw >= fw - 1 or y + bh >= fh - 1:
                continue
            center_y = (y + bh / 2 - body_top) / body_h  # 0=身体顶 1=身体底
            if center_y < 0.55:
                continue  # 上半部的白色块是脸/肚皮，不碰
            if area > (fh * fw) * 0.05:
                continue  # 大白区是身体（肚皮），不碰
            alpha[lab_cav == i] = 0

    rgba = frame.convert("RGBA")
    rgba.putalpha(Image.fromarray(alpha))
    bbox = rgba.getchannel("A").getbbox()
    if not bbox:
        # 防渗漏屏障偶尔把整帧判成背景（贴地紧凑帧）：回退为原样不透明，
        # 宁可有轻微底色也不出空帧。
        rgba.putalpha(Image.new("L", alpha.shape[::-1], 255))
        bbox = (0, 0, frame.width, frame.height)
    rgba = rgba.crop(bbox)
    return rgba


def fit_cell(frame: Image.Image) -> Image.Image:
    """等比缩放进 CELL 并底部居中（与海豚帧的对齐方式一致：贴底）。"""
    ratio = min((CELL_W - 16) / frame.width, (CELL_H - 8) / frame.height)
    fitted = frame.resize(
        (max(1, round(frame.width * ratio)), max(1, round(frame.height * ratio))),
        Image.Resampling.LANCZOS,
    )
    cell = Image.new("RGBA", (CELL_W, CELL_H), (0, 0, 0, 0))
    cell.paste(fitted, ((CELL_W - fitted.width) // 2, CELL_H - fitted.height), fitted)
    return cell


def build_pet(pet_id: str, src: Path) -> None:
    sheet = Image.open(src)
    boxes = detect_frames(sheet)
    n = len(boxes)
    if n < 3:
        raise SystemExit(f"{pet_id}: 只检测到 {n} 帧（至少 3）")
    print(f"[{pet_id}] 检测到 {n} 帧，布局 box0={boxes[0]}")

    frames = [crop_transparent(sheet, b) for b in boxes]

    # 干净帧筛选：帧内最大连通域占比 > 92% 才算单只动物帧。粘连帧
    # （两只动物/动物+气泡）不用于跳跃/待机/正面任何一个位置。
    import cv2 as _cv2b

    def _clean(i: int) -> bool:
        a = np.asarray(frames[i])
        m = (a[..., 3] > 0).astype("uint8")
        n, _, st, _ = _cv2b.connectedComponentsWithStats(m, 8)
        if n <= 2:
            return True
        areas = sorted((int(st[j][4]) for j in range(1, n)), reverse=True)
        return areas[0] >= sum(areas) * 0.92

    clean_idx = [i for i in range(len(frames)) if _clean(i)]
    if len(clean_idx) < 3:
        clean_idx = list(range(len(frames)))  # 兜底：全脏时沿用原序
    cells = [fit_cell(f) for f in frames]

    # 帧语义（用户定规）：干净帧的前 3 = 跳跃(0,1,2)；后续 3 = 摸头(正面)。
    # 待机 = 干净帧里最直立的（高宽比最大）。粘连帧（双只/带气泡）全避开。
    jump_src = clean_idx[:3]
    rest = clean_idx[3:]
    pat_src = (rest[:3] if len(rest) >= 3 else clean_idx[-3:]) or clean_idx[:3]

    def _upright(i: int) -> float:
        f = frames[i]
        return f.height / max(1, f.width)
    idle_idx = max(clean_idx, key=_upright)

    out_dir = PET_ROOT / pet_id
    out_dir.mkdir(parents=True, exist_ok=True)
    sheet_out = Image.new("RGBA", (CELL_W * 3, CELL_H * 3), (0, 0, 0, 0))
    # 9 帧骨架：0,1,2=跳跃（干净帧）；8=待机(站立帧)；3-7 用站立帧补齐
    for slot in range(9):
        if slot < 3:
            src_cell = cells[jump_src[slot]]
        else:
            src_cell = cells[idle_idx]
        sheet_out.paste(src_cell, ((slot % 3) * CELL_W, (slot // 3) * CELL_H), src_cell)
    sheet_out.save(out_dir / "jump-sheet.png")

    # 正面三姿态（摸头循环 face=0/1/2）：干净帧的后 3 个
    for face, name in enumerate(("front-center.png", "front-left.png", "front-right.png")):
        src_cell = cells[pat_src[face % len(pat_src)]]
        src_cell.save(out_dir / name)
    (out_dir / "front.json").write_text(json.dumps({
        "poses": {
            "center": {"file": "front-center.png", "mouth": [0.5, 0.45]},
            "left": {"file": "front-left.png", "mouth": [0.42, 0.45]},
            "right": {"file": "front-right.png", "mouth": [0.58, 0.45]},
        }
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    # 气泡与水珠复用海豚（海洋点缀通用于所有宠物）
    for name in ("bubble.png", "drop-0.png", "drop-1.png", "drop-2.png"):
        src_file = DOLPHIN_DIR / name
        if src_file.is_file():
            shutil.copyfile(src_file, out_dir / name)

    print(f"[{pet_id}] -> {out_dir} (jump-sheet/front.json/bubble)")


LABELS = {
    "simba": "辛巴",
    "marmot": "土拨鼠",
    "bunny": "垂耳兔",
    "fennec": "大耳狐",
    "penguin": "小企鹅",
    "raccoon": "小浣熊",
    "redpanda": "小熊猫",
    "alpaca": "小羊驼",
    "koala": "小考拉",
    "leopard": "小花豹",
    "mole": "小鼹鼠",
    "honeybadger": "平头哥",
    "sloth": "树懒",
}


def main(argv: list[str]) -> None:
    if len(argv) != 2:
        raise SystemExit("用法: slice_doubao_pet.py <pet_id> <豆包帧图路径>")
    pet_id, src = argv
    build_pet(pet_id, Path(src))


if __name__ == "__main__":
    main(sys.argv[1:])
