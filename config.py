"""Application constants for Universal MD Converter."""

APP_NAME = "Universal MD Converter"
APP_VERSION = "0.1.0"
MAX_CLIPBOARD_BYTES = 256 * 1024 * 1024
CLIPBOARD_FORMATS = {
    1: "CF_TEXT",
    2: "CF_BITMAP",
    8: "CF_DIB",
    13: "CF_UNICODETEXT",
    17: "CF_DIBV5",
}
REGISTERED_FORMAT_NAMES = ("HTML Format", "Rich Text Format", "PNG")
