"""
Генератор иконки assets/cmdb.ico без сторонних библиотек.

Рисунок: скруглённый квадрат в цвете фона тёмной темы и знак `boxes`
(три куба) акцентным цветом — тот же логотип, что в верхней панели GUI
и веб-версии. Иконка собирается с 4-кратным сглаживанием и упаковывается
в ICO (PNG-кадры, поддерживаются Windows Vista и новее).
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

# Размеры кадров внутри .ico.
SIZES = (16, 24, 32, 48, 64, 128, 256)
SUPERSAMPLE = 4

# Цвета дизайн-системы (тёмная тема).
BACKGROUND = (17, 24, 39)      # #111827
ACCENT = (6, 182, 212)         # #06B6D4


def _rounded_rect(buf: bytearray, size: int, x0: float, y0: float,
                  x1: float, y1: float, radius: float, color: tuple[int, int, int]):
    """Заливает скруглённый прямоугольник (без сглаживания)."""
    r = max(0.0, float(radius))
    for y in range(int(y0), int(y1)):
        for x in range(int(x0), int(x1)):
            # Проверка попадания в угловые окружности.
            cx = min(max(x + 0.5, x0 + r), x1 - r)
            cy = min(max(y + 0.5, y0 + r), y1 - r)
            dx = x + 0.5 - cx
            dy = y + 0.5 - cy
            if dx * dx + dy * dy <= r * r or (
                x0 + r <= x + 0.5 <= x1 - r or y0 + r <= y + 0.5 <= y1 - r
            ):
                index = (y * size + x) * 4
                buf[index:index + 3] = bytes(color)
                buf[index + 3] = 255


def _line(buf: bytearray, size: int, x0: float, y0: float,
          x1: float, y1: float, width: float,
          color: tuple[int, int, int]) -> None:
    """Рисует отрезок с круглыми концами (без сглаживания)."""
    half = width / 2.0
    xmin = max(0, int(min(x0, x1) - half - 1))
    xmax = min(size, int(max(x0, x1) + half + 2))
    ymin = max(0, int(min(y0, y1) - half - 1))
    ymax = min(size, int(max(y0, y1) + half + 2))
    dx = x1 - x0
    dy = y1 - y0
    length_sq = dx * dx + dy * dy
    for y in range(ymin, ymax):
        py = y + 0.5
        for x in range(xmin, xmax):
            px = x + 0.5
            if length_sq == 0:
                t = 0.0
            else:
                t = ((px - x0) * dx + (py - y0) * dy) / length_sq
                t = min(1.0, max(0.0, t))
            ex = x0 + t * dx
            ey = y0 + t * dy
            if (px - ex) ** 2 + (py - ey) ** 2 <= half * half:
                index = (y * size + x) * 4
                buf[index:index + 3] = bytes(color)
                buf[index + 3] = 255


def _cube(buf: bytearray, size: int, cx: float, cy: float,
          radius: float, height: float, width: float) -> None:
    """Рисует контур изометрического куба (знак `boxes`)."""
    half_w = radius * 0.866
    top = (cx, cy - radius)
    right = (cx + half_w, cy - radius * 0.5)
    bottom = (cx, cy)
    left = (cx - half_w, cy - radius * 0.5)
    left_bottom = (left[0], left[1] + height)
    center_bottom = (bottom[0], bottom[1] + height)
    right_bottom = (right[0], right[1] + height)
    edges = [
        (top, right), (right, bottom), (bottom, left), (left, top),
        (left, left_bottom), (bottom, center_bottom),
        (right, right_bottom), (left_bottom, center_bottom),
        (center_bottom, right_bottom),
    ]
    for start, end in edges:
        _line(buf, size, start[0], start[1], end[0], end[1], width, ACCENT)


def _draw(size: int) -> bytearray:
    """Рисует иконку размера size в RGBA-буфер."""
    big = size * SUPERSAMPLE
    canvas = bytearray(big * big * 4)

    pad = big * 0.04
    _rounded_rect(canvas, big, pad, pad, big - pad, big - pad, big * 0.22, BACKGROUND)

    radius = big * 0.15
    height = radius
    width = max(1.0, big * 0.055)
    _cube(canvas, big, big * 0.50, big * 0.32, radius, height, width)
    _cube(canvas, big, big * 0.30, big * 0.66, radius, height, width)
    _cube(canvas, big, big * 0.70, big * 0.66, radius, height, width)

    # Уменьшение усреднением блоков SUPERSAMPLE×SUPERSAMPLE.
    result = bytearray(size * size * 4)
    factor = SUPERSAMPLE * SUPERSAMPLE
    for y in range(size):
        for x in range(size):
            r = g = b = a = 0
            for dy in range(SUPERSAMPLE):
                for dx in range(SUPERSAMPLE):
                    index = ((y * SUPERSAMPLE + dy) * big + (x * SUPERSAMPLE + dx)) * 4
                    r += canvas[index]
                    g += canvas[index + 1]
                    b += canvas[index + 2]
                    a += canvas[index + 3]
            out = (y * size + x) * 4
            result[out:out + 4] = bytes((r // factor, g // factor, b // factor, a // factor))
    return result


def _png(size: int, rgba: bytearray) -> bytes:
    """Кодирует RGBA-буфер в PNG."""
    raw = b"".join(
        b"\x00" + bytes(rgba[y * size * 4:(y + 1) * size * 4]) for y in range(size)
    )

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def build_ico(path: Path) -> Path:
    """Собирает .ico из всех размеров и сохраняет файл."""
    frames = [(size, _png(size, _draw(size))) for size in SIZES]

    header = struct.pack("<HHH", 0, 1, len(frames))
    entries = b""
    payload = b""
    offset = len(header) + 16 * len(frames)

    for size, data in frames:
        entries += struct.pack(
            "<BBBBHHII",
            size % 256,  # 256 записывается как 0
            size % 256,
            0,
            0,
            1,
            32,
            len(data),
            offset,
        )
        payload += data
        offset += len(data)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + entries + payload)
    return path


if __name__ == "__main__":
    target = Path(__file__).resolve().parent.parent / "assets" / "cmdb.ico"
    print("Иконка создана:", build_ico(target), f"({target.stat().st_size} байт)")
