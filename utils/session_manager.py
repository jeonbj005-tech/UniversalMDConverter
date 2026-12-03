"""Explicit, local project-session persistence for recovery between runs."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any
import zipfile

from core.document_model import ClipboardFormat, ImageAsset, PasteItem

SESSION_VERSION = 3
MAX_SESSION_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_SESSION_ENTRIES = 100_001
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


@dataclass(slots=True)
class SessionState:
    document_name: str
    category: str
    output_directory: str
    first_row_is_header: bool
    split_sections: bool
    section_mode: str
    section_max_chars: int
    items: list[PasteItem]


def _image_metadata(items: list[PasteItem]) -> dict[str, ImageAsset]:
    assets: dict[str, ImageAsset] = {}
    for item in items:
        for asset in item.image_assets:
            if not _DIGEST.fullmatch(asset.sha256) or hashlib.sha256(asset.data).hexdigest() != asset.sha256:
                raise ValueError(f"Image checksum is invalid: {asset.filename}")
            if Path(asset.filename).name != asset.filename or asset.filename in ("", ".", ".."):
                raise ValueError(f"Image file name is unsafe: {asset.filename}")
            assets.setdefault(asset.sha256, asset)
    return assets


def save_session(
    file_path: str | Path,
    *,
    document_name: str,
    category: str,
    output_directory: str,
    first_row_is_header: bool,
    split_sections: bool,
    section_mode: str = "붙여넣은 항목",
    section_max_chars: int = 0,
    items: list[PasteItem],
) -> Path:
    """Write a versioned ZIP session atomically; documents remain local."""
    if (not isinstance(section_max_chars, int) or isinstance(section_max_chars, bool)
            or not 0 <= section_max_chars <= 1_000_000):
        raise ValueError("The section size setting must be an integer from 0 to 1,000,000.")
    path = Path(file_path).expanduser().resolve()
    if path.suffix.casefold() != ".umdc":
        path = path.with_suffix(".umdc")
    if len(items) > 100_000:
        raise ValueError("The session contains too many paste items.")
    assets = _image_metadata(items)
    payload: dict[str, Any] = {
        "version": SESSION_VERSION,
        "document_name": document_name,
        "category": category,
        "output_directory": output_directory,
        "first_row_is_header": bool(first_row_is_header),
        "split_sections": bool(split_sections),
        "section_mode": section_mode,
        "section_max_chars": section_max_chars,
        "items": [],
        "assets": {
            digest: {"filename": asset.filename, "mime_type": asset.mime_type}
            for digest, asset in assets.items()
        },
    }
    for item in items:
        payload["items"].append({
            "item_id": item.item_id,
            "title": item.title,
            "category": item.category,
            "source_format": item.source_format,
            "markdown": item.markdown,
            "source_text": item.source_text,
            "table_rows": item.table_rows,
            "warnings": item.warnings,
            "formats": [
                {"format_id": fmt.format_id, "name": fmt.name, "size": fmt.size,
                 "readable": fmt.readable, "reason": fmt.reason}
                for fmt in item.formats
            ],
            "stats": item.stats,
            "fingerprint": item.fingerprint,
            "image_shas": [asset.sha256 for asset in item.image_assets],
        })
    json_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(json_bytes) + sum(len(asset.data) for asset in assets.values()) > MAX_SESSION_UNCOMPRESSED_BYTES:
        raise ValueError("The session exceeds the 512 MiB uncompressed save limit.")
    if len(assets) + 1 > MAX_SESSION_ENTRIES:
        raise ValueError("The session contains too many images.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False) as temp:
            temporary_name = temp.name
        with zipfile.ZipFile(temporary_name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr("session.json", json_bytes, compress_type=zipfile.ZIP_DEFLATED)
            for digest, asset in assets.items():
                archive.writestr(f"images/{digest}", asset.data, compress_type=zipfile.ZIP_STORED)
        with open(temporary_name, "r+b") as temp_file:
            os.fsync(temp_file.fileno())
        os.replace(temporary_name, path)
        temporary_name = ""
        return path
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def _as_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Session field '{field_name}' must be text.")
    return value


def _as_table_rows(value: Any) -> list[list[list[str]]]:
    if not isinstance(value, list):
        raise ValueError("Session table data is malformed.")
    tables: list[list[list[str]]] = []
    for table in value:
        if not isinstance(table, list):
            raise ValueError("Session table data is malformed.")
        rows: list[list[str]] = []
        for row in table:
            if not isinstance(row, list) or not all(isinstance(cell, str) for cell in row):
                raise ValueError("Session table row is malformed.")
            rows.append(row)
        tables.append(rows)
    return tables


def load_session(file_path: str | Path) -> SessionState:
    """Read and validate a local session without changing application state."""
    path = Path(file_path).expanduser().resolve()
    try:
        with zipfile.ZipFile(path, "r") as archive:
            infos = archive.infolist()
            if len(infos) > MAX_SESSION_ENTRIES:
                raise ValueError("Session contains too many files.")
            total_size = sum(info.file_size for info in infos)
            if total_size > MAX_SESSION_UNCOMPRESSED_BYTES:
                raise ValueError("Session exceeds the 512 MiB uncompressed read limit.")
            seen: set[str] = set()
            for info in infos:
                if info.filename != "session.json" and not re.fullmatch(r"images/[0-9a-f]{64}", info.filename):
                    raise ValueError("Session contains an unexpected or unsafe file path.")
                if info.filename in seen:
                    raise ValueError("Session contains duplicate files.")
                seen.add(info.filename)
            if "session.json" not in seen:
                raise ValueError("Session metadata is missing.")
            raw_manifest = archive.read("session.json")
            data = json.loads(raw_manifest.decode("utf-8"))
            if not isinstance(data, dict) or data.get("version") not in (1, 2, SESSION_VERSION):
                raise ValueError("This session version is unsupported.")
            raw_items = data.get("items")
            raw_assets = data.get("assets")
            if not isinstance(raw_items, list) or not isinstance(raw_assets, dict):
                raise ValueError("Session item or image metadata is malformed.")
            if len(raw_items) > 100_000:
                raise ValueError("Session contains too many paste items.")
            if data.get("category") not in ("자동", "Word", "한글", "Excel", "PDF", "PowerPoint", "웹 문서"):
                raise ValueError("Session document type is unsupported.")

            assets: dict[str, ImageAsset] = {}
            for digest, metadata in raw_assets.items():
                if not isinstance(digest, str) or not _DIGEST.fullmatch(digest) or not isinstance(metadata, dict):
                    raise ValueError("Session image metadata is malformed.")
                raw_image = archive.read(f"images/{digest}")
                if hashlib.sha256(raw_image).hexdigest() != digest:
                    raise ValueError(f"Session image checksum failed: {digest}")
                filename = _as_string(metadata.get("filename"), "image filename")
                if Path(filename).name != filename or filename in ("", ".", ".."):
                    raise ValueError("Session image file name is unsafe.")
                mime_type = _as_string(metadata.get("mime_type"), "image MIME type")
                assets[digest] = ImageAsset(filename, raw_image, mime_type, digest)
            expected_files = {"session.json", *(f"images/{digest}" for digest in assets)}
            if seen != expected_files:
                raise ValueError("Session image files do not match their metadata.")

            items: list[PasteItem] = []
            seen_item_ids: set[str] = set()
            referenced_shas: set[str] = set()
            for raw_item in raw_items:
                if not isinstance(raw_item, dict):
                    raise ValueError("Session paste item is malformed.")
                raw_formats = raw_item.get("formats", [])
                raw_shas = raw_item.get("image_shas", [])
                raw_warnings = raw_item.get("warnings", [])
                stats = raw_item.get("stats", {})
                if not isinstance(raw_formats, list) or not isinstance(raw_shas, list):
                    raise ValueError("Session item format or image references are malformed.")
                if not isinstance(raw_warnings, list) or not all(isinstance(warning, str) for warning in raw_warnings):
                    raise ValueError("Session item warnings are malformed.")
                if not isinstance(stats, dict):
                    raise ValueError("Session item statistics are malformed.")
                formats: list[ClipboardFormat] = []
                for raw_format in raw_formats:
                    if not isinstance(raw_format, dict):
                        raise ValueError("Session clipboard format is malformed.")
                    format_id, size, readable = raw_format.get("format_id"), raw_format.get("size"), raw_format.get("readable")
                    if not isinstance(format_id, int) or (size is not None and not isinstance(size, int)) or not isinstance(readable, bool):
                        raise ValueError("Session clipboard format values are malformed.")
                    formats.append(ClipboardFormat(
                        format_id, _as_string(raw_format.get("name"), "clipboard format name"), size,
                        readable, _as_string(raw_format.get("reason", ""), "clipboard format reason"),
                    ))
                if not all(isinstance(digest, str) and digest in assets for digest in raw_shas):
                    raise ValueError("Session image reference is missing.")
                item_id = _as_string(raw_item.get("item_id"), "item id")
                if not item_id or item_id in seen_item_ids:
                    raise ValueError("Session item IDs must be unique and non-empty.")
                seen_item_ids.add(item_id)
                referenced_shas.update(raw_shas)
                item_category = _as_string(raw_item.get("category"), "item category")
                if item_category not in ("Auto", "Word", "HWP", "Excel", "PDF", "PowerPoint", "Web"):
                    raise ValueError("Session paste item type is unsupported.")
                items.append(PasteItem(
                    item_id=item_id,
                    title=_as_string(raw_item.get("title"), "item title"),
                    category=item_category,
                    source_format=_as_string(raw_item.get("source_format"), "source format"),
                    markdown=_as_string(raw_item.get("markdown"), "Markdown"),
                    source_text=_as_string(raw_item.get("source_text"), "source text"),
                    table_rows=_as_table_rows(raw_item.get("table_rows", [])),
                    warnings=list(raw_warnings),
                    image_assets=[assets[digest] for digest in raw_shas],
                    formats=formats,
                    stats=stats,
                    fingerprint=_as_string(raw_item.get("fingerprint", ""), "fingerprint"),
                ))
            if referenced_shas != set(assets):
                raise ValueError("Session contains unreferenced image data.")

            first_header = data.get("first_row_is_header", False)
            split_sections = data.get("split_sections", False)
            if not isinstance(first_header, bool) or not isinstance(split_sections, bool):
                raise ValueError("Session settings are malformed.")
            section_mode = data.get("section_mode", "붙여넣은 항목")
            if section_mode not in ("붙여넣은 항목", "Markdown 제목"):
                raise ValueError("Session section split mode is unsupported.")
            section_max_chars = data.get("section_max_chars", 0)
            if (not isinstance(section_max_chars, int) or isinstance(section_max_chars, bool)
                    or not 0 <= section_max_chars <= 1_000_000):
                raise ValueError("Session section size setting is malformed.")
            return SessionState(
                document_name=_as_string(data.get("document_name"), "document name"),
                category=_as_string(data.get("category"), "category"),
                output_directory=_as_string(data.get("output_directory"), "output directory"),
                first_row_is_header=first_header,
                split_sections=split_sections,
                section_mode=section_mode,
                section_max_chars=section_max_chars,
                items=items,
            )
    except KeyError as exc:
        raise ValueError("The session references a missing file.") from exc
    except zipfile.BadZipFile as exc:
        raise ValueError("The selected file is not a valid Universal MD Converter session.") from exc
