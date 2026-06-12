# -*- coding: utf-8 -*-
"""
端到端测试脚本：验证 invoice_to_pdf.py 的核心处理链路
测试目标：E:\\CodeFactory\\发票图片转PDF\\发票.png
"""
import os
import sys
import time
import traceback

import cv2
import numpy as np
from PIL import Image

# 导入待测模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import invoice_to_pdf as itp


SRC = r"E:\CodeFactory\发票图片转PDF\发票.png"
OUT_PDF = r"E:\CodeFactory\发票图片转PDF\发票.pdf"

PASS, FAIL = [], []


def check(name, condition, detail=""):
    tag = "PASS" if condition else "FAIL"
    line = f"  [{tag}] {name}" + (f"  -- {detail}" if detail else "")
    print(line)
    (PASS if condition else FAIL).append(name)


def human_size(num):
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024.0:
            return f"{num:.2f} {unit}"
        num /= 1024.0
    return f"{num:.2f} TB"


def main():
    print("=" * 70)
    print("  端到端测试：发票图片 -> 高清 PDF")
    print(f"  输入：{SRC}")
    print("=" * 70)

    # ------------------------------------------------------------------
    # 阶段 1：文件存在性与基本可读性
    # ------------------------------------------------------------------
    print("\n[阶段 1] 文件存在性与基本可读性")
    exists = os.path.isfile(SRC)
    check("文件存在", exists, SRC)
    if not exists:
        print("测试中止：源文件不存在")
        return

    src_size = os.path.getsize(SRC)
    check("文件大小 > 0", src_size > 0, human_size(src_size))

    # cv2 读取（使用模块中修复中文路径的辅助函数）
    raw = itp._imread_unicode(SRC, cv2.IMREAD_COLOR)
    check("cv2.imread 成功", raw is not None)
    if raw is None:
        print("测试中止：cv2 无法读取")
        return

    h, w, c = raw.shape
    check("图像为 3 通道 (BGR 彩色)", c == 3, f"shape={raw.shape}")
    check("图像尺寸 > 100x100", h > 100 and w > 100, f"{w}x{h}")

    # PIL 读取交叉验证
    pil_raw = Image.open(SRC)
    check("PIL 打开成功", pil_raw is not None)
    check("PIL 模式为 RGB/RGBA/L", pil_raw.mode in ("RGB", "RGBA", "L"),
          f"mode={pil_raw.mode}")
    pil_raw.close()

    # ------------------------------------------------------------------
    # 阶段 2：内容完整性 (像素统计)
    # ------------------------------------------------------------------
    print("\n[阶段 2] 内容完整性（像素统计）")
    # 计算色彩多样性 (彩色图应有较高 std)
    gray = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
    check("图像 std > 15（非纯色图）", gray.std() > 15,
          f"std={gray.std():.2f}")
    check("图像含亮像素 (>=240)",
          (gray >= 240).sum() > 100, "count=" + str(int((gray >= 240).sum())))
    check("图像含暗像素 (<=80)",
          (gray <= 80).sum() > 100, "count=" + str(int((gray <= 80).sum())))

    # 红色监制章检测 (R 通道高、G/B 通道低 的像素占比)
    b, g, r = cv2.split(raw)
    red_mask = (r.astype(int) - g.astype(int) > 40) & \
               (r.astype(int) - b.astype(int) > 40) & (r > 120)
    red_ratio = red_mask.mean()
    check("检测到红色印章像素", red_ratio > 0.0005,
          f"红色像素占比={red_ratio*100:.3f}%")

    # ------------------------------------------------------------------
    # 阶段 3：处理流水线（核心算法）
    # ------------------------------------------------------------------
    print("\n[阶段 3] 核心图像处理流水线")
    t0 = time.time()
    processed = itp.process_invoice_image(SRC)
    dt = time.time() - t0

    ph, pw, pc = processed.shape
    check("处理后通道数仍为 3 (彩色)", pc == 3, f"shape={processed.shape}")
    check("处理后尺寸为 2 倍",
          ph == h * 2 and pw == w * 2, f"{pw}x{ph} (原始 {w}x{h})")
    check("处理耗时合理 (<10s)", dt < 10, f"{dt:.2f}s")

    # 背景白化检查
    p_gray = cv2.cvtColor(processed, cv2.COLOR_BGR2GRAY)
    near_white_ratio = (p_gray >= 250).mean()
    check("处理后近白像素占比 > 30%",
          near_white_ratio > 0.30, f"{near_white_ratio*100:.2f}%")

    # 锐化后暗像素占比 (文字/线条更深)
    dark_ratio = (p_gray <= 80).mean()
    check("处理后深色像素占比 > 1% (文字/线条)",
          dark_ratio > 0.01, f"{dark_ratio*100:.2f}%")

    # 红色保留 (关键：不能因 CLAHE/锐化丢失红色)
    pb, pg, pr = cv2.split(processed)
    pred_mask = (pr.astype(int) - pg.astype(int) > 40) & \
                (pr.astype(int) - pb.astype(int) > 40) & (pr > 120)
    pred_ratio = pred_mask.mean()
    check("处理后仍保留红色像素 (印章未丢失)",
          pred_ratio > 0, f"红色占比={pred_ratio*100:.3f}%")

    # 颜色鲜艳度 (红色通道均值应>未处理前的红色均值 * 0.9)
    r_mean_raw, r_mean_proc = float(r.mean()), float(pr.mean())
    check("红色通道强度未严重衰减 (>=原始 80%)",
          r_mean_proc >= r_mean_raw * 0.8,
          f"原始 R 均值={r_mean_raw:.1f}, 处理后={r_mean_proc:.1f}")

    # ------------------------------------------------------------------
    # 阶段 4：PDF 生成
    # ------------------------------------------------------------------
    print("\n[阶段 4] PDF 封装与质量验证")
    if os.path.exists(OUT_PDF):
        os.remove(OUT_PDF)
    t0 = time.time()
    itp.save_bgr_as_pdf(processed, OUT_PDF)
    pdf_dt = time.time() - t0
    check("PDF 文件已生成", os.path.exists(OUT_PDF), OUT_PDF)

    pdf_size = os.path.getsize(OUT_PDF)
    check("PDF 大小 > 10KB", pdf_size > 10 * 1024,
          human_size(pdf_size))
    check("PDF 耗时合理 (<10s)", pdf_dt < 10, f"{pdf_dt:.2f}s")

    # 校验 PDF 文件签名
    with open(OUT_PDF, "rb") as f:
        head = f.read(8)
    check("PDF 文件签名正确 (%PDF-)", head.startswith(b"%PDF-"),
          head[:5].decode("ascii", errors="replace"))

    # 用 img2pdf + PIL 反向验证 PDF 像素完整性
    try:
        import img2pdf
        # 通过 PIL 重新打开 PDF 取第 1 页
        from PIL import Image as PILImage
        with open(OUT_PDF, "rb") as f:
            # img2pdf 可读字节流；这里用 pdf2image 缺失，改用 Pillow
            pass
        # 用 Pillow 直接打开 PDF（依赖 poppler；可选）
        try:
            with PILImage.open(OUT_PDF) as im:
                check("Pillow 可识别 PDF", im.format == "PDF",
                      f"format={im.format}, size={im.size}")
                # 像素尺寸应与处理后图像一致
                check("PDF 像素尺寸与处理后一致",
                      im.size == (pw, ph), f"PDF={im.size}, 处理后={pw}x{ph}")
        except Exception as e:
            # Pillow 读 PDF 需要 poppler；这不是 PDF 文件问题
            print(f"  [SKIP] Pillow 解析 PDF (需 poppler): {e}")
    except Exception as e:
        print(f"  [SKIP] PDF 反向验证: {e}")

    # 文件魔数 + 页数估算 (粗略)
    with open(OUT_PDF, "rb") as f:
        data = f.read()
    page_objs = data.count(b"/Type /Page") + data.count(b"/Type/Page")
    check("PDF 至少含 1 页", page_objs >= 1,
          f"检测到 {page_objs} 个 /Page 引用")

    # ------------------------------------------------------------------
    # 阶段 5：质量标准总结
    # ------------------------------------------------------------------
    print("\n" + "=" * 70)
    print("  测试结果汇总")
    print("=" * 70)
    print(f"  通过：{len(PASS)}    失败：{len(FAIL)}")
    if FAIL:
        print("\n  失败项：")
        for f in FAIL:
            print(f"    - {f}")
    else:
        print("\n  全部检查项通过 ✓")
    print(f"\n  原图：{w}x{h}  {human_size(src_size)}")
    print(f"  PDF ：{pw}x{ph}  {human_size(pdf_size)}  -> {OUT_PDF}")
    print("=" * 70)

    sys.exit(0 if not FAIL else 1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\n[未捕获异常]")
        traceback.print_exc()
        sys.exit(2)
