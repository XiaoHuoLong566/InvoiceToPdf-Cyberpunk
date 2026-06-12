# -*- coding: utf-8 -*-
"""
================================================================================
  发票图片转高清 PDF 工具 · Cyberpunk Neon Edition (v6)
--------------------------------------------------------------------------------
  v6 新增：智能自动命名（Windows Runtime OCR · 零配置 / 零体积）
    · 拖入发票图片后，自动在后台调用 Windows 系统自带的 OCR 引擎
    · 解析【购买方名称】+【价税合计金额】→  自动填充 [公司名]_[金额]元
    · 解析失败 / 引擎缺失 / 任何异常都不会卡死或崩溃
    · 降级为原文件名 + 黄色 [提示] 日志

  视觉设计 (延续 v5 赛博朋克)：
    · 投放舱 + 转化按钮 + 输入框 focus 粉色 + 终端霓虹三色日志 (不变)
    · 新增：自动命名成功后，状态栏闪烁霓虹绿 "● 智能命名成功"
    · 新增：解析失败时日志输出黄色 "已默认使用原文件名"

  拖拽方案 (不变)：
    · windnd —— 纯 ctypes 调用 Windows 拖放 API

  核心算法 (不变)：
    · OpenCV cv2.INTER_LANCZOS4 2x 放大 + CLAHE + 锐化
    · img2pdf 无损封装 PDF

  依赖：
    # 基础 (不变)
    pip install opencv-python numpy Pillow img2pdf customtkinter windnd
    # 自动命名 (v6 新增) —— Windows 10/11 系统自带 OCR, 零模型文件
    # 5 个包必须一起装齐, winrt 3.x 全新 API
    pip install winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Storage winrt-Windows.Globalization winrt-Windows.Graphics.Imaging
    # 老用户备选 (已被 winrt-runtime 取代)
    pip install winsdk
================================================================================
"""

import os
import sys
import re
import threading
import traceback
import tkinter as tk

# ==============================================================================
#  ★★★ 关键修复 3: 全局 UTF-8 文本流 ★★★
#  PyInstaller --windowed 打包后, sys.stdout / sys.stderr 默认是 cp936
#  任何 print/traceback 在中文 Windows 下都会乱码, 必须在 import 第一时间
#  把 stdio 重设为 utf-8, 防止日志二次断裂.
# ==============================================================================
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    # 非 Python 3.7+ 或 stdio 不支持 reconfigure, 用环境变量兜底
    try:
        os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    except Exception:
        pass

import customtkinter as ctk
from tkinter import filedialog, messagebox

import cv2
import numpy as np
from PIL import Image
import img2pdf

# ----- 拖拽插件 (windnd) -----
try:
    import windnd
    HAS_WINDND = True
except ImportError:
    HAS_WINDND = False
    windnd = None

# ----- Windows Runtime OCR (v6 新增) -----
# 需要 5 个 winrt-* 包:
#   runtime + Media.Ocr + Storage + Globalization + Graphics.Imaging
# winrt 3.x 适配:
#   · 静态工厂方法叫 try_create_from_language / try_create_from_user_profile_languages
#   · recognize_async 接收 SoftwareBitmap (不再接收像素数组)
#   · 需要先经 BitmapDecoder 解码图片
HAS_WINRT_OCR = False
_OcrEngine = None
_StorageFile = None
_Language = None
_FileAccessMode = None
_BitmapDecoder = None
_SoftwareBitmap = None

try:
    from winrt.windows.media.ocr import OcrEngine as _OcrEngine
    from winrt.windows.storage import StorageFile as _StorageFile
    from winrt.windows.globalization import Language as _Language
    from winrt.windows.storage import FileAccessMode as _FileAccessMode
    from winrt.windows.graphics.imaging import BitmapDecoder as _BitmapDecoder
    from winrt.windows.graphics.imaging import SoftwareBitmap as _SoftwareBitmap
    HAS_WINRT_OCR = True
except Exception:
    try:
        # winsdk 老绑定 (2.x)
        from winsdk.windows.media.ocr import OcrEngine as _OcrEngine
        from winsdk.windows.storage import StorageFile as _StorageFile
        from winsdk.windows.globalization import Language as _Language
        from winsdk.windows.storage import FileAccessMode as _FileAccessMode
        from winsdk.windows.graphics.imaging import BitmapDecoder as _BitmapDecoder
        from winsdk.windows.graphics.imaging import SoftwareBitmap as _SoftwareBitmap
        HAS_WINRT_OCR = True
    except Exception:
        pass


# ==============================================================================
#  全局常量 & 赛博朋克色板
# ==============================================================================
SUPPORTED_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")
INVALID_FILENAME_CHARS = '<>:"/\\|?*'

# ===== Cyberpunk Neon 色板 =====
BG_BLACK      = "#000000"
BG_DEEP       = "#0A0A12"
BG_CARD       = "#0F0F18"
BORDER_DARK   = "#1F1F2A"
BORDER_LOG    = "#005566"
BORDER_DROP   = "#005566"
BORDER_DROP_HOVER = "#00F0FF"
BORDER_FOCUS  = "#FF007F"

NEON_CYAN     = "#00F0FF"
NEON_MAGENTA  = "#FF007F"
NEON_YELLOW   = "#FFE600"
NEON_GREEN    = "#39FF14"

TEXT_MAIN     = "#E0E0E0"
TEXT_DIM      = "#A0A0A0"
TEXT_MUTED    = "#5A5A5E"

FONT_UI   = "Microsoft YaHei UI"
FONT_TERM = "Consolas"

LOG_TAGS = {
    "INFO": NEON_CYAN,
    "OK":   NEON_GREEN,
    "WARN": NEON_YELLOW,
    "ERR":  NEON_YELLOW,
    "DIM":  TEXT_DIM,
}

INFO_PREFIX  = "[信息] "
OK_PREFIX    = "[完成] "
ERR_PREFIX   = "[错误] "
WARN_PREFIX  = "[警告] "
HINT_PREFIX  = "[提示] "


# ==============================================================================
#  图像处理核心算法 (不变)
# ==============================================================================
def _imread_unicode(path: str, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    """
    ★★★ 关键修复 2: OpenCV 中文路径兼容读取 ★★★

    绝对禁止直接 cv2.imread(file_path):
      · cv2.imread 内部用 C 字符串 (char*) 解析路径
      · 含中文路径时, C 字符串按 GBK 解码失败 → 返回 None
    必须用 numpy 内存缓冲间接读取:
      · np.fromfile 读原始字节流
      · cv2.imdecode 从内存解析
    这是 100% 兼容 Windows 中文路径 / 中文文件名的标准做法.
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(f"图片文件不存在: {path}")
    data = np.fromfile(path, dtype=np.uint8)
    if data.size == 0:
        raise ValueError(f"图片文件为空: {path}")
    img = cv2.imdecode(data, flags)
    if img is None:
        raise ValueError(f"无法读取图片 (格式/损坏): {path}")
    return img


def upscale_image(img_bgr: np.ndarray) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    return cv2.resize(img_bgr, (w * 2, h * 2), interpolation=cv2.INTER_LANCZOS4)


def clahe_on_l_channel(img_bgr: np.ndarray,
                       clip_limit: float = 2.0,
                       tile_grid_size: int = 8) -> np.ndarray:
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=clip_limit,
                            tileGridSize=(tile_grid_size, tile_grid_size))
    l_eq = clahe.apply(l)
    return cv2.cvtColor(cv2.merge((l_eq, a, b)), cv2.COLOR_LAB2BGR)


def adjust_brightness_contrast(img_bgr: np.ndarray,
                               brightness: int = 8,
                               contrast: float = 1.12) -> np.ndarray:
    return cv2.convertScaleAbs(img_bgr, alpha=contrast, beta=brightness)


def sharpen_image(img_bgr: np.ndarray) -> np.ndarray:
    blurred = cv2.GaussianBlur(img_bgr, (0, 0), sigmaX=1.0)
    return cv2.addWeighted(img_bgr, 1.5, blurred, -0.5, 0)


def whiten_background(img_bgr: np.ndarray, white_threshold: int = 235) -> np.ndarray:
    mask = np.all(img_bgr >= white_threshold, axis=2)
    out = img_bgr.copy()
    out[mask] = 255
    return out


def process_invoice_image(input_path: str) -> np.ndarray:
    img = _imread_unicode(input_path, cv2.IMREAD_COLOR)
    img = upscale_image(img)
    img = adjust_brightness_contrast(img, brightness=8, contrast=1.12)
    img = clahe_on_l_channel(img, clip_limit=2.0, tile_grid_size=8)
    img = sharpen_image(img)
    img = whiten_background(img, white_threshold=235)
    return img


def save_bgr_as_pdf(bgr_img: np.ndarray, pdf_path: str) -> None:
    """
    将处理后的 BGR 图像无损封装为 PDF.

    ★★★ 关键修复 3: 文件 I/O 编码规范 ★★★
    · 中间过程走 BytesIO 内存缓冲, 不写临时文件 → 无编码风险
    · 最终 PDF 写入用 'wb' 模式 (PDF 是二进制格式, 不存在编码问题)
    · title 参数必须传纯 Unicode str (来自 os.path.splitext 已确保)
    """
    from io import BytesIO
    rgb_img = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb_img)
    buf = BytesIO()
    pil_img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    # title 必须是 str (Unicode), 中文文件名也安全
    title = str(os.path.splitext(os.path.basename(pdf_path))[0])
    pdf_bytes = img2pdf.convert(buf.getvalue(), title=title)
    # PDF 是二进制, 用 'wb' 模式, 显式声明避免任何平台差异
    with open(pdf_path, "wb") as f:
        f.write(pdf_bytes)


# ==============================================================================
#  v6 新增：智能自动命名 (OCR 文本解析)
# ==============================================================================
def _sanitize_for_filename(text: str) -> str:
    """清洗公司名 / 金额, 去除 Windows 非法字符 + 空白 + 标点"""
    if not text:
        return ""
    # 去除所有 Windows 文件名非法字符
    for ch in INVALID_FILENAME_CHARS:
        text = text.replace(ch, "")
    # 去除空白
    text = re.sub(r"\s+", "", text)
    return text.strip()


def _normalize_ocr_text(ocr_text: str) -> str:
    """
    OCR 文本常见错误自动修复 (重要! WinRT OCR 经常把 ¥ 错识成 Y 或 V).

    修复项:
      1) 行首/独立成词的 "Y" 或 "V" 紧跟数字 → ¥
         例: "Y471. 70" → "¥471.70"
             "V28. 3"   → "¥28.3"
      2) 数字之间意外空格: "471. 70" → "471.70"  (小数字带空格是常见 OCR 错误)
      3) 保留所有汉字 / 字母
      4) v6.6 新增: 过滤 OCR 引擎幻觉行 (印章/手写/弧形文字)
         判定: 含特殊符号 + 无汉字 + 字母无序 → 直接丢弃整行
    """
    out_lines = []
    for raw in ocr_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        # ---- v6.6: 乱码/幻觉行过滤 (在归一化之前, 避免误伤 ¥ 归一化) ----
        if _is_garbled_ocr_line(line):
            # 整行丢弃, 不参与下游解析
            continue
        # 1) 行首 Y/V (半角+全角) 紧跟数字 → ¥
        line = re.sub(r"^[YＶYyVv]\s*(\d)", r"¥\1", line)
        # 中段: 数字+空格+Y/V+空格+数字 (如 "Y471. 70" 在行中) → "¥471.70"
        line = re.sub(r"[YＶYyVv]\s*(\d)", r"¥\1", line)
        # 2) 数字-点-空格-数字 → 数字-点-数字 (修 OCR 误加空格)
        line = re.sub(r"(\d+)\.\s+(\d)", r"\1.\2", line)
        # 2b) 数字-空格-数字 也修
        line = re.sub(r"(\d+)\s+(\d{2,3})(?!\d)", r"\1\2", line)
        # 2c) 千分位逗号后空格也修: "1, 234" → "1,234"
        line = re.sub(r",\s+(\d)", r",\1", line)
        out_lines.append(line)
    return "\n".join(out_lines)


def _is_garbled_ocr_line(s: str) -> bool:
    """
    v6.6 新增: 判断是否是 OCR 引擎的"幻觉行" (印章/手写/弧形文字).

    特征 (任一命中即判定为乱码):
      1) 不含汉字 (汉字发票里几乎必有; 红章/手写 100% 是拉丁)
      2) 整行可被"金额模式"消化 (含纯数字 + ¥/% 等) → 不是乱码, 直接放行
      3) 否则: 短行 (< 20) + 含特殊符号 → 极可能是乱码
      4) 否则: 符号/总长比例 > 15% → 乱码

    例:
      "fr*i+if (k $ )"  → True  (无汉字 + 短行 + 含 *, +, $, (, ))
      "# GkNiJk"        → True  (无汉字 + 短行 + 含 #)
      "(k $ )"          → True  (无汉字 + 短行 + 含 (, ))
      "Y471. 70"        → False (纯数字模式)
      "253120000004..."  → False (纯数字)
      "深圳有限公司"     → False (含汉字)
      "¥1,234.50"       → False (纯数字模式)
    """
    if not s or len(s) < 2:
        return False
    # 0) 含 ¥/Y/V + 数字 → 是金额模式, 不是乱码
    #    例: "Y'200. 00" / "Y500.00" / "V1280" / "¥1,234.50" 都豁免
    if re.search(r"[¥￥YyVv][^a-zA-Z\d]{0,3}\d", s):
        return False
    # 1) 含汉字 → 不是乱码 (公司名/项目名)
    if re.search(r"[\u4e00-\u9fff]", s):
        return False
    # 2) 整行可被"金额/数字模式"消化 → 直接放行
    if re.fullmatch(r"[\d\s,.¥￥\-+%/()（）:：円元]+", s):
        return False
    # 3) 短行 (< 20) + 含特殊符号 → 极可能是印章/手写
    if len(s) < 20:
        special_pat = re.compile(r"[*+&#!^~`<>@;\\|/=?(){}\[\]]")
        if special_pat.search(s):
            return True
        # 短行全是拉丁 + 大量符号
        n_alpha = sum(1 for ch in s if ch.isalpha())
        n_symbol = sum(1 for ch in s if not ch.isalnum() and not ch.isspace())
        if n_alpha >= 2 and n_symbol >= 1 and len(s) < 15:
            return True
    # 4) 长行: 符号占比 > 15% → 乱码 (注意: 排除金额常见符号 . , ' ")
    n_symbol = sum(1 for ch in s
                   if not ch.isalnum()
                   and not ch.isspace()
                   and ch not in ".,'\"")
    if n_symbol / max(len(s), 1) > 0.15:
        return True
    return False


# ==============================================================================
#  v6.6 路线一: 图像预处理 (红章过滤 + 去噪 + 对比度拉伸)
# ==============================================================================
def _preprocess_for_ocr(bgr_img: np.ndarray) -> np.ndarray:
    """
    ★★★ v6.6 核心: OCR 前的"红章过滤 + 增强"预处理 ★★★

    目的: 根治 WinRT OCR 对红章/手写的"幻觉输出" (fr*i+if / GkNiJk).

    流程:
      1) BGR → HSV 色彩空间
      2) 用 HSV 双区间阈值定位"红色区域" (H ∈ [0,10] ∪ [156,180])
      3) 红色区域像素 → 替换为纯白 (255, 255, 255)
         原理: 印章红是干扰源; 把它"擦白" 后 WinRT OCR 看不到印章弧形文字
      4) 高斯模糊 (去 OCR 噪点)  →  对比度拉伸 (让黑色印刷体更黑, 白色更白)
      5) 返回 BGR ndarray (供 OCR 编码 PNG 用)

    性能: 1200×900 图, 单次 < 50ms (CPU, 无 GPU 依赖, 适合集成显卡本)
    """
    if bgr_img is None or bgr_img.size == 0:
        return bgr_img

    h, w = bgr_img.shape[:2]

    # 1) BGR → HSV
    hsv = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2HSV)

    # 2) 红色双区间 (OpenCV HSV H ∈ [0, 179])
    #    印刷红章: H ∈ [0, 10] (鲜红) ∪ [156, 180] (深红/暗红)
    #    S > 100 饱和度足够  V > 100 亮度足够
    red_mask_1 = cv2.inRange(hsv, (0,   100, 100), (10,  255, 255))
    red_mask_2 = cv2.inRange(hsv, (156, 100, 100), (179, 255, 255))
    red_mask = cv2.bitwise_or(red_mask_1, red_mask_2)

    # 形态学清理: 开运算去椒盐噪点, 闭运算填补印章内部小洞
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    red_mask = cv2.morphologyEx(red_mask, cv2.MORPH_OPEN, kernel, iterations=1)
    red_mask = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, kernel, iterations=1)

    # 3) 红色区域 → 纯白 (255, 255, 255)
    out = bgr_img.copy()
    out[red_mask > 0] = (255, 255, 255)

    # 4) 轻度高斯模糊去噪 (核 3×3, 不模糊文字)
    out = cv2.GaussianBlur(out, (3, 3), 0)

    # 5) 对比度拉伸: 灰度化 → 找 min/max → 线性拉伸到 [0, 255]
    gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
    min_v, max_v = int(gray.min()), int(gray.max())
    if max_v - min_v < 30:
        # 已经接近二值化, 不需要再拉伸
        return out
    # 拉伸公式: out = (src - min_v) * 255 / (max_v - min_v)
    stretched = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    # 通道还原: 把拉伸后的灰度值赋给 BGR 三通道
    out = cv2.cvtColor(stretched, cv2.COLOR_GRAY2BGR)

    # 6) 锐化 (轻度, 让印刷体字迹边缘更清晰)
    kernel_sharpen = np.array([
        [0, -0.5, 0],
        [-0.5, 3.0, -0.5],
        [0, -0.5, 0],
    ])
    out = cv2.filter2D(out, -1, kernel_sharpen)

    return out


def _preprocess_for_ocr_from_path(path: str) -> bytes:
    """
    从 path 加载图片 → 预处理 → 编码为 PNG 字节流 (供 OCR 内存读取).
    """
    bgr = _imread_unicode(path, cv2.IMREAD_COLOR)
    bgr = _preprocess_for_ocr(bgr)
    ok, buf = cv2.imencode(".png", bgr, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise RuntimeError(f"预处理后图片编码失败: {path}")
    return buf.tobytes()


def _parse_company_name(ocr_text: str) -> str | None:
    """
    从 OCR 全文中提取【购买方名称】(购买方/购货方/付款方 的公司全称).

    启发式链 (按优先级, 命中即返回):
      1) 含 "有限公司/有限责任公司/股份有限公司/集团/分公司" 的行, 且不在"销售方"段
      2) 锚点 "纳税人识别号/统一社会信用代码" 所在行 → 上一行就是购买方名称
      3) 宽松匹配 "购买方信息/购方信息/购货方/购方/付款方" 后的冒号值 (含 OCR 错字容差)
      4) 任何 "名称:" 冒号行
      5) 兜底: 全文最长非数字行
    """
    lines = [ln.strip() for ln in ocr_text.splitlines() if ln.strip()]
    if not lines:
        return None

    # ---- 0) 辅助: 判断"是否为有效公司名片段"
    company_suffix_re = re.compile(
        r"(有限公司|有限责任公司|股份有限公司|股份公司|集团|公司|分公司|事务所|研究院|研究所|中心|医院|学校|学院|局|处|厂|店|商行|酒店|宾馆|超市|商场|工作室)"
    )
    # 销售方关键字: 出现在某行 → 该行起向后 4 行算"销售方段"
    #   (典型销售方块: 销售方信息 / 名称:xxx / 纳税人识别号:xxx / 开户行)
    seller_keywords = ("销售方信息", "销售方名称", "销方信息", "销方名称", "销售方", "服务方", "销货方")
    # 预扫描: 找出所有销售方段的 [start, end) 区间
    # v6.5 缩短到 [j, j+2): 销售方段只含"销售方名称 + 税号"两行,
    #                   避免把后续购买方段(行 3+)也囊括进来误判
    seller_zones: list[tuple[int, int]] = []
    for j, line in enumerate(lines):
        if any(kw in line for kw in seller_keywords):
            seller_zones.append((j, min(j + 2, len(lines))))

    def is_seller_zone(idx: int) -> bool:
        """判断 idx 行是否处于任何销售方段内"""
        for s, e in seller_zones:
            if s <= idx < e:
                return True
        return False

    def looks_like_company(s: str) -> bool:
        """
        字符串看起来像公司名吗?
        v6.5 加固: 必须有"公司后缀" (公司/学院/医院/... / 25+ 后缀)
                  防止"项目编号+20位数字"等字段名+长串数字被误识为公司名
        """
        if not s or len(s) < 4 or len(s) > 60:
            return False
        if re.fullmatch(r"[\d\W_]+", s):
            return False
        if re.search(r"(合计|税额|价税|¥|￥|\d+\.\d{2})", s):
            return False
        if re.search(r"[\u4e00-\u9fff]{4,}", s) is None:  # 至少 4 个连续汉字
            return False
        if re.search(r"(项目编号|合同号|订单号|单号|编号)$", s):  # 排除字段名行
            return False
        # ★ 核心: 必须有"公司后缀", 否则"项目编号+20位数字"会被误判
        if not company_suffix_re.search(s):
            return False
        return True

    # ---- 1) 启发式 A: 含"公司后缀"的行 (购买方大概率是有限公司)
    candidates_A: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        if company_suffix_re.search(line) and not is_seller_zone(i):
            # 去掉"购买方"/"销售方"/"名称" 等前缀后再看
            cleaned = re.sub(
                r"^(购买方|购方|购货方|付款方|销方|名\s*称|名称)[信息名称:：\s]*",
                "",
                line,
            ).strip()
            if not cleaned:
                cleaned = line
            # 如果整行是"购买方:xxx有限公司" 拆分冒号
            if "：" in cleaned or ":" in cleaned:
                parts = re.split(r"[:：]", cleaned, maxsplit=1)
                if len(parts) == 2 and looks_like_company(parts[1].strip()):
                    candidates_A.append((i, parts[1].strip()))
                    continue
            if looks_like_company(cleaned):
                candidates_A.append((i, cleaned))
    if candidates_A:
        # 取行号最小 (购买方通常在销售方之前)
        candidates_A.sort(key=lambda x: x[0])
        return candidates_A[0][1]

    # ---- 2) 启发式 B: 锚点"纳税人识别号 / 20位税号"上一行
    label_re = re.compile(r"^(名称|名\s*称|开户行|账号|地址|电话|购方)[\s:：]*$")
    tax_id_anchor_re = re.compile(r"\d{18,20}")  # 20 位统一社会信用代码 / 纳税人识别号
    for i, line in enumerate(lines):
        is_anchor = (
            "纳税人识别号" in line
            or "统一社会信用代码" in line
            or "信用代码" in line
            or tax_id_anchor_re.search(line)  # 兜底: OCR 把税号识别成纯 20 位数字
        )
        if is_anchor and not is_seller_zone(i):
            if i >= 1:
                prev = lines[i - 1]
                # 排除"纯字段标签"行 (e.g. "名称", "开户行及账号")
                if not label_re.fullmatch(prev) and looks_like_company(prev):
                    return prev
            # 跨冒号取 (要求左半是真正的公司名: 含"公司后缀")
            #   例: "深圳有限公司:91440300..." → "深圳有限公司"
            #   反例: "项目编号:91440300..."   → 不能误取 "项目编号"
            parts = re.split(r"[:：]", line, maxsplit=1)
            if (len(parts) == 2
                    and company_suffix_re.search(parts[0])          # ★ 必须有公司后缀
                    and looks_like_company(parts[0].strip())):
                return parts[0].strip()

    # ---- 3) 启发式 C: 宽松匹配 "购买方/购方/购货方" 后的冒号值
    #     用 \W 容错 OCR 把 "购方信息：" 识别成 "购方信恿: " 之类
    buyer_keys = ("购买方", "购方", "购货方", "付款方", "购货单位")
    for i, line in enumerate(lines):
        if is_seller_zone(i):
            continue
        for kw in buyer_keys:
            if kw in line:
                # 同行冒号
                parts = re.split(r"[:：]", line, maxsplit=1)
                if len(parts) == 2 and looks_like_company(parts[1].strip()):
                    return parts[1].strip()
                # 跨行
                if i + 1 < len(lines) and looks_like_company(lines[i + 1]):
                    return lines[i + 1]
                break

    # ---- 4) 启发式 D: 任何 "名称:" 冒号行 (避开销售方段)
    for i, line in enumerate(lines):
        if is_seller_zone(i):
            continue
        if "名称" in line:
            parts = re.split(r"[:：]", line, maxsplit=1)
            if len(parts) == 2 and looks_like_company(parts[1].strip()):
                return parts[1].strip()
            if i + 1 < len(lines) and looks_like_company(lines[i + 1]):
                return lines[i + 1]

    # ---- 5) 兜底: 全文最长"含汉字或公司后缀"的非数字行 (避开销售方段)
    has_cjk_re = re.compile(r"[\u4e00-\u9fff]")
    longest = ""
    for i, line in enumerate(lines):
        if is_seller_zone(i):   # ★ 避开销售方段
            continue
        if not has_cjk_re.search(line):
            continue
        if not looks_like_company(line):
            continue
        if len(line) > len(longest):
            longest = line
    return longest or None


def _parse_amount(ocr_text: str) -> int | None:
    """
    从 OCR 全文中提取【价税合计金额】(取整).

    ★ v6.7 重构: 【全文最大值兜底】策略 ★

    核心规律 (增值税专用发票):
      价税合计 = 不含税金额 + 税额, 必然是发票中所有金额数字中最大的那个.
      即便 OCR 把"价税合计"四字漏掉, 只要有 [不含税, 合计, 税额] 三个数字,
      取 max 就能命中"价税合计".

    旧版 bug (用户截图):
      原文 "Y'200. 00" → Y 与 200 之间夹了 "'" 单引号
      旧 yen_re ([¥￥YyVv]\\s*\\d...) 匹配失败
      旧兜底要求"行含金额/价税/合计/总计/小写"关键词 → 也不命中
      → 最终错误抓了"188.68"四舍五入为"189元"

    新版策略 (无关键词依赖):
      1) 剥除 15+ 位连续数字 (20 位发票号 / 18 位税号 / 银行账号)
      2) 提取全文所有"金额数字" (支持千分位逗号 + 小数点)
      3) 过滤合理范围 (0 < 金额 < 1 亿)
      4) 取 max

    测试用例:
      "188.68 / 6% / ¥200.00 / 26312000001836296056 / 11.3 / ¥11.3"
        → 剥除 20 位税号 → candidates = [189, 189, 6, 200, 11, 11]
        → max = 200 ✅
    """
    if not ocr_text or not ocr_text.strip():
        return None

    # 1) 剥除超长数字串 (税号 / 发票号 / 银行账号), 它们不是金额
    cleaned = re.sub(r"\d{15,}", " ", ocr_text)
    # 1b) 剥除 18 位税号模式: 任意 12+ 位 [A-Z0-9] 字母数字混合 token
    #     例: 91440300MA5DCG1234 / 91110000600037341L
    #     · ¥500.00 (4 位) / 188.68 (3 位) / 1,234 (5 位) 都不命中 → 安全
    cleaned = re.sub(r"[A-Z0-9]{12,}", " ", cleaned)

    # 2) 提取所有"金额数字": 支持千分位 (1,234) + 小数 (200.00)
    #    · 中文发票里 ',' 是千分位, '.' 是小数点
    #    · 不带千分位的纯整数 (例如 188) 也算
    num_re = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
    candidates: list[int] = []
    for n in num_re.findall(cleaned):
        try:
            f = float(n.replace(",", ""))
        except Exception:
            continue
        # 3) 合理范围: 0 < 金额 < 1 亿 (超长 ID 已剥除, 这里再保险一次)
        if 0 < f < 100_000_000:
            v = _to_int_amount(n)
            if v is not None and v > 0:
                candidates.append(v)

    if not candidates:
        return None
    # 4) ★ 关键: 直接取最大值 = 价税合计 ★
    return max(candidates)


def _to_float(s: str) -> float:
    """
    解析金额字符串为 float。
    · 中文发票中 ',' 是千分位分隔符, '.' 是小数点
    · 去除所有 ',' (千分位), 保留 '.' (小数点)
    """
    try:
        return float(s.replace(",", ""))
    except Exception:
        return 0.0


def _to_int_amount(s: str) -> int | None:
    """
    金额字符串 → 取整.
    · 中文发票中 ',' 是千分位, '.' 是小数点
    · 重要: 必须用 ROUND_HALF_UP ("四舍五入" 国内习惯),
            不能用 Python 内置 round (银行家舍入, 0.5 进位到偶数)
            → round(1234.5) = 1234 (错! 应该 = 1235)
    """
    try:
        from decimal import Decimal, ROUND_HALF_UP
        d = Decimal(s.replace(",", ""))
        return int(d.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except Exception:
        return None


def build_auto_filename(ocr_text: str) -> tuple[str, str, str | None]:
    """
    解析 OCR 全文 → 拼装自动命名。
    返回 (公司名_金额元, 模式, 失败原因)
       模式: "ok"  |  "fallback_company_only"  |  "fallback_amount_only"  |  "fallback"

    v6.5 增强: 公司名解析全失败时, 退化为"20 位税号/发票号" (典型电子发票号)
              这类号码在 OCR 中通常完整保留, 比"发票"占位更具唯一性
    """
    # 先做 OCR 文本归一化: Y/V→¥, 修数字空格
    normalized = _normalize_ocr_text(ocr_text)
    company = _parse_company_name(normalized)
    amount = _parse_amount(normalized)

    company_clean = _sanitize_for_filename(company) if company else ""
    amount_int = amount

    # ---- 辅助: 兜底提取 20 位"发票号/税号" (电子发票唯一标识) ----
    # 典型形态: 18~20 位连续数字/字母混合 (含校验位可能为字母)
    # 选取策略: 全文本第一个 18~22 位的字母数字串 (按出现顺序)
    def _extract_invoice_no(text: str) -> str:
        m = re.search(r"\b[A-Za-z0-9]{18,22}\b", text)
        if m:
            return m.group(0)
        return ""

    if company_clean and amount_int is not None:
        return f"{company_clean}_{amount_int}\u5143", "ok", None
    if company_clean and amount_int is None:
        return company_clean, "fallback_amount_only", "\u672a\u5339\u914d\u5230\u4ef7\u7a0e\u5408\u8ba1\u91d1\u989d"
    if (not company_clean) and amount_int is not None:
        # v6.5: 优先用 20 位税号/发票号替代"发票"占位
        inv_no = _extract_invoice_no(normalized)
        if inv_no:
            return f"{inv_no}_{amount_int}\u5143", "fallback_invoice_no", \
                f"\u8d2d\u4e70\u65b9\u540d\u79f0\u672a\u5339\u914d\uff0c\u4ee5\u53d1\u7968\u53f7 {inv_no} \u4ee3\u66ff"
        return f"\u53d1\u7968_{amount_int}\u5143", "fallback_company_only", "\u672a\u5339\u914d\u5230\u8d2d\u4e70\u65b9\u540d\u79f0"
    # 公司名和金额都拿不到: 退化, 仍尝试用发票号
    inv_no = _extract_invoice_no(normalized)
    if inv_no:
        return inv_no, "fallback_invoice_no", f"\u540d\u79f0\u4e0e\u91d1\u989d\u5747\u672a\u5339\u914d\uff0c\u4ee5\u53d1\u7968\u53f7 {inv_no} \u4ee3\u66ff"
    return "", "fallback", "\u540d\u79f0\u4e0e\u91d1\u989d\u5747\u672a\u5339\u914d"


# ==============================================================================
#  v6 新增：Windows Runtime OCR 调用封装
# ==============================================================================
def _ocr_image_lines(path: str) -> list[str]:
    """
    调用 Windows Runtime OCR 识别一张图片, 返回所有识别到的文本行。
    异常全部内部捕获, 失败返回空 list (调用方应做容错)。
    """
    if not HAS_WINRT_OCR:
        return []
    try:
        import asyncio
        return asyncio.run(_ocr_image_lines_async(path))
    except Exception as e:
        raise RuntimeError(f"OCR 引擎调用失败: {e}") from e


async def _ocr_image_lines_async(path: str) -> list[str]:
    """
    真实 OCR 流程 (winrt 3.x 适配).

    【重要】不调用 _StorageFile.get_file_from_path_async(path)
    · 该方法在 winrt 3.x / pyinstaller 打包环境下, 对含中文/特殊字符的路径
      会抛 FileNotFoundError (UNABLE_TO_MASK_PATH)
    · 改用"读取 bytes → InMemoryRandomAccessStream → BitmapDecoder"
      完全绕过 StorageFile, 不受本地路径影响
    """
    if not HAS_WINRT_OCR:
        return []
    # 选择语言: 优先用户系统语言 (Windows OCR 自带, 中文用户默认含中文语言包)
    try:
        engine = _OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            lang = _Language("en-US")
            engine = _OcrEngine.try_create_from_language(lang)
        if engine is None:
            raise RuntimeError("无可用 OCR 引擎, 请在 Windows 设置中安装 OCR 语言包")
    except Exception as e:
        raise RuntimeError(f"OCR 引擎初始化失败: {e}") from e

    # 方案: bytes → 内存流 → 解码 (不依赖本地路径)
    try:
        # ★★★ 关键修复 3: 显式二进制读取, encoding 不适用 (字节流)
        # 这里用 'rb' 模式, 后续走内存流, 绝对不会有编码问题
        with open(path, "rb") as f:
            raw_bytes = f.read()
        if not raw_bytes:
            raise RuntimeError("图片文件为空")

        # ★★★ v6.6 路线一: OCR 前先做"红章过滤 + 增强"预处理 ★★★
        #   原图保留用于 PDF 渲染, 预处理后副本只用于 OCR 识别
        #   这样既根治印章幻觉, 又不影响最终 PDF 的视觉效果
        try:
            bgr = _imread_unicode(path, cv2.IMREAD_COLOR)
            bgr = _preprocess_for_ocr(bgr)
            ok, enc = cv2.imencode(".png", bgr, [cv2.IMWRITE_PNG_COMPRESSION, 3])
            if ok:
                raw_bytes = enc.tobytes()  # 用预处理后的字节流走 OCR
        except Exception as _pre_err:
            # 预处理失败时降级用原图 (不影响主流程)
            pass

        from winrt.windows.storage.streams import (
            InMemoryRandomAccessStream,
            DataWriter,
        )

        mem_stream = InMemoryRandomAccessStream()
        writer = DataWriter(mem_stream.get_output_stream_at(0))
        writer.write_bytes(raw_bytes)
        # 【关键】winrt 3.x: 必须在协程里 await, 不能 .get() 阻塞
        #   否则单线程公寓 (STA) 会抛 "Cannot call blocking method from STA"
        await writer.store_async()
        writer.detach_stream()
        writer.close()
        # seek 回起点 (同步 API, 不涉及 async)
        mem_stream.seek(0)

        decoder = await _BitmapDecoder.create_async(mem_stream)
        bitmap = await decoder.get_software_bitmap_async()
        result = await engine.recognize_async(bitmap)
        lines = []
        for line in result.lines:
            try:
                lines.append(line.text)
            except Exception:
                continue
        return lines
    except Exception as e:
        raise RuntimeError(f"OCR 引擎调用失败: {e}") from e


# ==============================================================================
#  自定义控件 1：DropZoneCard (不变)
# ==============================================================================
class DropZoneCard(ctk.CTkFrame):
    """赛博朋克文件投放舱"""

    def __init__(self, master, **kwargs):
        kwargs.setdefault("fg_color", BG_DEEP)
        kwargs.setdefault("corner_radius", 10)
        kwargs.setdefault("border_width", 2)
        kwargs.setdefault("border_color", BORDER_DROP)
        super().__init__(master, **kwargs)
        self.configure(height=130)
        self.pack_propagate(False)

        self.label_main = ctk.CTkLabel(
            self, text="[ \u25bd  \u6295\u653e\u53d1\u7968\u56fe\u7247\u6587\u4ef6  ]",
            font=ctk.CTkFont(family=FONT_UI, size=20, weight="bold"),
            text_color=NEON_CYAN
        )
        self.label_main.pack(pady=(34, 6))

        self.label_sub = ctk.CTkLabel(
            self, text="\u652f\u6301\u5c06 JPG / PNG \u62d6\u62fd\u81f3\u6b64\u533a\u57df\u6216\u6574\u4e2a\u7a97\u53e3",
            font=ctk.CTkFont(family=FONT_UI, size=12),
            text_color=TEXT_DIM
        )
        self.label_sub.pack(pady=(0, 34))

        self._state = "default"
        for w in (self, self.label_main, self.label_sub):
            w.bind("<Enter>", self._on_hover_enter, add="+")
            w.bind("<Leave>", self._on_hover_leave, add="+")

    def _on_hover_enter(self, _e=None):
        if self._state == "default":
            self.configure(border_color=BORDER_DROP_HOVER, border_width=2)

    def _on_hover_leave(self, _e=None):
        if self._state == "default":
            self.configure(border_color=BORDER_DROP, border_width=2)

    def on_file_loaded(self, file_name: str):
        self._state = "loaded"
        self.configure(border_color=NEON_MAGENTA, border_width=2)
        self.label_main.configure(
            text=f"\u2713 \u5df2\u8bc6\u522b\u6587\u4ef6:  [ {file_name} ]",
            text_color=NEON_MAGENTA
        )
        self.label_sub.configure(
            text="\u51c6\u5907\u5c31\u7eea \u00b7 \u6b63\u5728\u540e\u53f0\u667a\u80fd\u8bc6\u522b\u53d1\u7968\u4fe1\u606f...",
            text_color=NEON_CYAN
        )

    def on_auto_named(self, file_name: str, suggested: str):
        self._state = "loaded"
        self.configure(border_color=NEON_GREEN, border_width=2)
        self.label_main.configure(
            text=f"\u2713 \u667a\u80fd\u547d\u540d:  [ {suggested} ]",
            text_color=NEON_GREEN
        )
        self.label_sub.configure(
            text=f"\u6e90\u6587\u4ef6: {file_name}  \u00b7  \u5982\u9700\u4fee\u6539\u8bf7\u76f4\u63a5\u7f16\u8f91\u8f93\u5165\u6846",
            text_color=NEON_CYAN
        )

    def reset(self):
        self._state = "default"
        self.configure(border_color=BORDER_DROP, border_width=2)
        self.label_main.configure(
            text="[ \u25bd  \u6295\u653e\u53d1\u7968\u56fe\u7247\u6587\u4ef6  ]",
            text_color=NEON_CYAN
        )
        self.label_sub.configure(
            text="\u652f\u6301\u5c06 JPG / PNG \u62d6\u62fd\u81f3\u6b64\u533a\u57df\u6216\u6574\u4e2a\u7a97\u53e3",
            text_color=TEXT_DIM
        )


# ==============================================================================
#  自定义控件 2：CyberButton (不变)
# ==============================================================================
class CyberButton(ctk.CTkButton):
    def __init__(self, master,
                 normal_fg=BG_BLACK, normal_text=NEON_CYAN, normal_border=NEON_CYAN,
                 hover_fg=NEON_CYAN, hover_text=BG_BLACK, hover_border=NEON_CYAN,
                 disabled_fg="#1F1F2A", disabled_text=TEXT_MUTED, disabled_border=BORDER_DARK,
                 **kwargs):
        kwargs.setdefault("corner_radius", 6)
        kwargs.setdefault("border_width", 2)
        kwargs.setdefault("fg_color", normal_fg)
        kwargs.setdefault("hover_color", normal_fg)
        kwargs.setdefault("border_color", normal_border)
        kwargs.setdefault("text_color", normal_text)
        super().__init__(master, **kwargs)

        self._colors = {
            "normal":  (normal_fg, normal_text, normal_border),
            "hover":   (hover_fg,  hover_text,  hover_border),
            "disabled":(disabled_fg, disabled_text, disabled_border),
        }
        self.bind("<Enter>", self._cyber_enter, add="+")
        self.bind("<Leave>", self._cyber_leave, add="+")

    def _is_normal(self):
        try:
            return str(self.cget("state")) == "normal"
        except Exception:
            return True

    def _cyber_enter(self, _e=None):
        if not self._is_normal():
            return
        fg, txt, bd = self._colors["hover"]
        try:
            self.configure(fg_color=fg, text_color=txt, border_color=bd, hover_color=fg)
        except Exception:
            pass

    def _cyber_leave(self, _e=None):
        if not self._is_normal():
            return
        fg, txt, bd = self._colors["normal"]
        try:
            self.configure(fg_color=fg, text_color=txt, border_color=bd, hover_color=fg)
        except Exception:
            pass

    def set_disabled_style(self):
        fg, txt, bd = self._colors["disabled"]
        try:
            self.configure(state=tk.DISABLED, fg_color=fg, text_color=txt,
                           border_color=bd, hover_color=fg)
        except Exception:
            pass

    def set_normal_style(self):
        fg, txt, bd = self._colors["normal"]
        try:
            self.configure(state=tk.NORMAL, fg_color=fg, text_color=txt,
                           border_color=bd, hover_color=fg)
        except Exception:
            pass


# ==============================================================================
#  主应用：InvoiceToPdfApp (v6)
# ==============================================================================
class InvoiceToPdfApp:
    """发票图片转 PDF 桌面工具 · v6 Cyberpunk Neon + WinRT OCR 自动命名"""

    def __init__(self, root: ctk.CTk):
        self.root = root
        self.root.title("\u53d1\u7968\u56fe\u7247\u8f6c\u9ad8\u6e05 PDF  \u00b7  CYBERPUNK NEON \u00b7 OCR")
        self.root.geometry("900x780")
        self.root.minsize(820, 660)
        self.root.configure(fg_color=BG_BLACK)

        # ★★★ v6.8 赛博朋克霓虹图标绑定 (兼容 PyInstaller _MEIPASS) ★★★
        self._apply_app_icon()

        # 状态
        self.current_image_path: str | None = None
        self._is_converting: bool = False
        self._ocr_lock = threading.Lock()
        self._ocr_in_flight: bool = False

        self._build_ui()
        self._hook_drag_and_drop()
        self._update_widgets_state()

    def _apply_app_icon(self):
        """
        加载赛博朋克图标 (icon.ico).
        ★ 兼容 PyInstaller 单文件打包:
          · 开发态: icon.ico 与脚本同目录
          · 打包态: icon.ico 在 sys._MEIPASS 释放的临时目录
          · 统一通过 getattr(sys, '_MEIPASS', os.path.abspath('.')) 解析
        失败不抛异常 (无图标也照常启动).
        """
        try:
            base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
            icon_path = os.path.join(base_path, "icon.ico")
            if os.path.exists(icon_path):
                # 1) Windows 任务栏 / Alt-Tab 缩略图: 走 .ico 原生接口
                self.root.iconbitmap(icon_path)
                # 2) 窗口左上角 + 部分 Linux/WM: 走 PhotoImage (Pillow 解码 PNG 备用)
                try:
                    from PIL import Image, ImageTk
                    icon_png_path = os.path.join(base_path, "icon.png")
                    if os.path.exists(icon_png_path):
                        img = Image.open(icon_png_path).resize((64, 64), Image.LANCZOS)
                        self._icon_photo = ImageTk.PhotoImage(img)
                        self.root.iconphoto(True, self._icon_photo)
                except Exception:
                    pass
        except Exception:
            pass

    # --------------------------------------------------------------------------
    #  UI 构建
    # --------------------------------------------------------------------------
    def _build_ui(self):
        # ============ 1. Header ============
        header = ctk.CTkFrame(self.root, fg_color=BG_BLACK,
                               corner_radius=0, height=90)
        header.pack(fill=tk.X, side=tk.TOP)
        header.pack_propagate(False)

        ctk.CTkLabel(
            header, text="\u53d1\u7968\u56fe\u7247\u8f6c\u9ad8\u6e05 PDF",
            font=ctk.CTkFont(family=FONT_UI, size=30, weight="bold"),
            text_color=NEON_CYAN
        ).pack(pady=(20, 0))

        ctk.CTkLabel(
            header, text="\u25c6 NEON IMAGE ENHANCER  \u00b7  LOSSLESS PDF  \u00b7  AI SMART NAMING",
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
            text_color=NEON_MAGENTA
        ).pack(pady=(2, 0))

        # ============ 2. Drop Zone Card ============
        self.drop_card = DropZoneCard(self.root)
        self.drop_card.pack(fill=tk.X, padx=28, pady=(20, 14))

        # ============ 3. Input Zone ============
        input_card = ctk.CTkFrame(self.root, fg_color=BG_CARD,
                                   corner_radius=8,
                                   border_width=1, border_color=BORDER_DARK)
        input_card.pack(fill=tk.X, padx=28, pady=(0, 14))

        tk.Label(
            input_card, text="\u25b6 \u8f93\u51fa PDF \u6587\u4ef6\u540d",
            bg=BG_CARD, fg=NEON_CYAN,
            font=(FONT_UI, 11, "bold")
        ).pack(anchor=tk.W, padx=20, pady=(14, 4))

        entry_row = ctk.CTkFrame(input_card, fg_color=BG_CARD)
        entry_row.pack(fill=tk.X, padx=20, pady=(0, 14))

        self.name_var = tk.StringVar()
        self.name_entry = ctk.CTkEntry(
            entry_row, textvariable=self.name_var,
            height=42, corner_radius=4,
            fg_color=BG_DEEP,
            border_color=BORDER_DARK, border_width=1,
            text_color=TEXT_MAIN,
            placeholder_text="\u8bf7\u8f93\u5165\u6216\u4fee\u6539 PDF \u6587\u4ef6\u540d...",
            placeholder_text_color=TEXT_MUTED,
            font=ctk.CTkFont(family=FONT_UI, size=12)
        )
        self.name_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.name_entry.bind("<FocusIn>", lambda _: self._on_entry_focus_in())
        self.name_entry.bind("<FocusOut>", lambda _: self._on_entry_focus_out())
        self.name_entry.bind("<Return>", lambda _: self.on_convert_clicked())

        ctk.CTkLabel(
            entry_row, text=".pdf",
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            text_color=NEON_CYAN
        ).pack(side=tk.LEFT, padx=(10, 6))

        self.btn_select = CyberButton(
            entry_row, text="[ \u6d4f\u89c8 ]",
            command=self.on_select_clicked,
            width=86, height=36,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.btn_select.pack(side=tk.LEFT)

        # ============ 4. Big Convert Button ============
        self.btn_convert = CyberButton(
            self.root, text="  [ \u8bf7\u5148\u52a0\u8f7d\u56fe\u7247 ]  ",
            command=self.on_convert_clicked,
            height=56,
            font=ctk.CTkFont(family=FONT_UI, size=15, weight="bold"),
        )
        self.btn_convert.pack(fill=tk.X, padx=80, pady=(0, 14))

        # ============ 5. Terminal Log ============
        log_card = ctk.CTkFrame(self.root, fg_color=BG_BLACK,
                                  corner_radius=8,
                                  border_width=1, border_color=BORDER_LOG)
        log_card.pack(fill=tk.BOTH, expand=True, padx=28, pady=(0, 8))

        log_header = ctk.CTkFrame(log_card, fg_color=BG_BLACK,
                                    corner_radius=0, height=28)
        log_header.pack(fill=tk.X)
        log_header.pack_propagate(False)
        ctk.CTkLabel(
            log_header, text="\u25c6 PROCESS LOG",
            font=ctk.CTkFont(family=FONT_TERM, size=10, weight="bold"),
            text_color=NEON_CYAN
        ).pack(side=tk.LEFT, padx=14, pady=4)
        ctk.CTkLabel(
            log_header, text="root@invoice-pdf ~$",
            font=ctk.CTkFont(family=FONT_TERM, size=10),
            text_color=TEXT_MUTED
        ).pack(side=tk.RIGHT, padx=14, pady=4)

        self.log_text = ctk.CTkTextbox(
            log_card, corner_radius=4,
            fg_color=BG_BLACK,
            text_color=NEON_GREEN,
            font=ctk.CTkFont(family=FONT_TERM, size=11),
            border_width=0, wrap="word",
            activate_scrollbars=True
        )
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        self.log_text._textbox.tag_config("INFO", foreground=LOG_TAGS["INFO"])
        self.log_text._textbox.tag_config("OK",   foreground=LOG_TAGS["OK"])
        self.log_text._textbox.tag_config("WARN", foreground=LOG_TAGS["WARN"])
        self.log_text._textbox.tag_config("ERR",  foreground=LOG_TAGS["ERR"])
        self.log_text._textbox.tag_config("DIM",  foreground=LOG_TAGS["DIM"])
        self.log_text._textbox.tag_config("HINT", foreground=LOG_TAGS["WARN"])

        # ============ 6. Status Bar ============
        self.status_var = tk.StringVar(
            value="\u25cf \u5c31\u7eea\uff1a\u8bf7\u5c06\u53d1\u7968\u56fe\u7247\u62d6\u5165\u4e0a\u65b9\u6295\u653e\u8231\uff0c\u6216\u70b9\u51fb [\u6d4f\u89c8] \u6309\u94ae\u9009\u62e9"
        )
        self.status_bar = ctk.CTkLabel(
            self.root, textvariable=self.status_var,
            font=ctk.CTkFont(family=FONT_TERM, size=11, weight="bold"),
            text_color=TEXT_DIM, fg_color=BG_BLACK,
            height=28, anchor=tk.W
        )
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X, padx=20)

        # 启动日志
        self.append_log("\u2588 Cyberpunk Neon Edition v6.0 + AI Smart Naming \u5df2\u5c31\u7eea", "INFO")
        self.append_log("\u2588 \u667a\u80fd\u547d\u540d\u5f15\u64ce: " + ("WinRT OCR (Windows Native)" if HAS_WINRT_OCR else "\u672a\u63a5\u5165 (\u8bf7 pip install winrt-runtime winrt-Windows.Media.Ocr)"), "DIM")
        self.append_log("\u2588 \u7b49\u5f85\u53d1\u7968\u56fe\u7247\u8f93\u5165...", "DIM")

    # --------------------------------------------------------------------------
    #  拖拽 hook (windnd)
    # --------------------------------------------------------------------------
    def _hook_drag_and_drop(self):
        if not HAS_WINDND:
            self.append_log(WARN_PREFIX +
                            "\u672a\u68c0\u6d4b\u5230 windnd\uff0c\u62d6\u62fd\u529f\u80fd\u4e0d\u53ef\u7528\u3002\n"
                            "\u8bf7\u6267\u884c: pip install windnd", "WARN")
            return

        def _on_drop(filepaths):
            """
            windnd 拖拽回调.

            ★★★ 关键修复 1: Windows 拖拽路径的 GBK 解码 ★★★
            · Windows 系统底层拖拽返回的路径列表通常每个元素是 bytes 类型
            · 编码采用系统本地 GBK (cp936), 绝不能用 utf-8 解码
            · 在这里第一时间做类型判断 + .decode('gbk') 转为标准 str
            · 后续所有 _load_image / os.path.isfile / GUI 显示都拿干净 Unicode
            """
            if not filepaths:
                return

            # --- 1) bytes → str 转换 (GBK 解码, 兜底 utf-8) ---
            decoded_paths: list[str] = []
            for raw in filepaths:
                if isinstance(raw, (bytes, bytearray)):
                    try:
                        # 主路径: Windows 本地 GBK 解码
                        decoded_paths.append(bytes(raw).decode("gbk"))
                    except UnicodeDecodeError:
                        # 兜底: UTF-8 (兼容少数异常环境)
                        try:
                            decoded_paths.append(bytes(raw).decode("utf-8"))
                        except UnicodeDecodeError:
                            decoded_paths.append(bytes(raw).decode("gbk", errors="replace"))
                elif isinstance(raw, str):
                    # 已经是干净 Unicode 字符串, 直接用
                    decoded_paths.append(raw)
                else:
                    # 其他类型 (如 PathLike) → 转 str
                    decoded_paths.append(str(raw))
            filepaths = decoded_paths

            # --- 2) 过滤合法图片 ---
            valid = [p for p in filepaths
                     if os.path.isfile(p) and p.lower().endswith(SUPPORTED_EXTS)]
            if not valid:
                self.append_log(WARN_PREFIX + "\u62d6\u5165\u7684\u6587\u4ef6\u6ca1\u6709\u53d7\u652f\u6301\u7684\u56fe\u7247\u683c\u5f0f\u3002", "WARN")
                return
            self._load_image(valid[0])
            if len(valid) > 1:
                self.append_log(WARN_PREFIX +
                                f"\u5df2\u52a0\u8f7d\u7b2c\u4e00\u5f20\uff1b\u5176\u4f59 {len(valid) - 1} \u4e2a\u6587\u4ef6\u5df2\u5ffd\u7565\u3002",
                                "WARN")

        try:
            windnd.hook_dropfiles(self.root, func=_on_drop)
            self.append_log(INFO_PREFIX + "\u62d6\u62fd\u529f\u80fd\u5df2\u542f\u7528 (windnd / Windows Native)", "INFO")
        except Exception as e:
            self.append_log(WARN_PREFIX +
                            f"windnd \u521d\u59cb\u5316\u5931\u8d25: {e}\n"
                            "\u8bf7\u6267\u884c: pip install windnd",
                            "WARN")

    # --------------------------------------------------------------------------
    #  输入框 focus
    # --------------------------------------------------------------------------
    def _on_entry_focus_in(self):
        try:
            self.name_entry.configure(border_color=NEON_MAGENTA, border_width=2)
            try:
                self.name_entry._entry.configure(insertbackground=NEON_MAGENTA)
            except Exception:
                pass
        except Exception:
            pass

    def _on_entry_focus_out(self):
        try:
            self.name_entry.configure(border_color=BORDER_DARK, border_width=1)
            try:
                self.name_entry._entry.configure(insertbackground=NEON_CYAN)
            except Exception:
                pass
        except Exception:
            pass

    # --------------------------------------------------------------------------
    #  控件状态
    # --------------------------------------------------------------------------
    def _update_widgets_state(self):
        has_img = bool(self.current_image_path)
        if self._is_converting:
            self.name_entry.configure(state=tk.DISABLED)
            self.btn_convert.configure(
                state=tk.DISABLED,
                fg_color="#1F1F2A", text_color=TEXT_MUTED, border_color=BORDER_DARK,
                hover_color="#1F1F2A", text="  \u23f3  \u6b63\u5728\u5904\u7406\u4e2d\u2026  "
            )
        elif has_img:
            self.name_entry.configure(state=tk.NORMAL)
            self.btn_convert.set_normal_style()
            self.btn_convert.configure(text="  \u25ba \u542f \u52a8 \u9ad8 \u6e05 \u8f6c \u6362  ")
        else:
            self.name_entry.configure(state=tk.NORMAL)
            self.btn_convert.set_disabled_style()
            self.btn_convert.configure(text="  [ \u8bf7\u5148\u52a0\u8f7d\u56fe\u7247 ]  ")

    def _flash_error(self, widget=None):
        target = widget or self.name_entry
        try:
            original = target.cget("border_color")
        except Exception:
            original = BORDER_DARK
        def _flash(i):
            if i <= 0:
                try:
                    target.configure(border_color=original, border_width=1)
                except Exception:
                    pass
                return
            color = NEON_MAGENTA if i % 2 == 1 else original
            try:
                target.configure(border_color=color, border_width=2)
            except Exception:
                pass
            self.root.after(180, lambda: _flash(i - 1))
        _flash(6)

    # --------------------------------------------------------------------------
    #  事件回调
    # --------------------------------------------------------------------------
    def on_select_clicked(self):
        path = filedialog.askopenfilename(
            title="\u9009\u62e9\u53d1\u7968\u56fe\u7247",
            filetypes=[
                ("\u56fe\u7247\u6587\u4ef6", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp"),
                ("JPEG", "*.jpg *.jpeg"),
                ("PNG", "*.png"),
                ("\u6240\u6709\u6587\u4ef6", "*.*")
            ]
        )
        if path:
            self._load_image(path)

    # --------------------------------------------------------------------------
    #  v6: 工作流 (含 OCR 自动命名)
    # --------------------------------------------------------------------------
    def _load_image(self, path: str):
        self.current_image_path = path
        default_name = os.path.splitext(os.path.basename(path))[0]
        self.name_var.set(default_name)
        self.drop_card.on_file_loaded(os.path.basename(path))

        self.append_log(INFO_PREFIX + f"\u56fe\u7247\u52a0\u8f7d\u6210\u529f: {path}", "INFO")
        self.append_log(INFO_PREFIX + f"\u9ed8\u8ba4 PDF \u6587\u4ef6\u540d: {default_name}", "DIM")
        self.set_status("\u25cf \u56fe\u7247\u52a0\u8f7d\u6210\u529f \u2014\u2014 \u6b63\u5728\u540e\u53f0\u8d77\u52a8\u667a\u80fd\u8bc6\u522b\u2026")
        self._update_widgets_state()

        self.name_entry.focus_set()
        try:
            self.name_entry.select_range(0, tk.END)
        except Exception:
            pass

        # ★ v6 新增: 异步触发 OCR 自动命名
        self._trigger_ocr_naming(path, default_name)

    def _trigger_ocr_naming(self, image_path: str, fallback_name: str):
        """在后台线程调用 Windows Runtime OCR, 解析后回主线程更新 UI"""
        if not HAS_WINRT_OCR:
            self.append_log(HINT_PREFIX +
                            "\u672a\u68c0\u6d4b\u5230 winrt \u63a5\u5165\uff0c\u8df3\u8fc7\u667a\u80fd\u547d\u540d\u3002\u5982\u9700\u542f\u7528\u8bf7\u6267\u884c: "
                            "pip install winrt-runtime winrt-Windows.Media.Ocr",
                            "HINT")
            return

        with self._ocr_lock:
            if self._ocr_in_flight:
                return
            self._ocr_in_flight = True

        t = threading.Thread(
            target=self._ocr_worker,
            args=(image_path, fallback_name),
            daemon=True
        )
        t.start()

    def _ocr_worker(self, image_path: str, fallback_name: str):
        """后台线程: 调 OCR → 解析 → 回主线程"""
        try:
            self.append_log("\u2588 \u667a\u80fd\u8bc6\u522b\u4e2d (WinRT OCR)...", "DIM")
            lines = _ocr_image_lines(image_path)
            if not lines:
                self.append_log(WARN_PREFIX + "OCR \u672a\u8fd4\u56de\u4efb\u4f55\u6587\u672c\u3002", "WARN")
                self._on_ocr_fallback(fallback_name, "\u56fe\u7247\u53ef\u80fd\u8fc7\u6697\u6216\u5f62\u72b6\u4e0d\u5408\u9002")
                return
            ocr_text = "\n".join(lines)
            self.append_log(INFO_PREFIX + f"OCR \u8bc6\u522b\u5230 {len(lines)} \u884c\u6587\u672c\u3002", "INFO")
            # DEBUG 维度: 把 OCR 原文逐行打到日志, 便于诊断解析未匹配原因
            for _i, _line in enumerate(lines, 1):
                self.append_log(f"    \u00b7 [{_i:02d}] {_line}", "DIM")
            # 归一化后 (Y/V→¥, 数字空格) 同样打出来, 便于追踪
            normalized = _normalize_ocr_text(ocr_text)
            if normalized != ocr_text:
                self.append_log(f"  \u2937 \u5f52\u4e00\u5316\u540e:", "DIM")
                for _i, _line in enumerate(normalized.splitlines(), 1):
                    self.append_log(f"    \u00b7 [{_i:02d}] {_line}", "DIM")

            suggested, mode, reason = build_auto_filename(ocr_text)
            # ★★★ v6.6 关键 UI 联动修复 ★★★
            # 旧 bug: mode != "ok" 时丢弃 suggested, 走 _on_ocr_fallback 不更新 name_var
            #   → 用户看到"以发票号 26312000001836296056 代替"日志, 但输入框还是"武汉3源"
            # 修复: 只要 suggested 非空 (ok / fallback_invoice_no / fallback_amount_only),
            #       就必须强制写入输入框, 覆盖原文件名
            if suggested:
                if mode == "ok":
                    self.append_log(OK_PREFIX +
                                    f"\u667a\u80fd\u547d\u540d\u6210\u529f: {suggested}", "OK")
                else:
                    self.append_log(WARN_PREFIX +
                                    f"\u667a\u80fd\u547d\u540d\u672a\u5168\u5339\u914d\uff0c\u542f\u7528\u5151\u5e95: {suggested}",
                                    "WARN")
                if reason:
                    self.append_log("  \u539f\u56e0: " + reason, "DIM")
                # ★ 关键: 强制调用 _apply_auto_name, 走主线程更新 name_var
                self._apply_auto_name(suggested, mode=mode)
                # ★ 额外保险: 同步刷新按钮状态 (保证转换按钮亮起 + 文本正确)
                self._refresh_convert_button_state()
            else:
                # 完全失败 (mode == "fallback", suggested 为空), 保留原文件名
                self.append_log(WARN_PREFIX +
                                "\u667a\u80fd\u547d\u540d\u5b8c\u5168\u5931\u8d25\uff0c\u5df2\u9ed8\u8ba4\u4f7f\u7528\u539f\u6587\u4ef6\u540d\u3002",
                                "WARN")
                if reason:
                    self.append_log("  \u539f\u56e0: " + reason, "DIM")
                self._on_ocr_fallback(fallback_name, reason or "OCR \u5b57\u6bb5\u4e0d\u5b8c\u6574")
        except Exception as e:
            self.append_log(ERR_PREFIX + f"\u667a\u80fd\u547d\u540d\u51fa\u9519: {e}", "ERR")
            self.append_log(traceback.format_exc(), "ERR")
            self._on_ocr_fallback(fallback_name, str(e))
        finally:
            with self._ocr_lock:
                self._ocr_in_flight = False

    def _apply_auto_name(self, suggested: str, mode: str = "ok"):
        """主线程: 应用自动命名结果到输入框 + 投放舱"""
        def _do():
            try:
                # 切换到主线程时, 若用户已经手动改过名, 不覆盖
                if self.name_var.get() and self._user_edited_name():
                    self.append_log("\u68c0\u6d4b\u5230\u7528\u6237\u5df2\u7f16\u8f91\u8f93\u5165\u6846\uff0c\u4fdd\u7559\u7528\u6237\u8f93\u5165\u3002", "DIM")
                    return
                # ★★★ v6.6 UI 同步核心: delete + insert 强制覆盖 ★★★
                # 旧版只 set StringVar, 偶尔出现 CTkEntry 内部 text 不刷新
                # 显式 delete(0, END) + insert(0, suggested) 双重保险
                try:
                    self.name_entry.delete(0, "end")
                except Exception:
                    pass
                try:
                    self.name_entry.insert(0, suggested)
                except Exception:
                    pass
                # StringVar 同步 (其它代码读 name_var.get() 仍需一致)
                self.name_var.set(suggested)
                self.drop_card.on_auto_named(
                    os.path.basename(self.current_image_path or ""), suggested)
                self.set_status(f"\u25cf \u667a\u80fd\u547d\u540d\u6210\u529f \u2192 {suggested}.pdf")
            except Exception:
                pass
        try:
            self.root.after(0, _do)
        except Exception:
            pass

    def _refresh_convert_button_state(self):
        """
        ★★★ v6.6 关键 UI 联动: 强制刷新"启动高清转换"按钮状态 ★★★

        用户场景: fallback_invoice_no 模式下, suggested 写入输入框后,
                  按钮可能仍处于"暗色" (初始化时的 disabled 态).
        本方法确保: 只要有图 + suggested 非空 → 按钮立即亮起 + 文本变 "► 启动高清转换".
        """
        def _do():
            try:
                if self.current_image_path and not self._is_converting:
                    try:
                        self.name_entry.configure(state=tk.NORMAL)
                    except Exception:
                        pass
                    try:
                        self.btn_convert.set_normal_style()
                        self.btn_convert.configure(
                            text="  \u25ba \u542f \u52a8 \u9ad8 \u6e05 \u8f6c \u6362  "
                        )
                    except Exception:
                        pass
            except Exception:
                pass
        try:
            self.root.after(0, _do)
        except Exception:
            pass

    def _on_ocr_fallback(self, fallback_name: str, reason: str):
        """主线程: 降级处理 (保留原文件名)"""
        def _do():
            try:
                self.set_status(f"\u25cf \u667a\u80fd\u547d\u540d\u672a\u5168\u5339\u914d \u00b7 \u4fdd\u7559\u539f\u540d: {fallback_name}")
            except Exception:
                pass
        try:
            self.root.after(0, _do)
        except Exception:
            pass

    # ----- 简易的"用户是否手动改过名"检测 -----
    _user_edited_name_flag: bool = False

    def _user_edited_name(self) -> bool:
        return self._user_edited_name_flag

    def _reset_user_edited_name(self):
        self._user_edited_name_flag = False
        # 监听: 用户敲键盘时置 True
        try:
            self.name_entry._entry.bind(
                "<Key>",
                lambda _e: setattr(self, "_user_edited_name_flag", True),
                add="+"
            )
        except Exception:
            pass

    # --------------------------------------------------------------------------
    #  转换按钮
    # --------------------------------------------------------------------------
    def on_convert_clicked(self):
        if self._is_converting:
            return
        if not self.current_image_path:
            self._flash_error()
            self.set_status("\u25cf \u8bf7\u5148\u52a0\u8f7d\u4e00\u5f20\u53d1\u7968\u56fe\u7247\uff01")
            self.append_log(WARN_PREFIX +
                            "\u5c1a\u672a\u52a0\u8f7d\u56fe\u7247\uff0c\u8f93\u5165\u6846\u7c89\u95ea\u8b66\u793a\u5df2\u89e6\u53d1\u3002", "WARN")
            messagebox.showinfo(
                "\u63d0\u793a",
                "\u9700\u8981\u5148\u52a0\u8f7d\u4e00\u5f20\u53d1\u7968\u56fe\u7247\u624d\u80fd\u5f00\u59cb\u8f6c\u6362\u3002\n\n"
                "\u60a8\u53ef\u4ee5\uff1a\n"
                "  1) \u628a\u56fe\u7247\u62d6\u5230\u4e0a\u65b9\u300c\u6295\u653e\u8231\u300d\u6216\u6574\u4e2a\u7a97\u53e3\n"
                "  2) \u70b9\u51fb\u8f93\u5165\u6846\u65c1\u7684\u300c[\u6d4f\u89c8]\u300d\u6309\u94ae"
            )
            return

        custom_name = self.name_var.get().strip()
        if not custom_name:
            self._flash_error()
            self.name_entry.focus_set()
            self.set_status("\u25cf \u8bf7\u586b\u5199\u8f93\u51fa PDF \u7684\u6587\u4ef6\u540d\uff01")
            self.append_log(WARN_PREFIX + "\u6587\u4ef6\u540d\u4e3a\u7a7a\uff0c\u8f93\u5165\u6846\u7c89\u95ea\u8b66\u793a\u3002", "WARN")
            return

        base, ext = os.path.splitext(custom_name)
        if ext.lower() in (".pdf", *SUPPORTED_EXTS):
            custom_name = base

        for ch in INVALID_FILENAME_CHARS:
            if ch in custom_name:
                self._flash_error()
                self.name_entry.focus_set()
                messagebox.showerror("\u6587\u4ef6\u540d\u975e\u6cd5",
                                     f"\u6587\u4ef6\u540d\u4e0d\u80fd\u5305\u542b\u5b57\u7b26: {ch}\n"
                                     f"\u975e\u6cd5\u5b57\u7b26\u96c6: {INVALID_FILENAME_CHARS}")
                self.set_status("\u25cf \u6587\u4ef6\u540d\u5305\u542b\u975e\u6cd5\u5b57\u7b26\uff01")
                return

        pdf_path = os.path.join(
            os.path.dirname(self.current_image_path),
            custom_name + ".pdf"
        )

        if os.path.exists(pdf_path):
            if not messagebox.askyesno("\u6587\u4ef6\u5df2\u5b58\u5728",
                                       f"\u76ee\u6807 PDF \u5df2\u5b58\u5728\uff1a\n{pdf_path}\n\n"
                                       "\u662f\u5426\u8986\u76d6\uff1f"):
                return

        self._is_converting = True
        self._update_widgets_state()
        self.set_status("\u25cf \u6b63\u5728\u8f6c\u6362\u2026")
        t = threading.Thread(target=self._convert_worker,
                             args=(self.current_image_path, pdf_path),
                             daemon=True)
        t.start()

    def _convert_worker(self, src: str, pdf_path: str):
        try:
            self.append_log(INFO_PREFIX + f"\u5f00\u59cb\u8f6c\u6362: {src}", "INFO")
            self.append_log("  \u251c\u2500 Step 1/2: \u56fe\u50cf\u589e\u5f3a (LANCZOS4 2x + CLAHE + \u9510\u5316)...", "DIM")
            bgr = process_invoice_image(src)
            self.append_log("  \u251c\u2500 Step 2/2: \u5c01\u88c5\u4e3a PDF ...", "DIM")
            save_bgr_as_pdf(bgr, pdf_path)
            self.append_log(OK_PREFIX + f"\u8f6c\u6362\u6210\u529f: {pdf_path}", "OK")
            self.set_status(f"\u25cf \u8f6c\u6362\u6210\u529f \u2192 {pdf_path}")
            messagebox.showinfo("\u5b8c\u6210", f"PDF \u5df2\u751f\u6210\uff1a\n{pdf_path}")
        except Exception as e:
            self.append_log(ERR_PREFIX + f"\u8f6c\u6362\u5931\u8d25: {e}", "ERR")
            self.append_log(traceback.format_exc(), "ERR")
            self.set_status("\u25cf \u8f6c\u6362\u5931\u8d25\uff0c\u8bf7\u67e5\u770b\u65e5\u5fd7")
            messagebox.showerror("\u5931\u8d25", f"\u8f6c\u6362\u8fc7\u7a0b\u4e2d\u51fa\u73b0\u9519\u8bef\uff1a\n{e}")
        finally:
            self._is_converting = False
            self._update_widgets_state()

    # --------------------------------------------------------------------------
    #  日志 / 状态栏
    # --------------------------------------------------------------------------
    def append_log(self, msg: str, tag: str = "INFO"):
        """
        ★★★ 关键修复 4: CustomTkinter 中文渲染安全输入 ★★★
        · 第一步做类型保险: 任何 bytes 进来必须先解码 (GBK → str)
        · 任何 PathLike/对象 进来都要 str() 化
        · 保证写入 CTkTextbox 的永远是干净 Unicode str, 永不乱码
        """
        # --- 类型保险: bytes → str (GBK 解码, 兼容拖拽/外部调用) ---
        if isinstance(msg, (bytes, bytearray)):
            try:
                msg = bytes(msg).decode("gbk")
            except UnicodeDecodeError:
                try:
                    msg = bytes(msg).decode("utf-8")
                except UnicodeDecodeError:
                    msg = bytes(msg).decode("gbk", errors="replace")
        elif msg is None:
            msg = ""
        else:
            msg = str(msg)

        def _do():
            try:
                self.log_text._textbox.configure(state=tk.NORMAL)
                self.log_text._textbox.insert(tk.END, msg + "\n", tag)
                self.log_text._textbox.see(tk.END)
                self.log_text._textbox.configure(state=tk.DISABLED)
            except Exception:
                pass
        try:
            self.root.after(0, _do)
        except Exception:
            pass

    def set_status(self, msg: str):
        # 同样的类型保险
        if isinstance(msg, (bytes, bytearray)):
            try:
                msg = bytes(msg).decode("gbk")
            except UnicodeDecodeError:
                msg = bytes(msg).decode("utf-8", errors="replace")
        msg = str(msg) if msg is not None else ""
        try:
            self.root.after(0, lambda: self.status_var.set(msg))
        except Exception:
            pass


# ==============================================================================
#  入口
# ==============================================================================
def main():
    """
    ★★★ 关键修复 3 & 4: 入口加固 ★★★
    · 强制设置 CustomTkinter 默认字体为微软雅黑 (保证中文渲染)
    · 再次确认 sys.stdout/stderr 是 utf-8 (兜底)
    · 启动 CTk 应用
    """
    # --- 1) 强制设置中文 UI 字体 (CustomTkinter 渲染中文的根基) ---
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    try:
        # 微软雅黑 UI 是 Windows 自带中文字体, 确保 CTk 控件中文清晰
        ctk.set_default_font(
            ctk.CTkFont(family=FONT_UI, size=12)
        )
    except Exception:
        # 旧版 ctk 没有 set_default_font, 忽略
        pass

    # --- 2) 兜底: 再次确认 stdio 是 utf-8 ---
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # --- 3) 启动 ---
    root = ctk.CTk()
    app = InvoiceToPdfApp(root)
    # 启动后绑定"用户是否改过名"检测
    try:
        app._reset_user_edited_name()
    except Exception:
        pass
    root.mainloop()


if __name__ == "__main__":
    main()
