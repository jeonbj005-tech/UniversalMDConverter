"""Human-readable clipboard format diagnostics."""

from __future__ import annotations

from core.document_model import ClipboardSnapshot


def describe_snapshot(snapshot: ClipboardSnapshot) -> str:
    if not snapshot.formats:
        return "No clipboard formats were found."
    lines = ["Format name | ID | Size | Readable"]
    for item in snapshot.formats:
        size = f"{item.size:,} bytes" if item.size is not None else "n/a"
        readable = "yes" if item.readable else "no"
        suffix = f" ({item.reason})" if item.reason else ""
        lines.append(f"{item.name} | {item.format_id} | {size} | {readable}{suffix}")
    if snapshot.warnings:
        lines.extend(("", "Warnings:", *(f"- {warning}" for warning in snapshot.warnings)))
    return "\n".join(lines)
