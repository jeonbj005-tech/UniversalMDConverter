"""Read Windows clipboard formats on explicit user action only."""

from __future__ import annotations

import ctypes
import re
import sys
import time
from ctypes import wintypes
from threading import Event

from core.bitmap import bitmap_to_png
from core.cancellation import check_cancelled
from config import CLIPBOARD_FORMATS, MAX_CLIPBOARD_BYTES, REGISTERED_FORMAT_NAMES
from core.document_model import ClipboardFormat, ClipboardSnapshot


def extract_cf_html_fragment(raw: bytes) -> tuple[str, str | None]:
    """Return a CF_HTML fragment using byte offsets, with a marker fallback."""
    values: dict[str, int] = {}
    header = raw[: min(len(raw), 8192)]
    for key in (b"StartHTML", b"EndHTML", b"StartFragment", b"EndFragment"):
        match = re.search(rb"(?:^|\r?\n)" + key + rb":\s*(-?\d+)", header)
        if match:
            try:
                values[key.decode("ascii")] = int(match.group(1))
            except ValueError:
                pass

    start = values.get("StartFragment", -1)
    end = values.get("EndFragment", -1)
    if 0 <= start < end <= len(raw):
        try:
            return raw[start:end].decode("utf-8-sig"), None
        except UnicodeDecodeError:
            return raw[start:end].decode("utf-8", errors="replace"), "CF_HTML fragment contained invalid UTF-8 bytes."

    start_marker = b"<!--StartFragment-->"
    end_marker = b"<!--EndFragment-->"
    marker_start = raw.find(start_marker)
    marker_end = raw.find(end_marker, marker_start + len(start_marker)) if marker_start >= 0 else -1
    if marker_start >= 0 and marker_end >= 0:
        fragment = raw[marker_start + len(start_marker):marker_end]
        try:
            return fragment.decode("utf-8-sig"), "CF_HTML offsets were invalid; fragment markers were used."
        except UnicodeDecodeError:
            return fragment.decode("utf-8", errors="replace"), "CF_HTML offsets were invalid and the fragment had invalid UTF-8."

    html_start = values.get("StartHTML", -1)
    html_end = values.get("EndHTML", -1)
    if 0 <= html_start < html_end <= len(raw):
        chunk = raw[html_start:html_end]
        warning = "CF_HTML fragment offsets were missing; the HTML document was used."
        return chunk.decode("utf-8-sig", errors="replace"), warning

    text = raw.decode("utf-8-sig", errors="replace")
    first_tag = text.find("<")
    if first_tag >= 0:
        return text[first_tag:], "CF_HTML offsets and fragment markers were missing; the remaining HTML was used."
    return text, "CF_HTML did not contain an HTML fragment boundary."


def decode_cf_unicode_text(raw: bytes) -> str:
    """Decode a NUL-terminated CF_UNICODETEXT payload."""
    text = raw[: len(raw) - (len(raw) % 2)].decode("utf-16-le", errors="strict")
    return text.split("\x00", 1)[0]


def _win_api():
    if sys.platform != "win32":
        raise RuntimeError("Windows clipboard access is available only on Windows.")

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardFormatNameW.argtypes = [wintypes.UINT, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClipboardFormatNameW.restype = ctypes.c_int
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = [wintypes.HANDLE]
    kernel32.GlobalSize.restype = ctypes.c_size_t

    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
    gdi32.GetObjectW.restype = ctypes.c_int
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HANDLE, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int
    return user32, kernel32, gdi32


def read_clipboard_snapshot(max_bytes: int = MAX_CLIPBOARD_BYTES, *, cancel_event: Event | None = None) -> ClipboardSnapshot:
    """Read supported clipboard formats and enumerate every available format."""
    check_cancelled(cancel_event)
    user32, kernel32, gdi32 = _win_api()
    snapshot = ClipboardSnapshot()
    registered = {
        user32.RegisterClipboardFormatW(name): name
        for name in REGISTERED_FORMAT_NAMES
    }
    known_names = dict(CLIPBOARD_FORMATS)
    known_names.update(registered)

    opened = False
    last_error = 0
    for attempt in range(20):
        check_cancelled(cancel_event)
        if user32.OpenClipboard(None):
            opened = True
            break
        last_error = ctypes.get_last_error()
        time.sleep(0.025 * (attempt + 1))
    if not opened:
        if last_error:
            raise OSError(last_error, f"Could not open the Windows clipboard (Win32 error {last_error}).")
        raise OSError("Windows clipboard is busy. Try pasting again in a moment.")

    try:
        captured_bytes = 0
        available: list[int] = []
        current = 0
        while True:
            check_cancelled(cancel_event)
            current = user32.EnumClipboardFormats(current)
            if current == 0:
                break
            available.append(int(current))

        for format_id in available:
            check_cancelled(cancel_event)
            name = known_names.get(format_id)
            if not name:
                buf = ctypes.create_unicode_buffer(256)
                length = user32.GetClipboardFormatNameW(format_id, buf, len(buf))
                name = buf.value if length else f"Clipboard format {format_id}"

            if format_id in (3, 9, 14, 0x80, 0x82, 0x83, 0x8E):  # Metafile/owner-display handles are not HGLOBAL payloads.
                snapshot.formats.append(ClipboardFormat(
                    format_id, name, None, False,
                    "GDI or owner-display format is listed but not copied by this version.",
                ))
                snapshot.warnings.append(f"{name} was offered but could not be safely copied.")
                continue

            handle = user32.GetClipboardData(format_id)
            if not handle:
                snapshot.formats.append(ClipboardFormat(format_id, name, None, False, "GetClipboardData failed."))
                continue

            if format_id == 2:  # CF_BITMAP is an HBITMAP, not a global-memory block.
                try:
                    bitmap_png = bitmap_to_png(handle, gdi32, user32, cancel_event=cancel_event)
                except (OSError, ValueError, ctypes.ArgumentError) as exc:
                    snapshot.formats.append(ClipboardFormat(format_id, name, None, False, str(exc)))
                    snapshot.warnings.append(f"{name} was offered but could not be converted to PNG: {exc}")
                    continue
                size = len(bitmap_png)
                if captured_bytes + size > max_bytes:
                    snapshot.formats.append(ClipboardFormat(format_id, name, size, False,
                                                            "Converted PNG exceeds configured read limit."))
                    snapshot.warnings.append(f"{name} PNG would exceed the {max_bytes // (1024 * 1024)} MiB aggregate clipboard read limit.")
                    continue
                snapshot.formats.append(ClipboardFormat(format_id, name, size, True))
                snapshot.payloads[name] = bitmap_png
                captured_bytes += size
                continue

            processable = format_id in (1, 8, 13, 17) or name in REGISTERED_FORMAT_NAMES
            if not processable:
                snapshot.formats.append(ClipboardFormat(
                    format_id, name, None, False, "Format handle is available, but its payload is not parsed.",
                ))
                snapshot.warnings.append(f"{name} was available but is not handled by this version.")
                continue

            size = int(kernel32.GlobalSize(handle))
            if size > max_bytes or captured_bytes + size > max_bytes:
                snapshot.formats.append(ClipboardFormat(format_id, name, size, False, "Payload exceeds configured read limit."))
                snapshot.warnings.append(f"{name} would exceed the {max_bytes // (1024 * 1024)} MiB aggregate clipboard read limit.")
                continue

            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                snapshot.formats.append(ClipboardFormat(format_id, name, size, False, "GlobalLock failed."))
                continue
            try:
                payload = ctypes.string_at(pointer, size)
            finally:
                kernel32.GlobalUnlock(handle)

            snapshot.formats.append(ClipboardFormat(
                format_id, name, size, processable,
                "" if processable else "Format is enumerated but not parsed.",
            ))
            if processable:
                snapshot.payloads[name] = payload
                captured_bytes += size

        if not available:
            snapshot.warnings.append("The clipboard did not expose any formats.")
    finally:
        user32.CloseClipboard()
    return snapshot
