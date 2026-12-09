"""MKB 图片 OCR 引擎：RapidOCR（PaddleOCR 同源 ONNX 中文模型，已内置）。

Windows OCR 桥留作后续可插拔双引擎（开关在 service 层），当前默认 RapidOCR。"""

from pathlib import Path

import numpy as np
from rapidocr_onnxruntime import RapidOCR

_engine: RapidOCR | None = None


def _get_engine() -> RapidOCR:
    global _engine
    if _engine is None:
        _engine = RapidOCR()
    return _engine


def _text_from_result(result: object) -> str:
    if not isinstance(result, (list, tuple)):
        return ""
    lines: list[str] = []
    for item in result:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        text = item[1]
        stripped = text.strip() if isinstance(text, str) else ""
        if stripped:
            lines.append(stripped)
    return "\n".join(lines)


def ocr_image(path: Path) -> str:
    """对图片文件做中文 OCR，返回纯文本行，每行一个段落。"""
    result, _elapsed = _get_engine()(str(path))
    return _text_from_result(result)


def ocr_array(image: np.ndarray) -> str:
    """对内存里的图片数组做 OCR，用于扫描 PDF 内嵌页面图片。"""
    result, _elapsed = _get_engine()(image)
    return _text_from_result(result)
