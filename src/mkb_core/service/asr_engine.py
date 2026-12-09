"""MKB 语音识别引擎：faster-whisper + 模型自下载（hf-mirror 国内镜像优先）。

下载进度通过回调暴露（供 TextExtractService 接入 job 进度）。
首次转写自动触发模型下载（一次性约 480MB），写入 models/packages/local-asr/small/。
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from mkb_core.domain.errors import ErrorCode, MkbError

_LOGGER = logging.getLogger(__name__)

# Systran/faster-whisper-small → CT2 fp16 模型文件
_MODEL_FILES = [
    ("config.json", 4_000),
    ("model.bin", 483_400_000),
    ("tokenizer.json", 2_800_000),
    ("vocabulary.txt", 21_000),
]
_PRIMARY_BASE = "https://hf-mirror.com/Systran/faster-whisper-small/resolve/main"
_FALLBACK_BASE = "https://huggingface.co/Systran/faster-whisper-small/resolve/main"

_MODEL_DIR_NAME = "small"
_PACKAGE_ID = "local-asr"

_model_lock = threading.Lock()


def model_dir(data_dir: Path) -> Path:
    return data_dir / "models" / "packages" / _PACKAGE_ID / _MODEL_DIR_NAME


def model_ready(data_dir: Path) -> bool:
    """模型文件全部就位（config.json + model.bin 至少存在）。"""
    root = model_dir(data_dir)
    return (root / "config.json").exists() and (root / "model.bin").exists()


def download_model(
    data_dir: Path,
    *,
    progress_cb: Callable[[int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    """下载 whisper 模型文件（幂等：已就位的跳过）。"""
    root = model_dir(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    with _model_lock:
        total_done = 0
        for name, size_hint in _MODEL_FILES:
            dest = root / name
            if dest.exists():
                total_done += size_hint
                continue
            ok = _download_one(
                name, dest, _PRIMARY_BASE, size_hint, cancel_event
            ) or _download_one(name, dest, _FALLBACK_BASE, size_hint, cancel_event)
            if not ok:
                raise MkbError(
                    ErrorCode.MODEL_DOWNLOAD_FAILED, "语音识别模型下载失败，请检查网络后重试。"
                )
            total_done += size_hint
            if progress_cb is not None:
                progress_cb(_dl_pct(total_done))
    if progress_cb is not None:
        progress_cb(100)


def _download_one(
    name: str,
    dest: Path,
    base_url: str,
    size_hint: int,
    cancel_event: threading.Event | None,
) -> bool:
    try:
        with (
            httpx.Client(timeout=600.0, follow_redirects=True) as client,
            client.stream("GET", f"{base_url}/{name}") as response,
        ):
            if response.status_code != 200:
                return False
            tmp = dest.with_suffix(".tmp")
            with tmp.open("wb") as out:
                for chunk in response.iter_bytes(65536):
                    if cancel_event and cancel_event.is_set():
                        tmp.unlink(missing_ok=True)
                        return False
                    out.write(chunk)
            tmp.replace(dest)
        return True
    except Exception as error:
        _LOGGER.warning("ASR model download attempt failed (%s): %s", base_url, error)
        return False


def _dl_pct(total_done: int) -> int:
    total = sum(size for _, size in _MODEL_FILES) or 1
    return min(100, int(total_done / total * 100))


class AsrEngine:
    """whisper 模型（惰性加载，复用单例）。"""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._model: Any | None = None

    def is_ready(self) -> bool:
        return model_ready(self._data_dir)

    def ensure_model(
        self,
        *,
        progress_cb: Callable[[int], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        if not self.is_ready():
            download_model(
                self._data_dir, progress_cb=progress_cb, cancel_event=cancel_event
            )

    def transcribe(
        self,
        source_path: Path,
    ) -> list[dict[str, str]]:
        """转写音频/视频文件，返回带时间戳的段落列表 [{start, end, text}]。"""
        import faster_whisper

        if not self.is_ready():
            raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "语音识别模型尚未下载，请先点击安装。")
        if self._model is None:
            self._model = faster_whisper.WhisperModel(
                str(model_dir(self._data_dir)),
                device="cpu",
                compute_type="int8",
                num_workers=min(4, os.cpu_count() or 2),
            )
        # whisper 中文默认倾向输出繁体；用简体提示词引导简体输出
        segments_info, _info = self._model.transcribe(
            str(source_path),
            language="zh",
            initial_prompt="以下是普通话的句子，请使用简体中文转写。",
            vad_filter=True,
        )
        return [
            {"start": f"{int(seg.start // 60):02d}:{int(seg.start % 60):02d}",
             "end": f"{int(seg.end // 60):02d}:{int(seg.end % 60):02d}",
             "text": seg.text.strip()}
            for seg in segments_info
            if seg.text and seg.text.strip()
        ]