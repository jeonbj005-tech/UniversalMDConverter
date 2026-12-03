"""Small data model shared by clipboard adapters, converters, and the UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ClipboardFormat:
    format_id: int
    name: str
    size: int | None
    readable: bool
    reason: str = ""


@dataclass(slots=True)
class ClipboardSnapshot:
    formats: list[ClipboardFormat] = field(default_factory=list)
    payloads: dict[str, bytes] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def get(self, *names: str) -> bytes | None:
        wanted = {name.casefold() for name in names}
        for name, value in self.payloads.items():
            if name.casefold() in wanted:
                return value
        return None


@dataclass(slots=True)
class ImageAsset:
    filename: str
    data: bytes
    mime_type: str
    sha256: str


@dataclass(slots=True)
class ConversionOutput:
    source_format: str
    markdown: str
    source_text: str
    table_rows: list[list[list[str]]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    image_assets: list[ImageAsset] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PasteItem:
    item_id: str
    title: str
    category: str
    source_format: str
    markdown: str
    source_text: str
    table_rows: list[list[list[str]]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    image_assets: list[ImageAsset] = field(default_factory=list)
    formats: list[ClipboardFormat] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    fingerprint: str = ""
