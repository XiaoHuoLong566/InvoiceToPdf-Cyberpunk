# -*- coding: utf-8 -*-
"""
v2 GUI 工作流模拟测试：
  步骤 1：模拟拖拽/选择  →  提取默认 PDF 文件名
  步骤 2：模拟用户修改   →  校验 + 清洗
  步骤 3：模拟点击转换   →  调用核心算法 + img2pdf 写 PDF
"""
import os
import sys
import pikepdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import invoice_to_pdf as itp

SRC = r"E:\CodeFactory\发票图片转PDF\发票.png"
DIR = r"E:\CodeFactory\发票图片转PDF"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    print(f"  [{tag}] {name}" + (f"  -- {detail}" if detail else ""))
    (PASS if cond else FAIL).append(name)


# ===================================================================
# 模拟 GUI 的 _load_image + 用户改名 + on_convert_clicked 完整流程
# ===================================================================
print("=" * 70)
print("  v2 工作流模拟：拖拽 → 命名 → 转换")
print("=" * 70)

# --- 步骤 1：拖拽/选择后，自动提取默认 PDF 文件名 ---
print("\n[步骤 1] 加载图片 → 提取默认 PDF 文件名")
default_name = os.path.splitext(os.path.basename(SRC))[0]
check("默认文件名（无扩展名）已自动填入",
      default_name == "发票",
      f"default_name='{default_name}'")

# --- 步骤 2：用户在输入框中修改 ---
print("\n[步骤 2] 用户修改 → '广州文船重工_1000元'")
custom_name = "广州文船重工_1000元"
# 模拟 GUI 内部的清洗逻辑：剥扩展名 + 检查非法字符
base, ext = os.path.splitext(custom_name)
if ext.lower() in (".pdf", *itp.SUPPORTED_EXTS):
    custom_name = base
for ch in itp.INVALID_FILENAME_CHARS:
    assert ch not in custom_name, "非法字符"
check("用户输入清洗后文件名", custom_name == "广州文船重工_1000元",
      f"cleaned='{custom_name}'")

# 构造 PDF 路径（同级目录 + 自定义名 + .pdf）
pdf_path = os.path.join(os.path.dirname(SRC), custom_name + ".pdf")
check("PDF 保存路径 = 原图片同级目录",
      os.path.dirname(pdf_path) == os.path.dirname(SRC),
      f"path='{pdf_path}'")
check("PDF 文件名后缀为 .pdf", pdf_path.endswith(".pdf"))

# --- 步骤 3：用户点击转换 ---
print("\n[步骤 3] 点击转换 → 核心算法 + PDF 封装")
# 直接复用 invoice_to_pdf 暴露的核心函数（GUI _convert_worker 内部就是调它们）
bgr = itp.process_invoice_image(SRC)
check("process_invoice_image 返回彩色图",
      bgr.ndim == 3 and bgr.shape[2] == 3,
      f"shape={bgr.shape}")

# 写 PDF（覆盖模式，避开 Windows 文件占用测试前置 remove 的问题）
itp.save_bgr_as_pdf(bgr, pdf_path)
check("PDF 文件已生成", os.path.isfile(pdf_path), pdf_path)
check("PDF 文件签名正确",
      open(pdf_path, "rb").read(5) == b"%PDF-")

# 用 pikepdf 验证 PDF 结构
try:
    pdf = pikepdf.open(pdf_path)
    check("PDF 页数 = 1", len(pdf.pages) == 1, f"pages={len(pdf.pages)}")
    check("PDF 至少含 1 个图像资源",
          len(pdf.pages[0].Resources.get("/XObject", {})) >= 1)
    pdf.close()
except Exception as e:
    check("pikepdf 验证 PDF 结构", False, str(e))

# 验证文件名中含中文字符（兼容性）
check("PDF 文件名含中文字符", any('\u4e00' <= c <= '\u9fff' for c in os.path.basename(pdf_path)),
      f"filename='{os.path.basename(pdf_path)}'")

# ===================================================================
print("\n" + "=" * 70)
print("  v2 工作流测试结果")
print("=" * 70)
print(f"  通过：{len(PASS)}    失败：{len(FAIL)}")
if FAIL:
    for f in FAIL:
        print(f"    - FAIL: {f}")
    sys.exit(1)
else:
    print("  全部通过 ✓")
print("=" * 70)
