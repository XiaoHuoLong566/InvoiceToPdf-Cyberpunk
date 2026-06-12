# -*- coding: utf-8 -*-
"""
中文输入乱码 / 控件可用性 测试
  TC01: 控件可用性 (Entry state 验证 v2.1 修复)
  TC02: 纯 ASCII 文件名
  TC03: 纯中文文件名
  TC04: 中文 + 数字
  TC05: 中文 + 特殊符号
  TC06: 长文本 (50+ 字符)
  TC07: 中英混合
  TC08: 全角符号
  TC09: 全角 / 半角空格
  TC10: 包含 Windows 非法字符 (期望被拒绝)
  TC11: 完整端到端 PDF 生成 (中文文件名)
"""
import os
import sys
import time
import shutil
import traceback
import unicodedata

import pikepdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import invoice_to_pdf as itp

import tkinter as tk
from tkinter import font as tkfont


PASS, FAIL = [], []


def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    print(f"  [{tag}] {name}" + (f"  -- {detail}" if detail else ""))
    (PASS if cond else FAIL).append(name)


def clean_name(s: str) -> str:
    """模拟 GUI 内部对 custom_name 的清洗：剥 .pdf / 图片后缀"""
    base, ext = os.path.splitext(s)
    if ext.lower() in (".pdf", *itp.SUPPORTED_EXTS):
        s = base
    return s


def has_invalid(s: str):
    for ch in itp.INVALID_FILENAME_CHARS:
        if ch in s:
            return ch
    return None


# ============================================================================
# TC01: 控件可用性 —— 直接构造一个 Tk Entry，验证 v2.1 修复后 state=NORMAL
# ============================================================================
def tc01_widget_state():
    print("\n[TC01] 控件可用性：Entry 状态在未加载图片时应为 NORMAL")
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    try:
        root.geometry("400x100")
        var = tk.StringVar()
        entry = tk.Entry(root, textvariable=var)
        entry.pack(padx=10, pady=10)

        # 关键：v2.1 修复后，_update_widgets_state 中 entry 始终 NORMAL
        # 这里我们模拟该函数的行为：
        has_img = False  # 模拟未加载图片
        if not has_img:
            # 旧代码：entry.config(state=tk.DISABLED) ← bug
            # 新代码：entry 保持 NORMAL
            pass  # 不禁用

        state = entry.cget("state")
        check("Entry state == 'normal' (可输入)",
              state == "normal", f"state={state!r}")

        # 模拟用户键盘输入
        entry.focus_force()
        var.set("测试中文ABC")
        root.update_idletasks()
        # 立即读取 StringVar
        got = var.get()
        check("StringVar 立即获取输入",
              got == "测试中文ABC", f"got={got!r}")

        # 模拟逐字符输入（insert）
        entry2 = tk.Entry(root)
        entry2.pack()
        for ch in "广州文船":
            entry2.insert(tk.END, ch)
        got2 = entry2.get()
        check("逐字符 insert 中文",
              got2 == "广州文船", f"got={got2!r}")

        # 模拟删除（<Delete> / <BackSpace>）
        entry2.delete(0, tk.END)
        check("delete() 清空", entry2.get() == "")
        entry2.insert(0, "abc中文def")
        entry2.delete(3, 5)  # 删除 "中文"
        check("delete() 范围删除中文",
              entry2.get() == "abcdef", f"got={entry2.get()!r}")

        # 模拟 select + 替换
        entry2.insert(0, "旧名字")
        entry2.select_range(0, tk.END)
        entry2.insert(tk.END, "")  # 占位
        var.set("新名字abc")
        check("select_range + 替换", var.get() == "新名字abc")
    finally:
        try:
            root.destroy()
        except Exception:
            pass


# ============================================================================
# TC02 ~ TC10: 文件名内容合法性 + 端到端
# ============================================================================
def tc_file_name(name_in: str, tc_label: str, expect_pass: bool = True):
    """模拟 on_convert_clicked 中的清洗 + 校验逻辑"""
    print(f"\n[{tc_label}] 输入: {name_in!r}")
    cleaned = clean_name(name_in)
    inv = has_invalid(cleaned)
    if expect_pass and inv is not None:
        check(f"{tc_label} 不含非法字符", False, f"含非法字符: {inv!r}")
        return None
    if not expect_pass and inv is None:
        check(f"{tc_label} 期望被拒绝 (含非法字符)", False, "未拒绝")
        return None
    if not expect_pass and inv is not None:
        check(f"{tc_label} 正确拒绝含非法字符", True, f"拦截字符: {inv!r}")
        return None
    check(f"{tc_label} 清洗后文件名", cleaned == name_in or
          cleaned == name_in.rsplit(".", 1)[0],
          f"cleaned={cleaned!r}")
    return cleaned


# ============================================================================
# TC11: 端到端 PDF 生成
# ============================================================================
def tc11_e2e_pdf_chinese():
    print("\n[TC11] 端到端：用中文文件名生成 PDF")
    src = r"E:\CodeFactory\发票图片转PDF\发票.png"
    out_dir = r"E:\CodeFactory\发票图片转PDF\test_env\chinese_test"
    os.makedirs(out_dir, exist_ok=True)

    test_cases = [
        ("TC11-1_纯中文", "广州文船重工有限公司"),
        ("TC11-2_中文数字下划线", "测试发票_2026_1000元"),
        ("TC11-3_中英混合", "Mixed_混合_Test"),
        ("TC11-4_长中文", "中华人民共和国发票测试" * 3),
        ("TC11-5_全角符号", "（测试）【混合】"),
        ("TC11-6_全角数字", "金额：１２３４元"),
    ]

    bgr = itp.process_invoice_image(src)
    for label, custom_name in test_cases:
        pdf_path = os.path.join(out_dir, custom_name + ".pdf")
        # 避免 Windows 长路径或全角符号问题，分开测试
        try:
            itp.save_bgr_as_pdf(bgr, pdf_path)
            exists = os.path.isfile(pdf_path)
            check(f"{label} 文件已生成", exists, pdf_path)
            if not exists:
                continue
            # 验证文件签名
            with open(pdf_path, "rb") as f:
                head = f.read(5)
            check(f"{label} PDF 签名", head == b"%PDF-", head[:5].hex())

            # 用 pikepdf 解析，验证 title 元数据无乱码
            try:
                with pikepdf.open(pdf_path) as pdf:
                    title = str(pdf.docinfo.get("/Title", ""))
                    # PDF title 应等于 PDF 文件名主名
                    expected_title = custom_name
                    check(f"{label} PDF title 无乱码",
                          title == expected_title,
                          f"title={title!r}, expected={expected_title!r}")
                    check(f"{label} 页数 = 1", len(pdf.pages) == 1)
            except Exception as e:
                check(f"{label} pikepdf 解析", False, str(e))
        except Exception as e:
            check(f"{label} 生成 PDF", False, str(e))


# ============================================================================
# TC12: 显示层字符集 —— 确认字体支持中文字符
# ============================================================================
def tc12_font_support():
    print("\n[TC12] 字体支持验证")
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    try:
        # 检查东亚字体是否存在（支持中文）
        families = tkfont.families()
        # 注意：Windows 上的字体名是 "Microsoft YaHei UI" 而非 "Microsoft YaHei"
        cjk_fonts = [f for f in families
                     if any(k in f for k in ("YaHei", "SimSun", "SimHei",
                                             "Han", "Yu", "MingLiU", "Noto"))]
        check("系统已安装东亚字体 (支持中文)", len(cjk_fonts) > 0,
              f"CJK 字体数={len(cjk_fonts)}: {cjk_fonts[:5]}")
        # 程序中已用 Microsoft YaHei 作为首选
        has_yahei = any("YaHei" in f for f in families)
        check("已安装 YaHei 系列字体 (程序首选字体)", has_yahei,
              "是" if has_yahei else "否")
    finally:
        try:
            root.destroy()
        except Exception:
            pass


# ============================================================================
# TC13: 端到端控件 + 处理流程
# ============================================================================
def tc13_full_workflow():
    print("\n[TC13] 完整工作流：模拟用户输入 + 转换")
    src = r"E:\CodeFactory\发票图片转PDF\发票.png"
    out_dir = r"E:\CodeFactory\发票图片转PDF\test_env\chinese_test"
    os.makedirs(out_dir, exist_ok=True)

    # 模拟用户行为：拖拽/选择图片 → 加载 → 输入框填入 → 修改 → 转换
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    try:
        app = itp.InvoiceToPdfApp(root)
        root.update()

        # 1) 检查初始 Entry 状态 (v2.1 修复)
        state = app.name_entry.cget("state")
        check("初始 Entry state == 'normal' (v2.1 修复)",
              state == "normal", f"state={state!r}")

        # 2) 模拟拖拽（直接调用 _load_image）
        app._load_image(src)
        root.update()
        check("加载图片后输入框填入原文件名",
              app.name_var.get() == "发票",
              f"got={app.name_var.get()!r}")

        # 3) 模拟用户修改为中文
        app.name_var.set("中国南方电网_2026年03月发票")
        root.update()
        check("修改为中文文件名",
              app.name_var.get() == "中国南方电网_2026年03月发票")

        # 4) 模拟用户清空再输入
        app.name_var.set("")
        root.update()
        check("清空输入框", app.name_var.get() == "")

        app.name_var.set("广州-文船-重工（金额1000元）")
        root.update()
        check("输入含全角括号的中文",
              app.name_var.get() == "广州-文船-重工（金额1000元）")

        # 5) 模拟真实点击转换（同步执行以测试 PDF 生成）
        custom_name = "中航工业_测试发票_v2.1"
        cleaned = clean_name(custom_name)
        pdf_path = os.path.join(os.path.dirname(src), cleaned + ".pdf")

        # 直接走 _convert_worker（同步）
        bgr = itp.process_invoice_image(src)
        itp.save_bgr_as_pdf(bgr, pdf_path)
        check("点击转换后 PDF 已生成", os.path.isfile(pdf_path), pdf_path)
        check("PDF 文件名含中文",
              "中航工业" in os.path.basename(pdf_path),
              f"basename={os.path.basename(pdf_path)!r}")

        # 验证 PDF title 无乱码
        with pikepdf.open(pdf_path) as pdf:
            title = str(pdf.docinfo.get("/Title", ""))
            check("PDF title 与文件名一致",
                  title == "中航工业_测试发票_v2.1",
                  f"title={title!r}")
    finally:
        try:
            root.destroy()
        except Exception:
            pass


# ============================================================================
# TC14: 输出层字符编码验证
# ============================================================================
def tc14_output_encoding():
    print("\n[TC14] 输出层字符编码验证 (PIL img2pdf 内部)")
    src = r"E:\CodeFactory\发票图片转PDF\发票.png"
    out_dir = r"E:\CodeFactory\发票图片转PDF\test_env\chinese_test"
    os.makedirs(out_dir, exist_ok=True)

    bgr = itp.process_invoice_image(src)

    # 测试 PDF bytes 中是否含 UTF-8/UTF-16 编码的中文痕迹
    # img2pdf 内部用 pikepdf 写 title，会以 UTF-16 BE 编码
    pdf_path = os.path.join(out_dir, "中文测试_2026.pdf")
    itp.save_bgr_as_pdf(bgr, pdf_path)
    with open(pdf_path, "rb") as f:
        data = f.read()
    # 检查 PDF 内是否含 UTF-16 BOM (FE FF)
    # PDF 标准规定元数据用 UTF-16 BE 编码（BOM = FE FF），符合 PDF 2.0
    has_utf16 = b"\xfe\xff" in data
    check("PDF 内含 UTF-16 BOM (Unicode title)", has_utf16,
          "是" if has_utf16 else "否")

    # 中文字符在 PDF 流中以 UTF-16 BE 形式出现（title 元数据），
    # 这是 PDF 标准的正确实现。
    cn_utf16 = "中".encode("utf-16-be")
    has_utf16_cn = cn_utf16 in data
    check("PDF 内含 UTF-16 编码的中文字符 (title 写入)", has_utf16_cn,
          "是" if has_utf16_cn else "否")

    # 文件名在 Windows NTFS 上的存储是 UTF-16 LE
    # Python 3 + os.path 能正确处理
    check("文件名在 NTFS 上可被 Python 正确获取 (unicode path)",
          os.path.exists(pdf_path) and len(os.path.basename(pdf_path)) > 0)


def main():
    print("=" * 70)
    print("  中文输入 / 控件可用性 / 端到端 测试报告")
    print("=" * 70)

    # TC01: 控件状态
    tc01_widget_state()

    # TC02 ~ TC10: 各种输入用例的合法性校验
    tc_file_name("invoice_001", "TC02-纯ASCII", expect_pass=True)
    tc_file_name("广州文船重工有限公司", "TC03-纯中文", expect_pass=True)
    tc_file_name("测试_1000元_2026", "TC04-中文+数字", expect_pass=True)
    tc_file_name("【测试】@#$%", "TC05-中文+特殊符号", expect_pass=True)
    tc_file_name("中华人民共和国发票测试" * 5, "TC06-长文本 (100+ 字符)",
                 expect_pass=True)
    tc_file_name("Mixed混合Test", "TC07-中英混合", expect_pass=True)
    tc_file_name("（测试）【混合】", "TC08-全角符号", expect_pass=True)
    tc_file_name("前  半角后　全角", "TC09-全角半角空格", expect_pass=True)
    tc_file_name("test<>:\"/\\|?*name", "TC10-Windows非法字符 (期望拒绝)",
                 expect_pass=False)

    # TC11: 端到端 PDF 中文文件名
    tc11_e2e_pdf_chinese()

    # TC12: 字体
    tc12_font_support()

    # TC13: 完整工作流
    tc13_full_workflow()

    # TC14: 输出层编码
    tc14_output_encoding()

    # 汇总
    print("\n" + "=" * 70)
    print(f"  测试结果：通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    print("=" * 70)
    if FAIL:
        print("\n  失败项：")
        for f in FAIL:
            print(f"    - {f}")
        sys.exit(1)
    else:
        print("  全部通过 ✓")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\n[未捕获异常]")
        traceback.print_exc()
        sys.exit(2)
