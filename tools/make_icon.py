"""
Генератор иконки assets/cmdb.ico без сторонних библиотек.

Рисунок: скруглённый квадрат в цвете фона тёмной темы и три «строки
списка» акцентным цветом — тот же визуальный язык, что и в интерфейсе.
Иконка собирается с 4-кратным сглаживанием и упаковывается в ICO
(PNG-кадры, поддерживаются Windows Vista и новее).
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

# Размеры кадров внутри .ico.
SIZES = (16, 24, 32, 48, 64, 128, 256)
SUPERSAMPLE = 4

# Цвета (Catppuccin Mocha).
BACKGROUND = (30, 30, 46)      # #1e1e2e
ACCENT = (137, 180, 250)       # #89b4fa
ACCENT_SOFT = (116, 199, 236)  # #74c7ec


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


def _draw(size: int) -> bytearray:
    """Рисует иконку размера size в RGBA-буфер."""
    big = size * SUPERSAMPLE
    canvas = bytearray(big * big * 4)

    pad = big * 0.04
    _rounded_rect(canvas, big, pad, pad, big - pad, big - pad, big * 0.22, BACKGROUND)

    left = big * 0.22
    right = big * 0.78
    height = big * 0.085
    radius = height / 2
    for index, (color, width) in enumerate(
        ((ACCENT, 1.0), (ACCENT, 0.82), (ACCENT_SOFT, 0.58))
    ):
        top = big * (0.30 + index * 0.145)
        _rounded_rect(canvas, big, left, top, left + (right - left) * width, top + height,
                      radius, color)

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
