# -*- coding: utf-8 -*-
"""两步流程编排：

  第一步 decrypt：QQ 音乐加密文件 -> 中间格式（ogg/flac/mp3）
  第二步 convert：中间格式 -> 320 kbps MP3

提供单文件 pipeline() 与目录批量 batch() 两种入口。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from .convert import convert_to_mp3
from .decrypt import (
    INTERMEDIATE_SUFFIX,
    SUPPORTED_SUFFIXES,
    DecryptError,
    decrypt_source,
    intermediate_suffix_for,
)

logger = logging.getLogger(__name__)


def is_source_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES


def scan_sources(source_roots: list[Path]) -> list[Path]:
    unique: dict[str, Path] = {}
    for source_root in source_roots:
        root = Path(source_root)
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if is_source_file(path):
                unique[str(path.resolve()).casefold()] = path
    return sorted(unique.values(), key=lambda path: str(path).casefold())


def matching_source_root(source: Path, source_roots: list[Path]) -> Path:
    matches = []
    for source_root in source_roots:
        try:
            Path(source).relative_to(Path(source_root))
        except ValueError:
            continue
        matches.append(Path(source_root))
    if not matches:
        raise ValueError(f"源文件不在输入目录中: {source}")
    return max(matches, key=lambda path: len(path.parts))


def output_path_for(source: Path, source_root: Path, output_root: Path) -> Path:
    relative = Path(source).relative_to(Path(source_root))
    return (Path(output_root) / relative).with_suffix(".mp3")


def intermediate_output_path_for(
    source: Path, source_root: Path, intermediate_root: Path
) -> Path:
    relative = Path(source).relative_to(Path(source_root))
    return (Path(intermediate_root) / relative).with_suffix(
        intermediate_suffix_for(Path(source))
    )


def conversion_needed(source: Path, output: Path) -> bool:
    if not output.exists() or output.stat().st_size <= 0:
        return True
    return output.stat().st_mtime_ns < source.stat().st_mtime_ns


def run_two_step(
    source: Path,
    *,
    source_root: Path,
    output_root: Path,
    intermediate_root: Path,
    work_root: Path,
    decryptor: object,
    ffmpeg: Path,
    ffprobe: Path,
    keep_intermediate: bool = True,
    runner: Callable = None,
) -> tuple[Path, Path | None]:
    """对单个加密文件执行 解密 -> 转 MP3 两步。

    返回 (mp3路径, 中间文件路径)；中间文件仅在 keep_intermediate 时保留。
    注意：不使用 tempfile（本环境其目录 ACL 受限），用普通目录 + 手动清理。
    """
    import shutil as _shutil
    import uuid

    output_root = Path(output_root)
    intermediate_root = Path(intermediate_root)
    work_root = Path(work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    mp3_output = output_path_for(source, source_root, output_root)
    mp3_output.parent.mkdir(parents=True, exist_ok=True)

    job_dir = work_root / f"job-{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    try:
        staged_intermediate = job_dir / f"input{intermediate_suffix_for(source)}"
        final_intermediate = intermediate_output_path_for(
            source, source_root, intermediate_root
        )

        # 第一步：解密
        decrypt_source(
            source,
            staged_intermediate,
            decryptor,
            work_root=job_dir / "step1",
        )
        if not staged_intermediate.exists() or staged_intermediate.stat().st_size <= 4:
            raise DecryptError(f"没有生成有效的中间音频文件: {source.name}")

        # 第二步：转 MP3
        convert_to_mp3(
            staged_intermediate,
            mp3_output,
            ffmpeg=ffmpeg,
            ffprobe=ffprobe,
            work_root=job_dir / "step2",
            runner=runner or _default_runner,
        )

        intermediate = None
        if keep_intermediate:
            final_intermediate.parent.mkdir(parents=True, exist_ok=True)
            _shutil.copy2(staged_intermediate, final_intermediate)
            intermediate = final_intermediate

    finally:
        _shutil.rmtree(job_dir, ignore_errors=True)

    return mp3_output, intermediate


def _default_runner(*args, **kwargs):
    import subprocess

    return subprocess.run(*args, **kwargs)


def batch(
    source_roots: list[Path],
    *,
    output_root: Path,
    intermediate_root: Path,
    work_root: Path,
    decryptor: object,
    ffmpeg: Path,
    ffprobe: Path,
    keep_intermediate: bool = True,
    max_files: int = 0,
) -> dict:
    """批量执行两步流程，返回统计信息。"""
    stats = {"converted": 0, "failed": 0, "skipped": 0, "errors": []}
    output_root = Path(output_root)
    intermediate_root = Path(intermediate_root)
    work_root = Path(work_root)
    output_root.mkdir(parents=True, exist_ok=True)
    intermediate_root.mkdir(parents=True, exist_ok=True)
    work_root.mkdir(parents=True, exist_ok=True)

    sources = scan_sources(source_roots)
    logger.info("扫描到 %d 个待处理文件", len(sources))

    for source in sources:
        source_root = matching_source_root(source, source_roots)
        mp3_output = output_path_for(source, source_root, output_root)
        if not conversion_needed(source, mp3_output):
            stats["skipped"] += 1
            continue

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
            stats["converted"] += 1
            logger.info(
                "转换完成 [%d]: %s (%d bytes)",
                stats["converted"],
                mp3_output,
                mp3_output.stat().st_size,
            )
        except Exception as exc:  # noqa: BLE001
            stats["failed"] += 1
            stats["errors"].append(str(source))
            logger.exception("转换失败: %s -> %s", source, exc)

        if max_files > 0 and stats["converted"] >= max_files:
            break

    return stats
