"""Select the richest supported representation of a clipboard snapshot."""

from __future__ import annotations

from core.document_model import ClipboardSnapshot

_SPREADSHEET_GRID_FORMATS = {"biff12", "biff8", "biff5", "xml spreadsheet", "csv"}


def has_spreadsheet_grid(snapshot: ClipboardSnapshot) -> bool:
    """Identify Excel cell-range clipboard payloads by their registered formats."""
    return any(item.name.casefold() in _SPREADSHEET_GRID_FORMATS for item in snapshot.formats)


def detect_primary(snapshot: ClipboardSnapshot) -> tuple[str, str | bytes | None]:
    html = snapshot.get("HTML Format")
    if html:
        return "HTML Format", html
    rtf = snapshot.get("Rich Text Format")
    if rtf:
        return "Rich Text Format", rtf
    unicode_text = snapshot.get("CF_UNICODETEXT")
    if unicode_text:
        return "CF_UNICODETEXT", unicode_text
    ansi_text = snapshot.get("CF_TEXT")
    if ansi_text:
        return "CF_TEXT", ansi_text
    return "", None


def available_image_payloads(snapshot: ClipboardSnapshot) -> list[tuple[str, bytes]]:
    result: list[tuple[str, bytes]] = []
    for name in ("PNG", "CF_BITMAP", "CF_DIBV5", "CF_DIB"):
        payload = snapshot.get(name)
        if payload:
            result.append((name, payload))
    return result
