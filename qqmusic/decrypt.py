# -*- coding: utf-8 -*-
"""第一步：将 QQ 音乐加密音频文件解密为中间格式（ogg/flac）。

支持两种解密后端：
- qmc（默认）：调用 qmc-decoder（Rust），支持 QMC1/QMC2 全格式，
  带内嵌 ekey（QTag/V1 尾部）的文件无需 QQ 音乐客户端运行；
  musicex 尾部文件需 --fetch-ekey（要求 QQ 音乐客户端运行）或手动提供 ekey。
- frida（备选）：注入 QQMusic.exe 进程解密，要求 QQ 音乐客户端运行。
"""
from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

# 源加密格式 -> 解密后的中间格式
# .mgg/.mflac 族由 qmc-decoder 输出对应容器格式；QMC1 的 .qmc0/.qmc3 直接输出 mp3。
MGG_SUFFIXES = {".mgg", ".mgg0", ".mgg1", ".mggl"}
MFLAC_SUFFIXES = {".mflac", ".mflac0", ".mflach"}
QMC1_MP3_SUFFIXES = {".qmc0", ".qmc3"}
QMC1_OGG_SUFFIXES = {".qmc2", ".qmcogg"}
QMC1_FLAC_SUFFIXES = {".qmcflac"}

SUPPORTED_SUFFIXES = (
    MGG_SUFFIXES | MFLAC_SUFFIXES | QMC1_MP3_SUFFIXES
    | QMC1_OGG_SUFFIXES | QMC1_FLAC_SUFFIXES
)

INTERMEDIATE_SUFFIX = {
    ".mgg": ".ogg", ".mgg0": ".ogg", ".mgg1": ".ogg", ".mggl": ".ogg",
    ".mflac": ".flac", ".mflac0": ".flac", ".mflach": ".flac",
    ".qmc0": ".mp3", ".qmc3": ".mp3",
    ".qmc2": ".ogg", ".qmcogg": ".ogg",
    ".qmcflac": ".flac",
}


def intermediate_suffix_for(source: Path) -> str:
    return INTERMEDIATE_SUFFIX[source.suffix.lower()]


def is_encrypted(source: Path) -> bool:
    return source.suffix.lower() in SUPPORTED_SUFFIXES


class DecryptError(RuntimeError):
    pass


class BaseDecryptor:
    """解密后端统一接口：decrypt(source, output) -> Path"""

    def decrypt(self, source: Path, output: Path) -> Path:
        raise NotImplementedError


class QmcDecoderBackend(BaseDecryptor):
    """主后端：调用 qmc-decoder（Rust）解密。

    decrypt 时先尝试不带密钥参数（覆盖 QMC1 与内嵌 ekey 的 QMC2）；
    失败且文件属于 QMC2（mgg/mflac 族）时，若 allow_fetch_ekey 为真，
    再以 --fetch-ekey 重试一次（需 QQ 音乐客户端运行）。
    """

    def __init__(
        self,
        decoder_exe: Path,
        *,
        allow_fetch_ekey: bool = True,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.decoder_exe = Path(decoder_exe)
        self.allow_fetch_ekey = allow_fetch_ekey
        self.runner = runner

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return self.runner(
            [str(self.decoder_exe), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def decrypt(self, source: Path, output: Path) -> Path:
        source = Path(source)
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)

        first = self._run([str(source), str(output)])
        if first.returncode == 0 and output.exists() and output.stat().st_size > 0:
            logger.debug("qmc-decoder 直接解密成功: %s", source.name)
            return output

        suffix = source.suffix.lower()
        needs_ekey = suffix in MGG_SUFFIXES | MFLAC_SUFFIXES
        if needs_ekey and self.allow_fetch_ekey:
            logger.info(
                "直接解密未成功，尝试 --fetch-ekey 自动获取密钥: %s",
                source.name,
            )
            retry = self._run(["--fetch-ekey", str(source), str(output)])
            if retry.returncode == 0 and output.exists() and output.stat().st_size > 0:
                return output
            detail = (retry.stderr or retry.stdout or "").strip()
            raise DecryptError(
                f"qmc-decoder 解密失败（含自动获取密钥）: {source.name} {detail}"
            )

        detail = (first.stderr or first.stdout or "").strip()
        raise DecryptError(f"qmc-decoder 解密失败: {source.name} {detail}")


class FridaBackend(BaseDecryptor):
    """备选后端：注入 QQMusic.exe 进程解密（需 QQ 音乐客户端运行）。

    仅支持 .mflac -> .flac 与 .mgg -> .ogg，与原
    QQ-Music-Audio-Decryption-Tool 行为一致。
    """

    def __init__(self, hook_script: Path) -> None:
        self.hook_script = Path(hook_script)
        self._session: Any = None
        self._script: Any = None

    def _on_message(self, message: dict[str, Any], _data: Any) -> None:
        if message.get("type") == "error":
            logger.error("Frida 脚本错误: %s", message.get("stack") or message)

    def connect(self) -> None:
        import frida  # 延迟导入，qmc 后端不需要

        self.close()
        self._session = frida.attach("QQMusic.exe")
        source = self.hook_script.read_text(encoding="utf-8")
        self._script = self._session.create_script(source)
        self._script.on("message", self._on_message)
        self._script.load()
        logger.info("已连接 QQMusic.exe 解密接口")

    def decrypt(self, source: Path, output: Path) -> Path:
        source = Path(source)
        output = Path(output)
        suffix = source.suffix.lower()
        if suffix in MFLAC_SUFFIXES:
            output = output.with_suffix(".flac")
        elif suffix in MGG_SUFFIXES:
            output = output.with_suffix(".ogg")
        else:
            raise DecryptError(f"Frida 后端仅支持 .mflac/.mgg: {source.name}")
        output.parent.mkdir(parents=True, exist_ok=True)

        if self._script is None:
            self.connect()
        try:
            self._script.exports_sync.decrypt(str(source), str(output))
        except Exception as exc:  # noqa: BLE001
            self.close()
            raise DecryptError(f"Frida 解密失败: {source.name} -> {exc}") from exc
        if not output.exists() or output.stat().st_size <= 0:
            raise DecryptError(f"Frida 未生成有效输出: {source.name}")
        return output

    def close(self) -> None:
        if self._session is not None:
            try:
                self._session.detach()
            except Exception:  # noqa: BLE001
                pass
        self._session = None
        self._script = None


def decrypt_source(
    source: Path,
    output: Path,
    backend: BaseDecryptor,
    *,
    work_root: Path,
) -> Path:
    """在隔离工作目录中执行单文件解密，避免部分失败的中间文件污染输出目录。

    返回解密后的中间音频文件路径。
    注意：不使用 tempfile（本环境其目录 ACL 受限），用普通目录 + 手动清理。
    """
    import shutil as _shutil
    import uuid

    work_root.mkdir(parents=True, exist_ok=True)
    job_dir = work_root / f"job-{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    try:
        staged = job_dir / f"input{source.suffix.lower()}"
        _shutil.copy2(source, staged)
        intermediate = job_dir / f"input{intermediate_suffix_for(source)}"
        backend.decrypt(staged, intermediate)
        if not intermediate.exists() or intermediate.stat().st_size <= 4:
            raise DecryptError(f"没有生成有效的中间音频文件: {source.name}")
        output.parent.mkdir(parents=True, exist_ok=True)
        _shutil.move(str(intermediate), str(output))
        return output
    finally:
        _shutil.rmtree(job_dir, ignore_errors=True)
