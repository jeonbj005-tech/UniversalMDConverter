"""Evidence-based validation for data the converter actually received."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from html.parser import HTMLParser
from html import unescape
import re
from threading import Event

from core.cancellation import check_cancelled
from core.document_model import PasteItem

_TECH_TOKEN = re.compile(
    r"0[xX][0-9A-Fa-f]+|(?:REQ|SRS|SDD|ICD|EICD|STD|MSG|IF)[-_][A-Za-z0-9_.-]+|"
    r"[A-Za-z_][A-Za-z0-9_./:-]*|[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?%?|[가-힣]+|[А-Яа-яЁё]+",
    re.UNICODE,
)


class _VisibleMarkdown(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "br":
            self.parts.append("\n")
        elif tag == "img":
            self.parts.append(dict(attrs).get("alt", ""))


def _visible_markdown(markdown: str) -> str:
    parser = _VisibleMarkdown()
    parser.feed(markdown)
    value = "".join(parser.parts)
    value = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = value.replace("\\|", "|").replace("**", "").replace("~~", "").replace("`", "")
    return unescape(value)


def technical_tokens(text: str) -> Counter[str]:
    return Counter(_TECH_TOKEN.findall(text))


def validate_item(item: PasteItem, *, cancel_event: Event | None = None) -> dict[str, object]:
    check_cancelled(cancel_event)
    source = technical_tokens(item.source_text)
    output = technical_tokens(item.markdown)
    missing: list[str] = []
    for token, count in source.items():
        if output[token] < count:
            missing.extend([token] * (count - output[token]))
    expected_cells = sum(len(row) for table in item.table_rows for row in table)
    missing_cells = []
    visible = _visible_markdown(item.markdown)
    for table in item.table_rows:
        check_cancelled(cancel_event)
        for row in table:
            for cell in row:
                check_cancelled(cancel_event)
                if cell and cell.replace("\r\n", "\n").replace("\r", "\n") not in visible:
                    missing_cells.append(cell)
    complex_tables = any("retained as HTML" in warning for warning in item.warnings)
    cell_order_valid: bool | None = None if not item.table_rows or complex_tables else True
    out_of_order_cells: list[str] = []
    if cell_order_valid is not None:
        cursor = 0
        for table in item.table_rows:
            for row in table:
                for cell in row:
                    check_cancelled(cancel_event)
                    normalized = cell.replace("\r\n", "\n").replace("\r", "\n")
                    if not normalized:
                        continue
                    position = visible.find(normalized, cursor)
                    if position < 0:
                        cell_order_valid = False
                        out_of_order_cells.append(cell)
                    else:
                        cursor = position + len(normalized)
    image_missing = [asset.filename for asset in item.image_assets if f"images/{asset.filename}" not in item.markdown]
    if missing or missing_cells or image_missing or cell_order_valid is False:
        status = "FAIL"
    elif item.warnings:
        status = "WARNING"
    elif item.source_format in ("CF_UNICODETEXT", "CF_TEXT") and item.markdown == item.source_text:
        status = "PASS"
    else:
        status = "WARNING"
    return {
        "status": status,
        "missing_tokens": missing,
        "table_cells": expected_cells,
        "missing_cells": missing_cells,
        "table_cell_order_valid": cell_order_valid,
        "out_of_order_cells": out_of_order_cells,
        "images": len(item.image_assets),
        "missing_image_references": image_missing,
    }


def build_report(
    document_name: str,
    items: list[PasteItem],
    *,
    section_files: list[str] | None = None,
    cancel_event: Event | None = None,
) -> tuple[str, str]:
    results = []
    for item in items:
        check_cancelled(cancel_event)
        results.append((item, validate_item(item, cancel_event=cancel_event)))
    statuses = [str(result["status"]) for _, result in results]
    overall = "FAIL" if "FAIL" in statuses else "WARNING" if "WARNING" in statuses else "PASS"
    local_now = datetime.now().astimezone()
    now = local_now.strftime("%Y-%m-%d %H:%M:%S %Z").rstrip()
    lines = [
        f"# Conversion report — {document_name}",
        "",
        f"- Generated: {now}",
        f"- Overall validation: **{overall}**",
        f"- Paste items: {len(items)}",
        "",
        "> Validation covers only the clipboard payloads received by this program. It does not compare against the full source document.",
        "",
        "## Items",
        "",
    ]
    if section_files is not None:
        section_summary = [f"- Section files: {len(section_files)}"]
        section_summary.extend(f"  - `sections/{filename}`" for filename in section_files[:30])
        if len(section_files) > 30:
            section_summary.append(f"  - … {len(section_files) - 30} more files")
        lines[5:5] = section_summary
    for index, (item, result) in enumerate(results, 1):
        lines.extend((
            f"### {index}. {item.title}",
            "",
            f"- Validation: **{result['status']}**",
            f"- Source format: {item.source_format}",
            f"- Text characters: {len(item.source_text)}",
            f"- Tables / cells: {len(item.table_rows)} / {result['table_cells']}",
            f"- Images / missing references: {result['images']} / {len(result['missing_image_references'])}",
        ))
        table_shapes = item.stats.get("table_shapes", [])
        if table_shapes:
            lines.append("- Table sizes (rows × columns): " + ", ".join(
                f"{shape['rows']} × {shape['columns']}" for shape in table_shapes
            ))
        if result["table_cell_order_valid"] is not None:
            order_status = "PRESERVED" if result["table_cell_order_valid"] else "CHANGED"
            lines.append(f"- Table cell sequence: **{order_status}**")
        if result["missing_tokens"]:
            lines.append("- Missing technical tokens: " + ", ".join(f"`{token}`" for token in result["missing_tokens"][:30]))
        if result["missing_cells"]:
            lines.append("- Missing table cells: " + ", ".join(f"`{cell}`" for cell in result["missing_cells"][:20]))
        if result["out_of_order_cells"]:
            lines.append("- Out-of-order or repeated table cells: " + ", ".join(f"`{cell}`" for cell in result["out_of_order_cells"][:20]))
        if item.warnings:
            lines.append("- Warnings:")
            lines.extend(f"  - {warning}" for warning in item.warnings)
        if item.formats:
            lines.append("- Clipboard formats:")
            lines.extend(f"  - `{fmt.name}` ({fmt.size if fmt.size is not None else 'unknown'} bytes; {'readable' if fmt.readable else 'not read'})" for fmt in item.formats)
        lines.append("")
    lines.extend((
        "## Validation scope",
        "",
        "- Technical token counts, table cell values and (for simple tables) cell order, and image references are checked against the captured clipboard-derived model and Markdown output.",
        "- PASS means all checks implemented for that item passed; it is not a claim of full-document equivalence.",
        "- WARNING means the input contained structures the current parser cannot fully verify or represent.",
        "- FAIL means this program found a missing token, table cell, or image reference in its output.",
    ))
    return overall, "\n".join(lines) + "\n"
