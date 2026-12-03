"""Local image decoding and content-addressed de-duplication."""

from __future__ import annotations

import base64
from collections.abc import Iterable
import hashlib
import mimetypes
import re
import struct
from html import unescape
from pathlib import Path
import tempfile
from urllib.parse import unquote_to_bytes, urlsplit
from urllib.request import url2pathname
from xml.etree import ElementTree

from core.bitmap import MAX_BITMAP_PIXELS
from core.document_model import ImageAsset

_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/tiff": ".tif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}
_LOCAL_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".svg"})
MAX_LOCAL_IMAGE_BYTES = 64 * 1024 * 1024


def _sniff_image(data: bytes, mime_type: str = "") -> tuple[str, str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if data.startswith(b"BM"):
        return "image/bmp", ".bmp"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff", ".tif"
    if mime_type == "image/svg+xml" or re.match(rb"\s*<\?xml|\s*<svg", data[:256], re.I):
        return "image/svg+xml", ".svg"
    guessed = mime_type.casefold().split(";", 1)[0].strip()
    return guessed, _EXTENSIONS.get(guessed, ".bin")


def _sanitize_svg(data: bytes) -> bytes:
    root = ElementTree.fromstring(data)
    forbidden = {"script", "foreignobject", "iframe", "object", "embed"}
    for parent in root.iter():
        for child in list(parent):
            if child.tag.rsplit("}", 1)[-1].casefold() in forbidden:
                parent.remove(child)
        for key in list(parent.attrib):
            local = key.rsplit("}", 1)[-1].casefold()
            value = parent.attrib[key].strip().casefold()
            if local.startswith("on") or (local in ("href", "src") and (":" in value or value.startswith("//"))):
                del parent.attrib[key]
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


class ImageStore:
    def __init__(self) -> None:
        self._by_hash: dict[str, ImageAsset] = {}

    @property
    def assets(self) -> list[ImageAsset]:
        return list(self._by_hash.values())

    def seed(self, assets: Iterable[ImageAsset]) -> None:
        """Restore validated assets while preserving their existing file names."""
        for asset in assets:
            if hashlib.sha256(asset.data).hexdigest() != asset.sha256:
                raise ValueError(f"Image checksum is invalid: {asset.filename}")
            self._by_hash.setdefault(asset.sha256, asset)

    def add(self, data: bytes, mime_type: str = "", *, dib: bool = False) -> ImageAsset | None:
        if dib:
            data, mime_type = self._decode_dib(data)
            if not data:
                return None
        mime, extension = _sniff_image(data, mime_type)
        if extension == ".svg":
            try:
                data = _sanitize_svg(data)
            except (ElementTree.ParseError, ValueError):
                return None
        if extension == ".bin" or not data:
            return None

        digest = hashlib.sha256(data).hexdigest()
        existing = self._by_hash.get(digest)
        if existing:
            return existing
        index = len(self._by_hash) + 1
        filename = f"figure_{index:04d}_{digest[:10]}{extension}"
        asset = ImageAsset(filename=filename, data=data, mime_type=mime, sha256=digest)
        self._by_hash[digest] = asset
        return asset

    @staticmethod
    def _decode_dib(dib: bytes) -> tuple[bytes, str]:
        if len(dib) < 40:
            return b"", ""
        try:
            header_size = struct.unpack_from("<I", dib, 0)[0]
            width = struct.unpack_from("<i", dib, 4)[0]
            height = abs(struct.unpack_from("<i", dib, 8)[0])
            bit_count = struct.unpack_from("<H", dib, 14)[0]
            compression = struct.unpack_from("<I", dib, 16)[0]
            colors_used = struct.unpack_from("<I", dib, 32)[0]
            if header_size < 40 or header_size > len(dib):
                return b"", ""
            if width <= 0 or height <= 0 or width * height > MAX_BITMAP_PIXELS:
                return b"", ""
            masks_size = 0
            if header_size == 40 and compression in (3, 6):
                masks_size = 16 if compression == 6 else 12
            palette_count = colors_used or ((1 << bit_count) if 0 < bit_count <= 8 else 0)
            pixel_offset = 14 + header_size + masks_size + palette_count * 4
            file_size = 14 + len(dib)
            bmp = b"BM" + struct.pack("<IHHI", file_size, 0, 0, pixel_offset) + dib
            from PIL import Image  # Optional dependency; imported only for DIB payloads.

            import io

            with Image.open(io.BytesIO(bmp)) as image:
                output = io.BytesIO()
                image.convert("RGBA" if "A" in image.getbands() else "RGB").save(output, format="PNG")
                return output.getvalue(), "image/png"
        except (ImportError, OSError, ValueError, struct.error):
            return b"", ""


def decode_data_url(url: str) -> tuple[bytes, str] | None:
    """Decode an inline data URL without fetching anything over the network."""
    if not url[:5].casefold() == "data:":
        return None
    try:
        header, body = url[5:].split(",", 1)
    except ValueError:
        return None
    parts = header.split(";")
    mime = parts[0].strip().casefold() or "text/plain"
    try:
        payload = base64.b64decode(body, validate=False) if any(p.casefold() == "base64" for p in parts[1:]) else unquote_to_bytes(body)
    except (ValueError, base64.binascii.Error):
        return None
    return payload, mime


def read_local_image_reference(url: str) -> tuple[bytes, str] | None:
    """Read an image file URL only when it resolves inside the system temp directory."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme.casefold() != "file" or parsed.netloc.casefold() not in ("", "localhost"):
            return None
        path = Path(url2pathname(parsed.path)).resolve(strict=True)
        temp_root = Path(tempfile.gettempdir()).resolve(strict=True)
        path.relative_to(temp_root)
        if not path.is_file() or path.suffix.casefold() not in _LOCAL_IMAGE_EXTENSIONS:
            return None
        if path.stat().st_size <= 0 or path.stat().st_size > MAX_LOCAL_IMAGE_BYTES:
            return None
        with path.open("rb") as source:
            data = source.read(MAX_LOCAL_IMAGE_BYTES + 1)
        if not data or len(data) > MAX_LOCAL_IMAGE_BYTES:
            return None
        mime_type, _ = mimetypes.guess_type(path.name)
        return data, mime_type or ""
    except (OSError, RuntimeError, ValueError):
        return None


def safe_image_alt(text: str) -> str:
    return unescape(re.sub(r"\s+", " ", text)).strip()
