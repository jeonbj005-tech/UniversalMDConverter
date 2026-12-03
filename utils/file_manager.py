"""Safe output naming and atomic writes for conversion projects."""

from __future__ import annotations

import os
import json
from pathlib import Path
import re
import tempfile
from typing import Iterable
from threading import Event

from core.cancellation import check_cancelled
from core.document_model import ImageAsset, PasteItem
from core.section_splitter import split_markdown_sections

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {
    "CON", "CONIN$", "CONOUT$", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
    *(f"COM{i}" for i in "¹²³"), *(f"LPT{i}" for i in "¹²³"),
}
_SECTION_MANIFEST = ".universal_md_converter_sections.json"


def safe_filename(name: str, fallback: str = "Document") -> str:
    cleaned = _INVALID.sub("_", name).strip().rstrip(". ")
    cleaned = cleaned[:120].rstrip(". ")
    if not cleaned:
        cleaned = fallback
    device_name = cleaned.split(".", 1)[0].rstrip(". ").upper()
    if device_name in _RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False) as temp:
            temporary_name = temp.name
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temporary_name, path)
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def build_section_documents(
    items: Iterable[PasteItem],
    *,
    mode: str = "붙여넣은 항목",
    max_chars: int = 0,
    document_name: str = "",
    cancel_event: Event | None = None,
) -> list[tuple[str, str]]:
    """Build path-safe per-item or heading-based Markdown files."""
    documents: list[tuple[str, str]] = []
    used: set[str] = set()
    for index, item in enumerate(items, 1):
        check_cancelled(cancel_event)
        title = item.title.strip() or f"Section {index}"
        if mode == "붙여넣은 항목":
            chunks = [(title, [], item.markdown.strip())]
        elif mode == "Markdown 제목":
            chunks = [
                (chunk.title, chunk.heading_path, chunk.markdown)
                for chunk in split_markdown_sections(item.markdown, max_chars=max_chars, cancel_event=cancel_event)
            ]
        else:
            raise ValueError(f"Unsupported section split mode: {mode}")

        for chunk_title, heading_path, body in chunks:
            check_cancelled(cancel_event)
            stem = safe_filename(f"{len(documents) + 1:03d}_{title}_{chunk_title}",
                                 fallback=f"{len(documents) + 1:03d}_Section")
            filename = f"{stem}.md"
            counter = 2
            while filename.casefold() in used:
                filename = f"{stem}_{counter}.md"
                counter += 1
            used.add(filename.casefold())

            metadata = [
                "---",
                f"document: {json.dumps(document_name, ensure_ascii=False)}",
                f"source_item: {json.dumps(title, ensure_ascii=False)}",
                f"source_category: {json.dumps(item.category, ensure_ascii=False)}",
                f"source_format: {json.dumps(item.source_format, ensure_ascii=False)}",
                f"section_title: {json.dumps(chunk_title, ensure_ascii=False)}",
            ]
            if heading_path:
                metadata.append("heading_path:")
                metadata.extend(f"  - {json.dumps(part, ensure_ascii=False)}" for part in heading_path)
            else:
                metadata.append("heading_path: []")
            markdown = "\n".join(metadata) + "\n---\n\n" + (body + "\n" if body else "")
            markdown = re.sub(r"(\]\()images/", r"\1../images/", markdown)
            markdown = re.sub(r"(\bsrc=[\"'])images/", r"\1../images/", markdown)
            documents.append((filename, markdown))
    return documents


def save_project(
    parent_directory: str | Path,
    document_name: str,
    markdown: str,
    report: str,
    images: Iterable[ImageAsset],
    *,
    overwrite: bool = False,
    section_documents: Iterable[tuple[str, str]] | None = None,
    cancel_event: Event | None = None,
) -> Path:
    """Write the MD, report, and referenced images under a document folder."""
    parent = Path(parent_directory).expanduser().resolve()
    folder_name = safe_filename(document_name)
    output_folder = parent / folder_name
    markdown_path = output_folder / f"{folder_name}.md"
    report_path = output_folder / "conversion_report.md"
    if markdown_path.exists() and not overwrite:
        raise FileExistsError(markdown_path)
    check_cancelled(cancel_event)

    prepared_images = list(images)
    image_names: set[str] = set()
    for asset in prepared_images:
        basename = Path(asset.filename).name
        if (basename != asset.filename or basename in ("", ".", "..")
                or safe_filename(basename) != basename):
            raise ValueError(f"Unsafe image file name: {asset.filename}")
        normalized = basename.casefold()
        if normalized in image_names:
            raise ValueError(f"Duplicate image file name: {asset.filename}")
        image_names.add(normalized)

    prepared_sections: dict[str, str] | None = None
    normalized_section_names: set[str] = set()
    old_managed: set[str] = set()
    sections_directory = output_folder / "sections"
    if section_documents is not None:
        prepared_sections = {}
        for filename, section_markdown in section_documents:
            basename = Path(filename).name
            if (basename != filename or basename in ("", ".", "..")
                    or Path(basename).suffix.casefold() != ".md"
                    or safe_filename(basename) != basename):
                raise ValueError(f"Unsafe section file name: {filename}")
            normalized = basename.casefold()
            if normalized in normalized_section_names:
                raise ValueError(f"Duplicate section file name: {filename}")
            prepared_sections[basename] = section_markdown
            normalized_section_names.add(normalized)

        manifest_path = sections_directory / _SECTION_MANIFEST
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(manifest, list):
                old_managed = {
                    name for name in manifest
                    if isinstance(name, str) and Path(name).name == name and name.endswith(".md")
                }
        except (OSError, UnicodeError, json.JSONDecodeError):
            old_managed = set()
        old_managed_casefolded = {name.casefold() for name in old_managed}
        if not overwrite:
            for filename in prepared_sections:
                target = sections_directory / filename
                if target.exists() and filename.casefold() not in old_managed_casefolded:
                    raise FileExistsError(target)

    # Saving starts as a short commit phase; cancellation is checked before this
    # point so the visible project files are not left half-written by a cancel.
    output_folder.mkdir(parents=True, exist_ok=True)
    images_directory = output_folder / "images"
    images_directory.mkdir(parents=True, exist_ok=True)
    _atomic_write(markdown_path, markdown.encode("utf-8"))
    _atomic_write(report_path, report.encode("utf-8"))
    for asset in prepared_images:
        basename = Path(asset.filename).name
        image_path = images_directory / basename
        if image_path.exists() and image_path.read_bytes() == asset.data:
            continue
        _atomic_write(image_path, asset.data)

    if prepared_sections is not None:
        sections_directory.mkdir(parents=True, exist_ok=True)
        for filename, section_markdown in prepared_sections.items():
            _atomic_write((sections_directory / filename), section_markdown.encode("utf-8"))
        prepared_names_by_casefold = {name.casefold(): name for name in prepared_sections}
        for stale_name in old_managed:
            stale_path = sections_directory / stale_name
            replacement_name = prepared_names_by_casefold.get(stale_name.casefold())
            if replacement_name is not None:
                replacement_path = sections_directory / replacement_name
                try:
                    if os.path.samefile(stale_path, replacement_path):
                        continue
                except OSError:
                    pass
                if stale_path.is_file():
                    stale_path.unlink()
                continue
            if stale_path.is_file():
                stale_path.unlink()
        manifest_path = sections_directory / _SECTION_MANIFEST
        if prepared_sections:
            manifest_data = json.dumps(sorted(prepared_sections), ensure_ascii=False, indent=2).encode("utf-8")
            _atomic_write(manifest_path, manifest_data)
        else:
            manifest_path.unlink(missing_ok=True)
            try:
                sections_directory.rmdir()
            except OSError:
                pass
    return output_folder
