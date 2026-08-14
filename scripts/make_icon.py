# -*- coding: utf-8 -*-
"""生成应用图标 app.ico（纯标准库：渐变背景 + 白色音符 + 圆角）。

输出：
  app.ico            供 PyInstaller 使用（256x256 PNG 条目）
  docs/app_icon.png  预览图
"""
import struct
import zlib
from pathlib import Path

SIZE = 256
ROOT = Path(__file__).resolve().parent.parent


def make_png(w: int, h: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)  # 8-bit RGBA
    raw = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def make_ico(png: bytes) -> bytes:
    header = struct.pack("<HHH", 0, 1, 1)  # 保留位 / 类型=图标 / 数量=1
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)  # 256x256
    return header + entry + png


def inside_rounded_rect(x: float, y: float, r: float = 52.0) -> bool:
    if x < 0 or x >= SIZE or y < 0 or y >= SIZE:
        return False
    cx = min(max(x, r), SIZE - r)
    cy = min(max(y, r), SIZE - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def in_note(x: float, y: float) -> bool:
    """白色八分音符：竖杆 + 顶部旗 + 底部两个圆点。"""
    # 竖杆
    if 116 <= x <= 128 and 54 <= y <= 178:
        return True
    # 顶部旗（向右下的平行四边形）
    if 128 <= x <= 196:
        y_top = 54 + (x - 128) * 0.55
        if y_top <= y <= y_top + 13:
            return True
    # 两个圆点
    for dx, dy in ((106, 182), (150, 182)):
        if (x - dx) ** 2 + (y - dy) ** 2 <= 15.5 ** 2:
            return True
    # 圆点与竖杆的连接（可选，视觉连贯）
    if 128 <= x <= 140 and 176 <= y <= 182:
        return True
    return False


def pixel(x: int, y: int) -> tuple[int, int, int, int]:
    fx, fy = x + 0.5, y + 0.5
    if not inside_rounded_rect(fx, fy):
        return (0, 0, 0, 0)
    # 垂直渐变：顶部深蓝 -> 底部紫色
    t = fy / SIZE
    r = int(30 + (139 - 30) * t)
    g = int(58 + (92 - 58) * t)
    b = int(138 + (246 - 138) * t)
    if in_note(fx, fy):
        return (255, 255, 255, 255)
    return (r, g, b, 255)


def main() -> None:
    buf = bytearray()
    for y in range(SIZE):
        for x in range(SIZE):
            buf.extend(pixel(x, y))
    png = make_png(SIZE, SIZE, bytes(buf))
    (ROOT / "app.ico").write_bytes(make_ico(png))
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "app_icon.png").write_bytes(png)
    print("app.ico / docs/app_icon.png 生成完成")


if __name__ == "__main__":
    main()
