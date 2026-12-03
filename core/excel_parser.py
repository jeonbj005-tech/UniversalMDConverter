"""Parser for the tab-delimited text exposed by copied spreadsheet ranges."""

from __future__ import annotations

import io
from threading import Event

from core.cancellation import check_cancelled
from core.table_converter import markdown_table


def parse_tsv(text: str, *, cancel_event: Event | None = None) -> list[list[str]]:
    check_cancelled(cancel_event)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if normalized.endswith("\n"):
        normalized = normalized[:-1]
    if not normalized:
        return []
    rows: list[list[str]] = []
    for line in io.StringIO(normalized):
        check_cancelled(cancel_event)
        rows.append(line.removesuffix("\n").split("\t"))
    # str.split("\n") preserves a final empty row after the one clipboard
    # terminator that parse_tsv intentionally removes.
    if normalized.endswith("\n"):
        rows.append([""])
    return rows


def looks_like_tsv(text: str) -> bool:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")
    rows = normalized.split("\n") if normalized else []
    return bool(rows and any("\t" in row for row in rows))


def tsv_to_markdown(
    text: str,
    *,
    first_row_is_header: bool = False,
    cancel_event: Event | None = None,
) -> tuple[str, list[list[str]]]:
    rows = parse_tsv(text, cancel_event=cancel_event)
    markdown = markdown_table(rows, first_row_is_header=first_row_is_header, cancel_event=cancel_event)
    return markdown, rows
