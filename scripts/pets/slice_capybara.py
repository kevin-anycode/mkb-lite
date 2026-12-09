"""从用户提供的豆包 AI 九宫格原图切出卡皮巴拉运行时精灵表。

原图：3 行 × 3 列（原地跑动 / 跳跃 / 摸头晃动），米白底。
本脚本只做：网格切片 → 逐格居中裁剪 → 白底转透明 → 拼 3×3 表，
不修改任何造型。输出：
- src/mkb_core/assets/pet/danmaku/capybara.png（运行时 3×3）
- E:/mkb/.artifacts/pets/capybara_sheet.png（放大预览）
- E:/mkb/.artifacts/pets/capybara_{run,jump,pat}.gif（动态预览）
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

SRC = Path(
    "C:/Users/asus/.zcode/cli/image-cache/sess_6f49c6f8-8efc-4fae-96e4-531e92e0e335/"
    "image-d2645c31e1a6fa8681eaf31df7bdb772.png"
)
REPO = Path(__file__).resolve().parents[2]
OUT_DIR = REPO / "src" / "mkb_core" / "assets" / "pet" / "danmaku"
PREVIEW_DIR = REPO.parent / ".artifacts" / "pets"

ROWS, COLS = 3, 3
CELL = 96          # 运行时单帧尺寸
GROUPS = {
    "run": (0, 1, 2, 130),
    "jump": (3, 4, 5, 150),
    "pat": (6, 7, 8, 220),
}


def key_color_to_alpha(img: Image.Image, tol: int = 12) -> Image.Image:
    """把四角采样的背景色变透明（豆包底是均匀米白，简单键色即可）。"""
    rgba = img.convert("RGBA")
    px = rgba.load()
    corners = [px[0, 0], px[rgba.width - 1, 0], px[0, rgba.height - 1], px[rgba.width - 1, rgba.height - 1]]
    bg = corners[0]
    for y in range(rgba.height):
        for x in range(rgba.width):
            r, g, b, _ = px[x, y]
            if abs(r - bg[0]) <= tol and abs(g - bg[1]) <= tol and abs(b - bg[2]) <= tol:
                px[x, y] = (r, g, b, 0)
    return rgba


def detect_cells(sheet: Image.Image):
    """投影定位 9 个动物格子，返回 [(x0,y0,x1,y1), ...] 行优先。

    这张图每行有 4 个前景列带：最左是中文行标注（x<100），其余 3 个才是
    动物；行带取投影显著的三段（跳过标注与行间阴影小带）。这里直接按
    「列带宽度>60 才算动物、行带高度>80 才算动物行」过滤，稳。
    """
    import numpy as np

    a = np.asarray(sheet.convert("RGB")).astype(int)
    corners = np.concatenate(
        [
            a[:8, :8].reshape(-1, 3), a[:8, -8:].reshape(-1, 3),
            a[-8:, :8].reshape(-1, 3), a[-8:, -8:].reshape(-1, 3),
        ]
    )
    bg = np.median(corners, axis=0)
    mask = np.abs(a - bg).sum(axis=2) > 40

    def bands(proj: np.ndarray, min_len: int) -> list[tuple[int, int]]:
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

    cells = []
    for r0, r1 in bands(mask.sum(axis=1), 80):
        row_mask = mask[r0:r1]
        col_bands = [b for b in bands(row_mask.sum(axis=0), 60) if b[0] > 100]
        if len(col_bands) != 3:
            raise SystemExit(f"行 {r0}-{r1} 检出 {len(col_bands)} 个动物列带（应为 3）：{col_bands}")
        for c0, c1 in col_bands:
            cells.append((c0, r0, c1, r1))
    if len(cells) != 9:
        raise SystemExit(f"共检出 {len(cells)} 个格子（应为 9）")
    return cells


def main() -> None:
    sheet_src = Image.open(SRC)
    frames: list[Image.Image] = []
    for x0, y0, x1, y1 in detect_cells(sheet_src):
        cell = sheet_src.crop((x0, y0, x1, y1))
        cell = key_color_to_alpha(cell)
        bbox = cell.getchannel("A").getbbox()
        if bbox:
            cell = cell.crop(bbox)
        side = max(cell.width, cell.height)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(cell, ((side - cell.width) // 2, (side - cell.height) // 2))
        frames.append(canvas.resize((CELL, CELL), Image.Resampling.LANCZOS))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGBA", (CELL * COLS, CELL * ROWS), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        sheet.paste(f, ((i % COLS) * CELL, (i // COLS) * CELL))
    out_path = OUT_DIR / "capybara.png"
    sheet.save(out_path)

    meta_path = OUT_DIR / "pets.json"
    meta: dict[str, object] = {}
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["capybara"] = {
        "label": "卡皮巴拉",
        "source": "doubao-2026-11-09",
        "groups": {
            k: {"frames": list(v[:3]), "frame_ms": v[3]} for k, v in GROUPS.items()
        },
        "cell": CELL,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # 预览：放大 3×3 + 三只 GIF
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    show = CELL * 2
    pad = 8
    board = Image.new("RGB", (pad + COLS * (show + pad), pad + ROWS * (show + pad)), (250, 248, 244))
    for i, f in enumerate(frames):
        big = f.resize((show, show), Image.Resampling.NEAREST)
        board.paste(
            big,
            (pad + (i % COLS) * (show + pad), pad + (i // COLS) * (show + pad)),
            big,
        )
    board.save(PREVIEW_DIR / "capybara_sheet.png")

    for key, (a, b, c, ms) in GROUPS.items():
        seq = [frames[i] for i in (a, b, c, b)]  # 来回循环
        gifs = []
        for f in seq:
            base = Image.new("RGB", f.size, (247, 245, 240))
            base.paste(f, (0, 0), f)
            gifs.append(base.convert("P", palette=Image.Palette.ADAPTIVE))
        gifs[0].save(
            PREVIEW_DIR / f"capybara_{key}.gif",
            save_all=True, append_images=gifs[1:], duration=ms, loop=0,
        )

    print(f"sheet={out_path}")
    print(f"preview={PREVIEW_DIR / 'capybara_sheet.png'}")
    print(f"gifs={PREVIEW_DIR}/capybara_run.gif,capybara_jump.gif,capybara_pat.gif")


if __name__ == "__main__":
    main()
