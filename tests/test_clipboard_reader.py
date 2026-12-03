from __future__ import annotations

import ctypes
import unittest
from unittest.mock import patch

from core.bitmap import BITMAP, BITMAPINFO
from core.clipboard_reader import read_clipboard_snapshot


class FakeUser32:
    def __init__(self) -> None:
        self.closed = False

    def RegisterClipboardFormatW(self, name: str) -> int:
        return {"HTML Format": 0xC001, "Rich Text Format": 0xC002, "PNG": 0xC003}[name]

    def OpenClipboard(self, _owner) -> bool:
        return True

    def EnumClipboardFormats(self, current: int) -> int:
        return 2 if current == 0 else 0  # CF_BITMAP

    def GetClipboardData(self, _format_id: int) -> int:
        return 99

    def CloseClipboard(self) -> bool:
        self.closed = True
        return True

    def GetDC(self, _hwnd):
        return 11

    def ReleaseDC(self, _hwnd, _hdc):
        return 1


class BusyUser32(FakeUser32):
    def OpenClipboard(self, _owner) -> bool:
        return False


class FakeKernel32:
    pass


class FakeGdi32:
    def GetObjectW(self, _bitmap, _size, output):
        bitmap = ctypes.cast(output, ctypes.POINTER(BITMAP)).contents
        bitmap.bmWidth = 1
        bitmap.bmHeight = 1
        return ctypes.sizeof(BITMAP)

    def CreateCompatibleDC(self, _hdc):
        return 22

    def GetDIBits(self, _hdc, _bitmap, _start, lines, output, info_pointer, _usage):
        info = ctypes.cast(info_pointer, ctypes.POINTER(BITMAPINFO)).contents
        if info.bmiHeader.biBitCount != 32:
            return 0
        ctypes.memmove(output, bytes((0, 0, 255, 0)), 4)  # BGRA red pixel
        return lines

    def DeleteDC(self, _hdc):
        return True


class ClipboardReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.user32 = FakeUser32()
        self.gdi32 = FakeGdi32()
        self.apis = (self.user32, FakeKernel32(), self.gdi32)

    def test_cf_bitmap_is_converted_and_returned_as_readable_png(self) -> None:
        with patch("core.clipboard_reader._win_api", return_value=self.apis):
            snapshot = read_clipboard_snapshot()

        record = next(item for item in snapshot.formats if item.name == "CF_BITMAP")
        self.assertTrue(record.readable)
        self.assertGreater(record.size or 0, 0)
        self.assertTrue(snapshot.payloads["CF_BITMAP"].startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertTrue(self.user32.closed)

    def test_converted_bitmap_respects_aggregate_clipboard_limit(self) -> None:
        with patch("core.clipboard_reader._win_api", return_value=self.apis):
            snapshot = read_clipboard_snapshot(max_bytes=1)

        record = next(item for item in snapshot.formats if item.name == "CF_BITMAP")
        self.assertFalse(record.readable)
        self.assertNotIn("CF_BITMAP", snapshot.payloads)
        self.assertIn("Converted PNG exceeds", record.reason)
        self.assertTrue(self.user32.closed)

    def test_clipboard_open_failure_preserves_native_error_code(self) -> None:
        apis = (BusyUser32(), FakeKernel32(), self.gdi32)
        with patch("core.clipboard_reader._win_api", return_value=apis), \
                patch("core.clipboard_reader.ctypes.get_last_error", return_value=5), \
                patch("core.clipboard_reader.time.sleep"):
            with self.assertRaises(OSError) as caught:
                read_clipboard_snapshot()
        self.assertEqual(caught.exception.errno, 5)
        self.assertIn("Win32 error 5", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
