# -*- coding: utf-8 -*-
"""
generate_icon.py
================
赛博朋克霓虹风 (Cyberpunk Neon) 图标生成器.

设计规范:
  · 纯黑底色 (#000000)
  · 霓虹青 (#00F0FF) 虚线框: 数字化发票资产几何轮廓
  · 霓虹粉 (#FF007F) 激光折线: 代表"高清扫描与文件转换"横切
  · 中央 "PDF" 字: 粉, 像素风
  · 右上角 "HD" 字: 青, 像素风
  · 4 条横线: 模拟发票表格内容

输出:
  · icon.png (256x256 高保真 PNG)
  · icon.ico (多尺寸: 16, 32, 48, 64, 128, 256 — Windows 标准图标)
"""
import os
from PIL import Image, ImageDraw, ImageFont

OUT_PNG = r"E:\CodeFactory\发票图片转PDF\icon.png"
OUT_ICO = r"E:\CodeFactory\发票图片转PDF\icon.ico"

# ---- 调色板 (Cyberpunk Neon) ----
NEON_CYAN    = (0, 240, 255)       # #00F0FF — 数字化主色
NEON_PINK    = (255, 0, 127)       # #FF007F — 激光主色
NEON_MAGENTA = (255, 0, 255)       # #FF00FF — 辅助高光
BLACK        = (0, 0, 0)           # #000000 — 主底

# ---- 字体加载 (带 fallback) ----
def _load_font(size: int):
    """优先加载像素感强的等宽字体, 失败回退到默认."""
    prefer = (
        r"C:\Windows\Fonts\consolab.ttf",
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\lucon.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    )
    for path in prefer:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def render(size: int) -> Image.Image:
    """
    在 size×size 画布上绘制完整图标.
    同一函数用于 PNG 高保真 + ICO 多尺寸 (自适应缩放).
    """
    img = Image.new("RGBA", (size, size), BLACK + (255,))
    d = ImageDraw.Draw(img, "RGBA")

    # ---- 1) 画布比例 ----
    pad = int(size * 0.14)            # 外边距
    bx0, by0, bx1, by1 = pad, pad, size - pad, size - pad
    cw = max(2, size // 64)           # 描边粗细 (64x64 → 1px, 256x256 → 4px)
    line_w = max(1, size // 96)       # 内部细线

    # ---- 2) 内部 4 条横线 (模拟发票表格内容) ----
    inner_top = by0 + int(size * 0.10)
    inner_bot = by1 - int(size * 0.10)
    for i in range(1, 5):
        y = inner_top + (inner_bot - inner_top) * i // 5
        d.line(
            [(bx0 + int(size * 0.05), y), (bx1 - int(size * 0.05), y)],
            fill=(*NEON_CYAN, 90),
            width=line_w,
        )

    # ---- 3) 青色虚线框 (发票轮廓) ----
    dash_len = max(4, size // 20)
    gap_len  = max(3, size // 50)
    # 顶边
    x = bx0
    while x < bx1:
        d.line([(x, by0), (min(x + dash_len, bx1), by0)], fill=NEON_CYAN, width=cw)
        x += dash_len + gap_len
    # 底边
    x = bx0
    while x < bx1:
        d.line([(x, by1 - cw + 1), (min(x + dash_len, bx1), by1 - cw + 1)], fill=NEON_CYAN, width=cw)
        x += dash_len + gap_len
    # 左边
    y = by0
    while y < by1:
        d.line([(bx0, y), (bx0, min(y + dash_len, by1))], fill=NEON_CYAN, width=cw)
        y += dash_len + gap_len
    # 右边
    y = by0
    while y < by1:
        d.line([(bx1 - cw + 1, y), (bx1 - cw + 1, min(y + dash_len, by1))], fill=NEON_CYAN, width=cw)
        y += dash_len + gap_len

    # ---- 4) 粉色激光折线 (Z 形横切) ----
    z_w = max(3, size // 40)
    z1 = (bx0 - 8, int(size * 0.82))
    z2 = (int(size * 0.40), int(size * 0.26))
    z3 = (int(size * 0.62), int(size * 0.66))
    z4 = (bx1 + 8, int(size * 0.38))
    d.line([z1, z2, z3, z4], fill=NEON_PINK, width=z_w, joint="curve")
    # 端点光斑 (激光点)
    spot_r = max(2, size // 32)
    for px, py in (z1, z2, z3, z4):
        d.ellipse(
            [px - spot_r, py - spot_r, px + spot_r, py + spot_r],
            fill=NEON_PINK,
        )
        # 外圈晕染
        d.ellipse(
            [px - spot_r * 2, py - spot_r * 2, px + spot_r * 2, py + spot_r * 2],
            fill=(*NEON_PINK, 80),
        )

    # ---- 5) 中央 "PDF" 字 (粉色, 像素感字体) ----
    pdf_size = int(size * 0.22)
    pdf_font = _load_font(pdf_size)
    pdf_text = "PDF"
    pbb = d.textbbox((0, 0), pdf_text, font=pdf_font)
    ptw, pth = pbb[2] - pbb[0], pbb[3] - pbb[1]
    ptx = (size - ptw) // 2 - pbb[0]
    pty = int(size * 0.44) - pbb[1]
    d.text((ptx, pty), pdf_text, fill=NEON_PINK, font=pdf_font)

    # ---- 6) 右上角 "HD" 角标 (青色) ----
    hd_size = int(size * 0.11)
    hd_font = _load_font(hd_size)
    hd_text = "HD"
    hbb = d.textbbox((0, 0), hd_text, font=hd_font)
    htw, hth = hbb[2] - hbb[0], hbb[3] - hbb[1]
    hx = size - htw - int(size * 0.06) - hbb[0]
    hy = int(size * 0.05) - hbb[1]
    d.text((hx, hy), hd_text, fill=NEON_CYAN, font=hd_font)

    return img


def main():
    # ---- 1) 高保真 PNG (256x256) ----
    big = render(256)
    big.save(OUT_PNG, "PNG", optimize=True)
    print(f"[OK] PNG  256x256  -> {OUT_PNG}")

    # ---- 2) 多尺寸 ICO (Windows 标准) ----
    # Pillow: sizes 参数会自动从大图 resize 出所有尺寸, 比 append_images 更可靠
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    big_256 = render(256)
    big_256.save(OUT_ICO, format="ICO", sizes=sizes)
    print(f"[OK] ICO  {', '.join(f'{s[0]}x{s[1]}' for s in sizes)}  -> {OUT_ICO}")
    print(f"[OK] File size: PNG={os.path.getsize(OUT_PNG)}B  ICO={os.path.getsize(OUT_ICO)}B")


if __name__ == "__main__":
    main()
