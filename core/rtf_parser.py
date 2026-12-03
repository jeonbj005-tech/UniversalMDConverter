"""Conservative RTF text extraction used only when richer HTML is absent."""

from __future__ import annotations

import codecs
import re
from threading import Event

from core.cancellation import check_cancelled

_TOKEN = re.compile(r"\\'([0-9a-fA-F]{2})|\\([A-Za-z]+)(-?\d+)? ?|\\([{}\\~_*\-])|([{}])|([^\\{}]+)", re.S)
_DESTINATIONS = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer",
    "headerl", "headerr", "footerl", "footerr", "filetbl", "listtable", "listoverridetable",
    "generator", "xmlnstbl", "datastore", "themedata", "colorschememapping", "fldinst",
}
_SYMBOLS = {"~": "\u00a0", "_": "\u2011", "-": "\u00ad", "\\": "\\", "{": "{", "}": "}"}
_SPECIAL_WORDS = {
    "emdash": "\u2014", "endash": "\u2013", "bullet": "\u2022", "lquote": "\u2018",
    "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d", "enspace": "\u2002",
    "emspace": "\u2003", "qmspace": "\u2005",
}


def rtf_to_text(raw: bytes | str, *, cancel_event: Event | None = None) -> tuple[str, list[str]]:
    check_cancelled(cancel_event)
    source = raw.decode("latin-1") if isinstance(raw, bytes) else raw
    text = source
    stack: list[dict[str, object]] = [{"skip": False, "hidden": False, "uc": 1, "codepage": 1252}]
    output: list[str] = []
    skip_fallback = 0
    saw_formatting = False
    invalid_unicode = False
    unsupported_destinations: set[str] = set()

    def state() -> dict[str, object]:
        return stack[-1]

    def append(value: str) -> None:
        nonlocal skip_fallback
        if skip_fallback:
            ignored = min(skip_fallback, len(value))
            skip_fallback -= ignored
            value = value[ignored:]
            if not value:
                return
        if not bool(state()["skip"]) and not bool(state()["hidden"]):
            output.append(value)

    position = 0
    match_index = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            # Ignore malformed standalone characters such as a trailing slash.
            position += 1
            continue
        position = match.end()
        match_index += 1
        if match_index % 256 == 0:
            check_cancelled(cancel_event)
        hex_escape, word, number, symbol, brace, plain = match.groups()
        if brace == "{":
            inherited = dict(state())
            stack.append(inherited)
            continue
        if brace == "}":
            if len(stack) > 1:
                stack.pop()
            continue
        if plain is not None:
            if not bool(state()["skip"]):
                codec = f"cp{state()['codepage']}"
                try:
                    decoded = plain.encode("latin-1").decode(codec, errors="replace")
                except LookupError:
                    decoded = plain
                except UnicodeEncodeError:
                    # Some producers pass decoded RTF as str and leave literal
                    # non-ANSI Unicode characters in the body.
                    decoded = plain
                append(decoded)
            continue
        if symbol is not None:
            if symbol == "*":
                state()["skip"] = True
            else:
                append(_SYMBOLS.get(symbol, symbol))
            continue
        if hex_escape is not None:
            if not bool(state()["skip"]):
                escaped_bytes = bytearray((int(hex_escape, 16),))
                # A multibyte character may be emitted as adjacent \'hh
                # escapes. Decode the run as one byte sequence for CP949,
                # CP932, UTF-8, and other multibyte code pages.
                while position < len(text):
                    next_match = _TOKEN.match(text, position)
                    if next_match is None or next_match.group(1) is None:
                        break
                    escaped_bytes.append(int(next_match.group(1), 16))
                    position = next_match.end()
                    match_index += 1
                    if match_index % 256 == 0:
                        check_cancelled(cancel_event)
                try:
                    append(bytes(escaped_bytes).decode(f"cp{state()['codepage']}", errors="replace"))
                except LookupError:
                    append(bytes(escaped_bytes).decode("cp1252", errors="replace"))
            continue
        if not word:
            continue
        control = word.casefold()
        argument = int(number) if number else None
        if control in _DESTINATIONS:
            state()["skip"] = True
            unsupported_destinations.add(control)
            continue
        if control == "uc" and argument is not None:
            state()["uc"] = max(0, min(argument, 8))
        elif control in ("ansicpg", "cpg") and argument is not None:
            try:
                codecs.lookup(f"cp{argument}")
                state()["codepage"] = argument
            except LookupError:
                pass
        elif control == "u" and argument is not None:
            value = argument if argument >= 0 else argument + 65536
            if not 0 <= value <= 0xFFFF:
                value = 0xFFFD
                invalid_unicode = True
            append(chr(value))
            skip_fallback = int(state()["uc"])
        elif control in ("par", "row"):
            append("\n")
        elif control == "line":
            append("\n")
        elif control == "tab":
            append("\t")
        elif control in ("cell",):
            append("\t")
        elif control in ("page",):
            append("\n\n")
        elif control in _SPECIAL_WORDS:
            append(_SPECIAL_WORDS[control])
        elif control == "v":
            state()["hidden"] = argument != 0
            saw_formatting = True
        elif control in ("b", "i", "ul", "ulnone", "strike", "caps"):
            saw_formatting = True
        elif control in ("plain", "pard", "sect", "nestcell", "nestrow"):
            if control in ("nestcell", "nestrow"):
                append("\t" if control == "nestcell" else "\n")
        elif control == "bin" and argument is not None:
            # The binary payload may contain braces and backslashes, so it must
            # be skipped by byte count before tokenizing any of its contents.
            position = min(len(text), position + max(0, argument))

    extracted = "".join(output).replace("\r", "")
    extracted = extracted.encode("utf-16-le", errors="surrogatepass").decode("utf-16-le", errors="replace")
    extracted = re.sub(r"\n{3,}", "\n\n", extracted).strip("\n")
    warnings = ["RTF fallback preserves extracted text only; formatting, images, fields, and complex tables may be absent."]
    if unsupported_destinations:
        warnings.append("RTF contained non-text destinations that were skipped: " + ", ".join(sorted(unsupported_destinations)) + ".")
    if saw_formatting:
        warnings.append("RTF inline font formatting was not represented in Markdown.")
    if invalid_unicode:
        warnings.append("RTF contained an invalid Unicode escape; a replacement character was used.")
    return extracted, warnings
