from __future__ import annotations

import ctypes
import struct
from threading import Event
import unittest
import zlib

from core.bitmap import BITMAP, BITMAPINFO, bitmap_to_png, encode_png_rgb
from core.cancellation import OperationCancelled


def png_chunks(png: bytes) -> dict[bytes, list[bytes]]:
    result: dict[bytes, list[bytes]] = {}
    offset = 8
    while offset < len(png):
        length = struct.unpack_from(">I", png, offset)[0]
        kind = png[offset + 4:offset + 8]
        body = png[offset + 8:offset + 8 + length]
        result.setdefault(kind, []).append(body)
        offset += 12 + length
        if kind == b"IEND":
            break
    return result


class BitmapTests(unittest.TestCase):
    def test_png_encoder_writes_rgb_scanlines(self) -> None:
        png = encode_png_rgb(1, 1, bytes((255, 0, 0)))
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        chunks = png_chunks(png)
        self.assertEqual(struct.unpack(">2I", chunks[b"IHDR"][0][:8]), (1, 1))
        self.assertEqual(zlib.decompress(chunks[b"IDAT"][0]), b"\0\xff\0\0")

    def test_hbitmap_conversion_uses_top_down_rgb_and_releases_gdi_handles(self) -> None:
        calls: list[str] = []

        class FakeUser32:
            def GetDC(self, _hwnd):
                return 11

            def ReleaseDC(self, _hwnd, _hdc):
                calls.append("release")
                return 1

        class FakeGdi32:
            def GetObjectW(self, _bitmap, _size, output):
                bitmap = ctypes.cast(output, ctypes.POINTER(BITMAP)).contents
                bitmap.bmWidth = 1
                bitmap.bmHeight = 2
                return ctypes.sizeof(BITMAP)

            def CreateCompatibleDC(self, _hdc):
                return 22

            def GetDIBits(self, _hdc, _bitmap, _start, lines, output, info_pointer, _usage):
                info = ctypes.cast(info_pointer, ctypes.POINTER(BITMAPINFO)).contents
                self.asserted_top_down = info.bmiHeader.biHeight == -2
                ctypes.memmove(output, bytes((0, 0, 255, 0, 255, 0, 0, 0)), 8)  # BGRA red, then blue
                return lines

            def DeleteDC(self, _hdc):
                calls.append("delete")
                return 1

        gdi = FakeGdi32()
        png = bitmap_to_png(33, gdi, FakeUser32())
        self.assertTrue(gdi.asserted_top_down)
        self.assertEqual(zlib.decompress(png_chunks(png)[b"IDAT"][0]), b"\0\xff\0\0\0\0\0\xff")
        self.assertCountEqual(calls, ["delete", "release"])

    def test_cancel_during_bitmap_conversion_releases_gdi_handles(self) -> None:
        calls: list[str] = []
        cancel_event = Event()

        class FakeUser32:
            def GetDC(self, _hwnd):
                return 11

            def ReleaseDC(self, _hwnd, _hdc):
                calls.append("release")
                return 1

        class FakeGdi32:
            def GetObjectW(self, _bitmap, _size, output):
                bitmap = ctypes.cast(output, ctypes.POINTER(BITMAP)).contents
                bitmap.bmWidth = 1
                bitmap.bmHeight = 2
                return ctypes.sizeof(BITMAP)

            def CreateCompatibleDC(self, _hdc):
                return 22

            def GetDIBits(self, _hdc, _bitmap, _start, lines, output, _info, _usage):
                ctypes.memmove(output, bytes(8), 8)
                cancel_event.set()
                return lines

            def DeleteDC(self, _hdc):
                calls.append("delete")
                return 1

        with self.assertRaises(OperationCancelled):
            bitmap_to_png(33, FakeGdi32(), FakeUser32(), cancel_event=cancel_event)
        self.assertCountEqual(calls, ["delete", "release"])

    def test_bitmap_pixel_limit_is_checked_before_pixel_extraction(self) -> None:
        class FakeGdi:
            def GetObjectW(self, _bitmap, _size, output):
                bitmap = ctypes.cast(output, ctypes.POINTER(BITMAP)).contents
                bitmap.bmWidth = 2
                bitmap.bmHeight = 2
                return ctypes.sizeof(BITMAP)

            def __getattr__(self, _name):
                raise AssertionError("GDI pixel extraction should not run for rejected dimensions")

        class FakeUser32:
            pass

        with self.assertRaisesRegex(ValueError, "dimensions"):
            bitmap_to_png(1, FakeGdi(), FakeUser32(), max_pixels=0)


if __name__ == "__main__":
    unittest.main()
