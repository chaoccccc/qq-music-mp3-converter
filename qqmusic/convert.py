# -*- coding: utf-8 -*-
"""第二步：将中间格式（ogg/flac/mp3）转码为 320 kbps MP3。

复用 mgg-monitor 沉淀的成熟转码链路：
1. ffmpeg 以 libmp3lame 320k 编码，保留元数据；
2. ffprobe 验证输出确为 mp3 且时长/大小有效；
3. ffmpeg 完整解码校验，确保文件可播放；
4. 全部通过后原子替换，避免半成品文件。
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import uuid
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)


def build_ffmpeg_command(ffmpeg: Path, input_audio: Path, output_mp3: Path) -> list[str]:
    return [
        str(ffmpeg),
        "-y",
        "-hide_banner",
        "-i",
        str(input_audio),
        "-vn",
        "-map_metadata",
        "0",
        "-map_metadata",
        "0:s:0",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "320k",
        "-id3v2_version",
        "3",
        "-write_id3v1",
        "1",
        str(output_mp3),
    ]


def build_probe_command(ffprobe: Path, input_mp3: Path) -> list[str]:
    return [
        str(ffprobe),
        "-v",
        "error",
        "-show_entries",
        "format=duration,size:stream=codec_name",
        "-of",
        "json",
        str(input_mp3),
    ]


def build_decode_check_command(ffmpeg: Path, input_mp3: Path) -> list[str]:
    return [
        str(ffmpeg),
        "-y",
        "-hide_banner",
        "-v",
        "error",
        "-i",
        str(input_mp3),
        "-f",
        "null",
        os.devnull,
    ]


def probe_is_valid_mp3(payload: str) -> bool:
    try:
        data = json.loads(payload)
        streams = data.get("streams") or []
        format_info = data.get("format") or {}
        duration = float(format_info.get("duration", 0))
        size = int(format_info.get("size", 0))
    except (TypeError, ValueError, json.JSONDecodeError):
        return False

    return (
        any(stream.get("codec_name") == "mp3" for stream in streams)
        and duration > 0
        and size > 0
    )


def convert_to_mp3(
    input_audio: Path,
    output_mp3: Path,
    *,
    ffmpeg: Path,
    ffprobe: Path,
    work_root: Path,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> Path:
    """将单个中间音频文件转码为 MP3 并做三重校验，成功后原子发布。"""
    input_audio = Path(input_audio)
    output_mp3 = Path(output_mp3)
    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    work_root.mkdir(parents=True, exist_ok=True)
    temporary_mp3 = output_mp3.with_name(
        f".{output_mp3.stem}.{uuid.uuid4().hex}.part.mp3"
    )

    try:
        encode_result = runner(
            build_ffmpeg_command(ffmpeg, input_audio, temporary_mp3),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if encode_result.returncode != 0:
            raise RuntimeError(f"FFmpeg 转码失败: {encode_result.stderr.strip()}")

        probe_result = runner(
            build_probe_command(ffprobe, temporary_mp3),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if probe_result.returncode != 0 or not probe_is_valid_mp3(probe_result.stdout):
            raise RuntimeError(f"MP3 参数验证失败: {probe_result.stderr.strip()}")

        decode_result = runner(
            build_decode_check_command(ffmpeg, temporary_mp3),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if decode_result.returncode != 0:
            raise RuntimeError(f"MP3 完整解码验证失败: {decode_result.stderr.strip()}")

        os.replace(temporary_mp3, output_mp3)
        return output_mp3
    finally:
        temporary_mp3.unlink(missing_ok=True)
