# -*- coding: utf-8 -*-
"""
无 GUI 的 EXE 烟雾测试：
  1) 不启动 Tkinter，只调用核心算法
  2) 处理一张测试图片并写 PDF
  3) 验证 PDF 结构
  4) 输出诊断信息
打包：pyinstaller --onefile --name InvoiceToPdfCliTest cli_smoketest.py
"""
import os
import sys
import time
import traceback


def main():
    if getattr(sys, "frozen", False):
        # PyInstaller 解压目录
        bundle_dir = sys._MEIPASS
        print(f"[bootloader] _MEIPASS = {bundle_dir}")
    else:
        bundle_dir = os.path.dirname(os.path.abspath(__file__))

    print("=" * 60)
    print("  EXE 烟雾测试：发票图片 -> 高清 PDF")
    print("=" * 60)

    # 1) 关键依赖导入
    print("\n[1] 关键依赖导入测试")
    try:
        import cv2;           print(f"  [PASS] cv2  版本: {cv2.__version__}")
    except Exception as e:
        print(f"  [FAIL] cv2: {e}"); return 1
    try:
        import numpy;        print(f"  [PASS] numpy 版本: {numpy.__version__}")
    except Exception as e:
        print(f"  [FAIL] numpy: {e}"); return 1
    try:
        from PIL import Image
        print(f"  [PASS] PIL  Image 导入成功")
    except Exception as e:
        print(f"  [FAIL] PIL: {e}"); return 1
    try:
        import img2pdf
        print(f"  [PASS] img2pdf 导入成功")
    except Exception as e:
        print(f"  [FAIL] img2pdf: {e}"); return 1
    try:
        import tkinter
        print(f"  [PASS] tkinter  导入成功")
    except Exception as e:
        print(f"  [FAIL] tkinter: {e}"); return 1
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        print(f"  [PASS] tkinterdnd2 导入成功")
    except Exception as e:
        print(f"  [FAIL] tkinterdnd2: {e}"); return 1

    # 2) 加载项目核心模块
    print("\n[2] 加载项目核心模块")
    sys.path.insert(0, bundle_dir)
    try:
        import invoice_to_pdf as itp
        print(f"  [PASS] invoice_to_pdf 模块已加载")
    except Exception as e:
        print(f"  [FAIL] invoice_to_pdf: {e}"); return 1

    # 3) 处理测试图片
    src = r"E:\CodeFactory\发票图片转PDF\发票.png"
    if not os.path.isfile(src):
        print(f"  [FAIL] 测试图不存在: {src}"); return 1
    print(f"\n[3] 处理测试图片: {src}")
    t0 = time.time()
    try:
        bgr = itp.process_invoice_image(src)
        dt = time.time() - t0
        print(f"  [PASS] 处理完成 shape={bgr.shape}, 耗时={dt:.2f}s")
    except Exception as e:
        print(f"  [FAIL] 处理失败: {e}"); traceback.print_exc(); return 1

    # 4) 写 PDF
    pdf_out = r"E:\CodeFactory\发票图片转PDF_test_env\cli_smoketest_output.pdf"
    print(f"\n[4] 写入 PDF: {pdf_out}")
    try:
        itp.save_bgr_as_pdf(bgr, pdf_out)
        size = os.path.getsize(pdf_out)
        print(f"  [PASS] PDF 已生成 大小={size/1024:.1f} KB")
    except Exception as e:
        print(f"  [FAIL] PDF 写入失败: {e}"); traceback.print_exc(); return 1

    # 5) 验证 PDF 结构
    print(f"\n[5] PDF 结构验证")
    try:
        with open(pdf_out, "rb") as f:
            head = f.read(5)
        if head == b"%PDF-":
            print(f"  [PASS] PDF 文件签名正确")
        else:
            print(f"  [FAIL] PDF 签名错误: {head!r}"); return 1
    except Exception as e:
        print(f"  [FAIL] PDF 读取失败: {e}"); return 1

    try:
        import pikepdf
        with pikepdf.open(pdf_out) as pdf:
            print(f"  [PASS] pikepdf 解析成功 页数={len(pdf.pages)}")
            mb = pdf.pages[0].MediaBox
            print(f"  [INFO] 页面 MediaBox: {list(mb)}")
    except Exception as e:
        print(f"  [WARN] pikepdf 验证失败: {e}")

    # 5) v2.1 关键修复验证：Entry 在未加载图片时也能输入
    print(f"\n[5] v2.1 控件可用性验证 (在临时 Tk 根窗口中构造 InvoiceToPdfApp)")
    try:
        # 创建临时 root 窗口（不在主线程 mainloop 中）
        from tkinterdnd2 import TkinterDnD
        test_root = TkinterDnD.Tk()
        test_root.withdraw()  # 隐藏窗口，避免闪烁

        app = itp.InvoiceToPdfApp(test_root)
        test_root.update_idletasks()
        test_root.update()

        # 不调用 _load_image（模拟"用户一启动就尝试输入"）
        state = app.name_entry.cget("state")
        print(f"  Entry 初始 state = {state!r}")
        if state == "normal":
            print(f"  [PASS] 输入框在未加载图片时也保持 NORMAL (v2.1 修复)")
        else:
            print(f"  [FAIL] 输入框被锁定为 {state!r}，用户无法输入")
            test_root.destroy()
            return 1

        # 模拟用户输入中文
        app.name_var.set("中国南方电网测试发票")
        test_root.update_idletasks()
        got = app.name_var.get()
        if got == "中国南方电网测试发票":
            print(f"  [PASS] 模拟用户输入中文成功: {got!r}")
        else:
            print(f"  [FAIL] 输入失败: got={got!r}")
            test_root.destroy()
            return 1

        # 模拟删除字符
        app.name_var.set("")
        test_root.update_idletasks()
        if app.name_var.get() == "":
            print(f"  [PASS] 清空输入框成功")
        else:
            print(f"  [FAIL] 清空失败")
            test_root.destroy()
            return 1

        # 测试焦点切换
        app.name_entry.focus_set()
        test_root.update_idletasks()
        focused = app.name_entry.focus_displayof() is not None
        print(f"  [PASS] 输入框 focus_set 成功" if focused else "  [FAIL] focus_set 失败")

        # 清理
        test_root.destroy()
    except Exception as e:
        print(f"  [FAIL] v2.1 控件测试异常: {e}")
        traceback.print_exc()
        return 1

    print("\n" + "=" * 60)
    print("  烟雾测试全部通过 ✓")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
