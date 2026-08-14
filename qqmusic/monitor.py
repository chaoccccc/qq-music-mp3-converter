# -*- coding: utf-8 -*-
"""监控模式：持续监听输入目录，新文件稳定后自动执行两步流程。

整合原 mgg-monitor 的成熟机制：
- StabilityTracker：文件大小/修改时间稳定 N 秒后才处理（等待下载完成）
- 独占打开检测：Windows 上文件被占用（QQ 音乐还在写入）时跳过
- SingleInstance：保证同一时刻只有一个监控进程
- 失败重试：转换失败后延迟重试，不阻塞其他文件
"""
from __future__ import annotations

import ctypes
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .pipeline import conversion_needed, matching_source_root, run_two_step, scan_sources

logger = logging.getLogger(__name__)


@dataclass
class _Observation:
    size: int
    mtime_ns: int
    unchanged_since: float
    retry_at: float = 0


class StabilityTracker:
    def __init__(self, stable_seconds: float) -> None:
        self.stable_seconds = stable_seconds
        self._observations: dict[Path, _Observation] = {}
        self._retry_at: dict[Path, float] = {}

    def defer(self, path: Path, retry_at: float) -> None:
        self._retry_at[path] = retry_at

    def forget(self, path: Path) -> None:
        self._observations.pop(path, None)
        self._retry_at.pop(path, None)

    def observe(
        self,
        path: Path,
        *,
        size: int,
        mtime_ns: int,
        now: float,
    ) -> bool:
        if now < self._retry_at.get(path, 0):
            return False

        previous = self._observations.get(path)
        if previous is None or (previous.size, previous.mtime_ns) != (size, mtime_ns):
            self._observations[path] = _Observation(size, mtime_ns, now)
            return self.stable_seconds <= 0

        return now - previous.unchanged_since >= self.stable_seconds


def can_open_exclusively(path: Path) -> bool:
    if not path.is_file():
        return False
    if os.name != "nt":
        try:
            with path.open("rb"):
                return True
        except OSError:
            return False

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    create_file.restype = ctypes.c_void_p
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int

    handle = create_file(
        str(path),
        0x80000000,  # GENERIC_READ
        0,           # 不共享，检测占用
        None,
        3,           # OPEN_EXISTING
        0x80,        # FILE_ATTRIBUTE_NORMAL
        None,
    )
    invalid_handle = ctypes.c_void_p(-1).value
    if handle == invalid_handle:
        return False
    close_handle(handle)
    return True


class SingleInstance:
    def __init__(self, name: str) -> None:
        self.name = name
        self._handle: Any = None

    def __enter__(self) -> "SingleInstance":
        if os.name != "nt":
            return self
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_mutex = kernel32.CreateMutexW
        create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        create_mutex.restype = ctypes.c_void_p
        self._handle = create_mutex(None, False, self.name)
        if not self._handle:
            raise OSError(ctypes.get_last_error(), "无法创建监控互斥锁")
        if ctypes.get_last_error() == 183:
            kernel32.CloseHandle(self._handle)
            self._handle = None
            raise RuntimeError("监控进程已经在运行")
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _traceback: Any) -> None:
        if self._handle is not None:
            ctypes.WinDLL("kernel32").CloseHandle(self._handle)
            self._handle = None


def run_monitor(
    *,
    source_roots: list[Path],
    output_root: Path,
    intermediate_root: Path,
    work_root: Path,
    decryptor: object,
    ffmpeg: Path,
    ffprobe: Path,
    keep_intermediate: bool,
    stable_seconds: float,
    poll_seconds: float,
    retry_seconds: float,
    once: bool,
    max_files: int,
) -> int:
    tracker = StabilityTracker(stable_seconds=stable_seconds)
    converted = 0
    output_root.mkdir(parents=True, exist_ok=True)
    intermediate_root.mkdir(parents=True, exist_ok=True)
    work_root.mkdir(parents=True, exist_ok=True)

    for source_root in source_roots:
        logger.info("监控目录: %s", source_root)
    logger.info("输出目录: %s", output_root)
    logger.info("等待文件稳定 %.0f 秒后处理", stable_seconds)

    try:
        while True:
            sources = scan_sources(source_roots)
            pending = 0
            now = time.monotonic()

            for source in sources:
                source_root = matching_source_root(source, source_roots)
                output = output_root / source.relative_to(source_root)
                output = output.with_suffix(".mp3")
                if not conversion_needed(source, output):
                    tracker.forget(source)
                    continue

                pending += 1
                try:
                    stat = source.stat()
                except FileNotFoundError:
                    tracker.forget(source)
                    continue

                if not tracker.observe(
                    source,
                    size=stat.st_size,
                    mtime_ns=stat.st_mtime_ns,
                    now=now,
                ):
                    continue
                if not can_open_exclusively(source):
                    continue

                logger.info("开始转换: %s", source.name)
                try:
                    mp3, _intermediate = run_two_step(
                        source,
                        source_root=source_root,
                        output_root=output_root,
                        intermediate_root=intermediate_root,
                        work_root=work_root,
                        decryptor=decryptor,
                        ffmpeg=ffmpeg,
                        ffprobe=ffprobe,
                        keep_intermediate=keep_intermediate,
                    )
                    converted += 1
                    tracker.forget(source)
                    logger.info(
                        "转换完成 [%d]: %s (%d bytes)",
                        converted,
                        mp3,
                        mp3.stat().st_size,
                    )
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "转换失败，将在 %.0f 秒后重试: %s", retry_seconds, source
                    )
                    tracker.defer(source, retry_at=time.monotonic() + retry_seconds)

                if max_files > 0 and converted >= max_files:
                    return converted

            if once:
                logger.info("单次扫描结束：待处理 %d，已转换 %d", pending, converted)
                return converted

            if pending == 0:
                logger.info("当前文件均已处理，继续等待新文件")
            time.sleep(poll_seconds)
    finally:
        close_backend(decryptor)


def close_backend(decryptor: object) -> None:
    close = getattr(decryptor, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # noqa: BLE001
            pass
