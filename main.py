# -*- coding: utf-8 -*-
"""QQ 音乐加密音频 -> MP3 两步转换工具（统一入口）。

用法：
  python main.py batch    --input <目录> [--input <目录> ...] --output <目录>
  python main.py monitor  --input <目录> [--input <目录> ...] --output <目录>
  python main.py decrypt  --input <目录> --output <目录>     # 仅第一步
  python main.py convert  --input <目录> --output <目录>     # 仅第二步

两步流程：
  第一步（decrypt）：QQ 音乐加密文件 -> 中间格式（ogg/flac/mp3）
  第二步（convert）：中间格式 -> 320 kbps MP3
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
from pathlib import Path

from qqmusic.convert import convert_to_mp3
from qqmusic.decrypt import FridaBackend, QmcDecoderBackend, decrypt_source
from qqmusic.monitor import SingleInstance, run_monitor
from qqmusic.paths import (
    BIN_ROOT,
    PROJECT_ROOT,
    find_ffmpeg,
    find_ffprobe,
    find_hook_script,
    find_qmc_decoder,
)
from qqmusic.pipeline import (
    batch,
    intermediate_output_path_for,
    matching_source_root,
    scan_sources,
)

DEFAULT_INPUT = Path(r"C:\Users\123456\Music\VipSongsDownload")
DEFAULT_OUTPUT = Path(r"C:\Users\123456\Music\VipSongsDownload_MP3")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qq-music-mp3-converter",
        description="QQ 音乐加密音频 -> MP3 两步转换工具",
    )
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    parser.add_argument("--log-file", type=Path, default=None, help="日志文件路径")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in [
        ("batch", "批量执行两步流程（解密 + 转 MP3）"),
        ("monitor", "持续监控输入目录，新文件自动转换"),
        ("decrypt", "仅第一步：解密为中间格式（ogg/flac/mp3）"),
        ("convert", "仅第二步：中间格式转 MP3"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--input", "-i", dest="inputs", action="append", type=Path, required=True, help="输入目录（可多次指定）")
        p.add_argument("--output", "-o", type=Path, required=True, help="输出目录")
        p.add_argument("--decoder", choices=["qmc", "frida"], default="qmc", help="解密后端（默认 qmc）")
        p.add_argument("--intermediate-dir", type=Path, default=None, help="中间格式输出目录（默认 output/_intermediate）")
        p.add_argument("--no-keep-intermediate", action="store_true", help="不保留中间格式文件")
        p.add_argument("--work-dir", type=Path, default=PROJECT_ROOT / "runtime", help="临时工作目录")
        p.add_argument("--qmc-decoder", type=Path, default=None, help="qmc-decoder 可执行文件路径")
        p.add_argument("--ffmpeg", type=Path, default=None, help="ffmpeg 可执行文件路径")
        p.add_argument("--ffprobe", type=Path, default=None, help="ffprobe 可执行文件路径")
        p.add_argument("--hook-script", type=Path, default=None, help="Frida hook 脚本路径（frida 后端用）")
        p.add_argument("--max-files", type=int, default=0, help="最多转换文件数（0 不限制）")

    # 子命令专属参数
    sub.choices["monitor"].add_argument("--once", action="store_true", help="扫描一轮后退出")
    sub.choices["monitor"].add_argument("--stable-seconds", type=float, default=20, help="文件稳定等待秒数")
    sub.choices["monitor"].add_argument("--poll-seconds", type=float, default=5, help="轮询间隔秒数")
    sub.choices["monitor"].add_argument("--retry-seconds", type=float, default=60, help="失败重试秒数")
    return parser


def _resolve(args: argparse.Namespace) -> dict:
    qmc = args.qmc_decoder or find_qmc_decoder()
    if qmc is None:
        sys.exit("错误：未找到 qmc-decoder 可执行文件，请用 --qmc-decoder 指定")
    ffmpeg = args.ffmpeg or find_ffmpeg()
    if ffmpeg is None:
        sys.exit("错误：未找到 ffmpeg，请用 --ffmpeg 指定")
    ffprobe = args.ffprobe or find_ffprobe()
    if ffprobe is None:
        sys.exit("错误：未找到 ffprobe，请用 --ffprobe 指定")

    if args.decoder == "qmc":
        decryptor = QmcDecoderBackend(qmc)
    else:
        hook = args.hook_script or find_hook_script()
        if hook is None:
            sys.exit("错误：未找到 Frida hook 脚本，请用 --hook-script 指定")
        decryptor = FridaBackend(hook)

    output_root = Path(args.output).resolve()
    intermediate_root = (
        Path(args.intermediate_dir).resolve()
        if args.intermediate_dir
        else output_root / "_intermediate"
    )
    source_roots = [Path(p).resolve() for p in args.inputs]

    return {
        "source_roots": source_roots,
        "output_root": output_root,
        "intermediate_root": intermediate_root,
        "work_root": (Path(args.work_dir) / "jobs").resolve(),
        "decryptor": decryptor,
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
        "keep_intermediate": not args.no_keep_intermediate,
        "max_files": args.max_files,
    }


def _setup_logging(args: argparse.Namespace) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log_file:
        log_file = Path(args.log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
        )
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )


def cmd_decrypt_only(args: argparse.Namespace) -> int:
    env = _resolve(args)
    sources = scan_sources(env["source_roots"])
    logging.info("扫描到 %d 个待解密文件", len(sources))
    count = 0
    for source in sources:
        source_root = matching_source_root(source, env["source_roots"])
        intermediate = intermediate_output_path_for(
            source, source_root, env["intermediate_root"]
        )
        try:
            decrypt_source(
                source, intermediate, env["decryptor"], work_root=env["work_root"]
            )
            count += 1
            logging.info("解密完成 [%d]: %s", count, intermediate)
        except Exception as exc:  # noqa: BLE001
            logging.exception("解密失败: %s -> %s", source, exc)
        if env["max_files"] and count >= env["max_files"]:
            break
    logging.info("解密结束：成功 %d", count)
    return 0


def _scan_intermediate_sources(source_roots: list[Path]) -> list[Path]:
    """convert 模式：扫描 ogg/flac/mp3 中间格式源文件。"""
    suffixes = {".ogg", ".flac", ".mp3"}
    unique: dict[str, Path] = {}
    for source_root in source_roots:
        root = Path(source_root)
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.is_file() and path.suffix.lower() in suffixes:
                unique[str(path.resolve()).casefold()] = path
    return sorted(unique.values(), key=lambda path: str(path).casefold())


def cmd_convert_only(args: argparse.Namespace) -> int:
    env = _resolve(args)
    sources = _scan_intermediate_sources(env["source_roots"])
    logging.info("扫描到 %d 个中间格式文件", len(sources))
    count = 0
    for source in sources:
        source_root = matching_source_root(source, env["source_roots"])
        relative = source.relative_to(source_root)
        output = (env["output_root"] / relative).with_suffix(".mp3")
        try:
            convert_to_mp3(
                source,
                output,
                ffmpeg=env["ffmpeg"],
                ffprobe=env["ffprobe"],
                work_root=env["work_root"],
            )
            count += 1
            logging.info("转码完成 [%d]: %s", count, output)
        except Exception as exc:  # noqa: BLE001
            logging.exception("转码失败: %s -> %s", source, exc)
        if env["max_files"] and count >= env["max_files"]:
            break
    logging.info("转码结束：成功 %d", count)
    return 0


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    _setup_logging(args)

    if args.command in ("batch", "monitor"):
        env = _resolve(args)
        try:
            with SingleInstance(r"Local\QQMusicMp3Converter"):
                if args.command == "batch":
                    stats = batch(**env)
                    logging.info(
                        "批量完成：转换 %d，失败 %d，跳过 %d",
                        stats["converted"],
                        stats["failed"],
                        stats["skipped"],
                    )
                    return 0 if stats["failed"] == 0 else 1
                return run_monitor(
                    **env,
                    stable_seconds=args.stable_seconds,
                    poll_seconds=args.poll_seconds,
                    retry_seconds=args.retry_seconds,
                    once=args.once,
                )
        except RuntimeError as error:
            logging.error("%s", error)
            return 3
    elif args.command == "decrypt":
        return cmd_decrypt_only(args)
    elif args.command == "convert":
        return cmd_convert_only(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
