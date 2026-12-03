"""Convert snapshots to Markdown and assemble an incremental document."""

from __future__ import annotations

import hashlib
import uuid
from threading import Event

from core.cancellation import check_cancelled
from core.clipboard_reader import decode_cf_unicode_text, extract_cf_html_fragment
from core.document_model import ClipboardSnapshot, ConversionOutput, PasteItem
from core.excel_parser import looks_like_tsv, tsv_to_markdown
from core.format_detector import available_image_payloads, detect_primary, has_spreadsheet_grid
from core.html_parser import convert_html
from core.image_extractor import ImageStore
from core.rtf_parser import rtf_to_text


def _decode_text(snapshot: ClipboardSnapshot, name: str, payload: bytes) -> str:
    if name == "CF_UNICODETEXT":
        try:
            return decode_cf_unicode_text(payload)
        except UnicodeDecodeError:
            snapshot.warnings.append("CF_UNICODETEXT contained an invalid UTF-16 code unit; replacement characters were inserted.")
            normalized = payload[: len(payload) - (len(payload) % 2)].decode("utf-16-le", errors="replace")
            return normalized.split("\x00", 1)[0]
    if name == "CF_TEXT":
        try:
            return payload.split(b"\0", 1)[0].decode("mbcs")
        except (LookupError, UnicodeDecodeError):
            return payload.split(b"\0", 1)[0].decode("cp1252", errors="replace")
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        snapshot.warnings.append(f"{name} contained invalid UTF-8; replacement characters were inserted.")
        return payload.decode("utf-8-sig", errors="replace")


def convert_snapshot(
    snapshot: ClipboardSnapshot,
    *,
    category: str = "Auto",
    first_row_is_header: bool = False,
    image_store: ImageStore | None = None,
    cancel_event: Event | None = None,
) -> ConversionOutput:
    check_cancelled(cancel_event)
    store = image_store or ImageStore()
    warnings = list(snapshot.warnings)
    current_assets = {}
    # Excel publishes raster previews alongside its real grid formats. When a
    # cell range is available, those previews duplicate the table as images.
    if not has_spreadsheet_grid(snapshot):
        for name, payload in available_image_payloads(snapshot):
            check_cancelled(cancel_event)
            asset = store.add(payload, "image/png" if name in ("PNG", "CF_BITMAP") else "",
                              dib=name in ("CF_DIB", "CF_DIBV5"))
            if not asset:
                warnings.append(f"The {name} image payload could not be decoded.")
            else:
                current_assets[asset.sha256] = asset

    name, payload = detect_primary(snapshot)
    table_rows: list[list[list[str]]] = []
    stats: dict[str, object] = {"clipboard_format_count": len(snapshot.formats)}
    source_text = ""

    if name == "HTML Format" and isinstance(payload, bytes):
        check_cancelled(cancel_event)
        html, fragment_warning = extract_cf_html_fragment(payload)
        if fragment_warning:
            warnings.append(fragment_warning)
        markdown, source_text, table_rows, images, html_warnings = convert_html(
            html, store, first_row_is_header=category.casefold() == "excel" and first_row_is_header,
            cancel_event=cancel_event,
        )
        current_assets.update({asset.sha256: asset for asset in images})
        warnings.extend(html_warnings)
        stats["image_count"] = len(images)
        if not markdown.strip() and not source_text.strip() and not table_rows:
            fallback_snapshot = ClipboardSnapshot(
                formats=snapshot.formats,
                payloads={key: value for key, value in snapshot.payloads.items()
                          if key.casefold() != "html format"},
                warnings=list(snapshot.warnings),
            )
            fallback_name, _ = detect_primary(fallback_snapshot)
            if fallback_name:
                fallback = convert_snapshot(
                    fallback_snapshot,
                    category=category,
                    first_row_is_header=first_row_is_header,
                    image_store=store,
                    cancel_event=cancel_event,
                )
                fallback.warnings = list(dict.fromkeys(
                    warnings + [f"The HTML clipboard payload was empty; {fallback_name} was used instead."]
                    + fallback.warnings
                ))
                return fallback
        source_format = "HTML Format"
    elif name == "Rich Text Format" and isinstance(payload, bytes):
        source_text, rtf_warnings = rtf_to_text(payload, cancel_event=cancel_event)
        warnings.extend(rtf_warnings)
        markdown = source_text
        source_format = "Rich Text Format"
    elif name in ("CF_UNICODETEXT", "CF_TEXT") and isinstance(payload, bytes):
        source_text = _decode_text(snapshot, name, payload)
        if source_text and (category.casefold() == "excel" or (category.casefold() == "auto" and looks_like_tsv(source_text))):
            markdown, rows = tsv_to_markdown(source_text, first_row_is_header=first_row_is_header,
                                             cancel_event=cancel_event)
            table_rows = [rows] if rows else []
            source_format = "Clipboard TSV"
            stats["rows"] = len(rows)
            stats["columns"] = max((len(row) for row in rows), default=0)
            if not first_row_is_header and rows:
                warnings.append("No header row was inferred. The copied grid was retained as an HTML table.")
        else:
            markdown = source_text
            source_format = name
    else:
        markdown = ""
        source_format = "No supported data"
        warnings.append("No supported text, HTML, RTF, or image data was available on the clipboard.")

    referenced = {asset.filename for asset in current_assets.values() if asset.filename in markdown}
    unreferenced = [asset for asset in current_assets.values() if asset.filename not in referenced]
    if unreferenced:
        block = "\n\n".join(f"![Pasted image {index}](images/{asset.filename})" for index, asset in enumerate(unreferenced, 1))
        markdown = (markdown.rstrip() + "\n\n" + block).strip()
        warnings.append("The clipboard exposed one or more images without their original inline position; they were added after the copied text.")

    stats.setdefault("table_count", len(table_rows))
    stats.setdefault("table_cells", sum(len(row) for table in table_rows for row in table))
    if table_rows:
        stats["rows"] = sum(len(table) for table in table_rows)
        stats["columns"] = max((len(row) for table in table_rows for row in table), default=0)
        stats["table_shapes"] = [
            {"rows": len(table), "columns": max((len(row) for row in table), default=0)}
            for table in table_rows
        ]
    item_images = [asset for asset in current_assets.values() if asset.filename in markdown]
    stats.setdefault("image_count", len(item_images))
    return ConversionOutput(
        source_format=source_format,
        markdown=markdown,
        source_text=source_text,
        table_rows=table_rows,
        warnings=list(dict.fromkeys(warnings)),
        image_assets=item_images,
        stats=stats,
    )


def create_paste_item(output: ConversionOutput, *, title: str, category: str) -> PasteItem:
    assets = "\0".join(asset.sha256 for asset in output.image_assets)
    fingerprint = hashlib.sha256((output.source_format + "\0" + output.source_text + "\0" + output.markdown + "\0" + assets).encode("utf-8")).hexdigest()
    return PasteItem(
        item_id=uuid.uuid4().hex,
        title=title,
        category=category,
        source_format=output.source_format,
        markdown=output.markdown,
        source_text=output.source_text,
        table_rows=output.table_rows,
        warnings=output.warnings,
        image_assets=output.image_assets,
        stats=output.stats,
        fingerprint=fingerprint,
    )


def assemble_markdown(document_name: str, items: list[PasteItem], *, cancel_event: Event | None = None) -> str:
    blocks = [f"# {document_name.strip() or 'Untitled document'}"]
    add_item_headings = len(items) > 1 and any(item.category in ("Excel", "PDF", "PowerPoint") for item in items)
    for index, item in enumerate(items, 1):
        check_cancelled(cancel_event)
        if add_item_headings and item.category in ("Excel", "PDF", "PowerPoint"):
            blocks.append(f"## {item.title.strip() or f'{item.category} item {index}'}")
        if item.markdown.strip():
            blocks.append(item.markdown.strip())
    return "\n\n".join(blocks).rstrip() + "\n"
