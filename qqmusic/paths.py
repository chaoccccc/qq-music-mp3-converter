# -*- coding: utf-8 -*-
"""工具路径探测：自动定位 qmc-decoder、ffmpeg、ffprobe 与 Frida hook 脚本。

查找顺序优先项目内，再回退到 F:\\work\\audio-tools 公共工具目录，
最后允许用户通过 CLI 参数显式指定。

兼容 PyInstaller 打包：exe 运行时内置资源解压到 sys._MEIPASS，
qmc-decoder.exe 与 hook_qq_music.js 从该目录定位。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

try:
    # PyInstaller 冻结环境：内置资源解压目录
    _FROZEN_ROOT = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else None
except Exception:  # noqa: BLE001
    _FROZEN_ROOT = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENDOR_ROOT = PROJECT_ROOT / "vendor"
BIN_ROOT = PROJECT_ROOT / "bin"

WORK_TOOLS = Path(r"F:\work\audio-tools")


def find_first(candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _frozen_candidates(*names: str) -> list[Path]:
    if _FROZEN_ROOT is None:
        return []
    return [(_FROZEN_ROOT / name).resolve() for name in names]


def _path_candidates(name: str) -> list[Path]:
    """在 PATH 与常见目录中查找可执行文件。"""
    found = shutil.which(name)
    if found:
        return [Path(found).resolve()]
    return []


def find_qmc_decoder() -> Path | None:
    return find_first(
        _frozen_candidates("qmc-decoder.exe")
        + [
            BIN_ROOT / "qmc-decoder.exe",
            VENDOR_ROOT / "qmc-decoder" / "target" / "release" / "qmc-decoder.exe",
            WORK_TOOLS / "qmc-decoder-v1.2.0" / "bin" / "qmc-decoder.exe",
            WORK_TOOLS / "qmc-decoder" / "bin" / "qmc-decoder.exe",
        ]
        + _path_candidates("qmc-decoder")
    )


def find_ffmpeg() -> Path | None:
    return find_first(
        _frozen_candidates("ffmpeg.exe")
        + [
            BIN_ROOT / "ffmpeg.exe",
            WORK_TOOLS / "ffmpeg" / "bin" / "ffmpeg-master-latest-win64-lgpl-shared" / "bin" / "ffmpeg.exe",
            WORK_TOOLS / "ffmpeg" / "bin" / "ffmpeg.exe",
            PROJECT_ROOT / "tools" / "ffmpeg.exe",
        ]
        + _path_candidates("ffmpeg")
    )


def find_ffprobe() -> Path | None:
    return find_first(
        _frozen_candidates("ffprobe.exe")
        + [
            BIN_ROOT / "ffprobe.exe",
            WORK_TOOLS / "ffmpeg" / "bin" / "ffmpeg-master-latest-win64-lgpl-shared" / "bin" / "ffprobe.exe",
            WORK_TOOLS / "ffmpeg" / "bin" / "ffprobe.exe",
            PROJECT_ROOT / "tools" / "ffprobe.exe",
        ]
        + _path_candidates("ffprobe")
    )


def find_hook_script() -> Path | None:
    return find_first(
        _frozen_candidates("hook_qq_music.js")
        + [
            VENDOR_ROOT / "QQ-Music-Audio-Decryption-Tool" / "hook_qq_music.js",
        ]
    )
