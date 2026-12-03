"""Loss-aware table serialization helpers."""

from __future__ import annotations

from html import escape
from threading import Event

from core.cancellation import check_cancelled


def markdown_table(rows: list[list[str]], *, first_row_is_header: bool, cancel_event: Event | None = None) -> str:
    """Serialize a grid without altering text values or inventing headers."""
    if not rows:
        return ""
    width = max((len(row) for row in rows), default=0)
    if not width:
        return ""
    padded = []
    for row in rows:
        check_cancelled(cancel_event)
        padded.append(row + [""] * (width - len(row)))
    if not first_row_is_header:
        return html_table(padded, cancel_event=cancel_event)
    header = padded[0]
    body = padded[1:]
    lines = ["| " + " | ".join(_cell(value) for value in header) + " |",
             "| " + " | ".join("---" for _ in header) + " |"]
    for row in body:
        check_cancelled(cancel_event)
        lines.append("| " + " | ".join(_cell(value) for value in row) + " |")
    return "\n".join(lines)


def _cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def html_table(rows: list[list[str]], *, cancel_event: Event | None = None) -> str:
    lines = ["<table>", "<tbody>"]
    for row in rows:
        check_cancelled(cancel_event)
        lines.append("<tr>")
        for value in row:
            check_cancelled(cancel_event)
            body = "<br>".join(escape(part, quote=False) for part in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
            lines.append(f"<td>{body}</td>")
        lines.append("</tr>")
    lines.extend(("</tbody>", "</table>"))
    return "\n".join(lines)
