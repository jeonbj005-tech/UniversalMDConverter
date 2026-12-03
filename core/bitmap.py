"""Bounded Windows HBITMAP to PNG conversion using GDI and stdlib zlib."""

from __future__ import annotations

import ctypes
import struct
import zlib
from ctypes import wintypes
from threading import Event

from core.cancellation import check_cancelled

MAX_BITMAP_PIXELS = 25_000_000


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class RGBQUAD(ctypes.Structure):
    _fields_ = [("rgbBlue", ctypes.c_ubyte), ("rgbGreen", ctypes.c_ubyte),
                ("rgbRed", ctypes.c_ubyte), ("rgbReserved", ctypes.c_ubyte)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", RGBQUAD * 1)]


def encode_png_rgb(
    width: int,
    height: int,
    rgb: bytes | bytearray | memoryview,
    *,
    cancel_event: Event | None = None,
) -> bytes:
    if width <= 0 or height <= 0 or len(rgb) != width * height * 3:
        raise ValueError("Invalid RGB bitmap dimensions or buffer size.")
    compressor = zlib.compressobj(level=6)
    compressed = bytearray()
    pixels = memoryview(rgb).cast("B")
    for row in range(height):
        check_cancelled(cancel_event)
        start = row * width * 3
        compressed.extend(compressor.compress(b"\0"))
        compressed.extend(compressor.compress(pixels[start:start + width * 3]))
    compressed.extend(compressor.flush())

    def chunk(name: bytes, data: bytes) -> bytes:
        body = name + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", bytes(compressed))
        + chunk(b"IEND", b"")
    )


def bitmap_to_png(
    hbitmap: int,
    gdi32,
    user32,
    *,
    max_pixels: int = MAX_BITMAP_PIXELS,
    cancel_event: Event | None = None,
) -> bytes:
    """Copy a clipboard-owned HBITMAP into a bounded, top-down PNG buffer."""
    check_cancelled(cancel_event)
    bitmap = BITMAP()
    if not gdi32.GetObjectW(hbitmap, ctypes.sizeof(bitmap), ctypes.byref(bitmap)):
        raise OSError("GetObjectW could not inspect the clipboard bitmap.")
    width, height = int(bitmap.bmWidth), abs(int(bitmap.bmHeight))
    if width <= 0 or height <= 0 or width * height > max_pixels:
        raise ValueError("Clipboard bitmap dimensions exceed the configured limit.")

    screen_dc = user32.GetDC(None)
    if not screen_dc:
        raise OSError("GetDC failed while reading the clipboard bitmap.")
    memory_dc = None
    try:
        memory_dc = gdi32.CreateCompatibleDC(screen_dc)
        if not memory_dc:
            raise OSError("CreateCompatibleDC failed while reading the clipboard bitmap.")
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0  # BI_RGB
        info.bmiHeader.biSizeImage = width * height * 4
        pixels = ctypes.create_string_buffer(info.bmiHeader.biSizeImage)
        copied_rows = gdi32.GetDIBits(memory_dc, hbitmap, 0, height, pixels,
                                     ctypes.byref(info), 0)  # DIB_RGB_COLORS
        if copied_rows != height:
            raise OSError("GetDIBits returned incomplete clipboard bitmap data.")
        bgra = memoryview(pixels).cast("B")
        rgb = bytearray(width * height * 3)
        rgb_view = memoryview(rgb)
        source_stride = width * 4
        target_stride = width * 3
        for row in range(height):
            check_cancelled(cancel_event)
            source_row = bgra[row * source_stride:(row + 1) * source_stride]
            target_row = rgb_view[row * target_stride:(row + 1) * target_stride]
            target_row[0::3] = source_row[2::4]
            target_row[1::3] = source_row[1::4]
            target_row[2::3] = source_row[0::4]
        return encode_png_rgb(width, height, rgb, cancel_event=cancel_event)
    finally:
        if memory_dc:
            gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(None, screen_dc)
