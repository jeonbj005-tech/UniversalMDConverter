"""Split Markdown by ATX headings without splitting fenced code contents."""

from __future__ import annotations

from dataclasses import dataclass
import re
from threading import Event

from core.cancellation import check_cancelled

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_LIST_OR_QUOTE = re.compile(r"^\s*(?:[-+*]\s+|\d+[.)]\s+|>\s*)")
_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")


@dataclass(slots=True)
class MarkdownSection:
    title: str
    heading_path: list[str]
    markdown: str


def _split_oversized_text(text: str, max_chars: int, cancel_event: Event | None) -> list[str]:
    """Split plain prose near whitespace while preserving every source character."""
    parts: list[str] = []
    start = 0
    while len(text) - start > max_chars:
        check_cancelled(cancel_event)
        limit = start + max_chars
        preferred = text.rfind("\n", start + max_chars // 2, limit)
        if preferred < 0:
            preferred = text.rfind(" ", start + max_chars // 2, limit)
        if preferred >= 0:
            end = preferred + 1
        else:
            end = limit
        parts.append(text[start:end])
        start = end
    if start < len(text):
        parts.append(text[start:])
    return parts


def _section_units(text: str, cancel_event: Event | None) -> list[tuple[str, bool]]:
    """Return (text, atomic) blocks; code and table structures stay intact."""
    units: list[tuple[str, bool]] = []
    paragraph: list[str] = []
    lines = text.splitlines(keepends=True)

    def flush_paragraph() -> None:
        if paragraph:
            units.append(("".join(paragraph), False))
            paragraph.clear()

    index = 0
    while index < len(lines):
        check_cancelled(cancel_event)
        line = lines[index]
        stripped = line.rstrip("\r\n")
        fence = _FENCE.match(stripped)
        if fence:
            flush_paragraph()
            marker = fence.group(1)[0]
            fence_length = len(fence.group(1))
            block = [line]
            index += 1
            if not re.match(rf"^\s*{re.escape(marker)}{{{fence_length},}}\s*$", stripped):
                while index < len(lines):
                    check_cancelled(cancel_event)
                    block_line = lines[index]
                    block.append(block_line)
                    closing = block_line.rstrip("\r\n")
                    index += 1
                    if re.match(rf"^\s*{re.escape(marker)}{{{fence_length},}}\s*$", closing):
                        break
            units.append(("".join(block), True))
            continue

        if re.search(r"<table\b", stripped, re.IGNORECASE):
            flush_paragraph()
            block = [line]
            table_depth = len(re.findall(r"<table\b", line, re.IGNORECASE))
            table_depth -= len(re.findall(r"</table\s*>", line, re.IGNORECASE))
            index += 1
            while table_depth > 0 and index < len(lines):
                check_cancelled(cancel_event)
                table_line = lines[index]
                block.append(table_line)
                table_depth += len(re.findall(r"<table\b", table_line, re.IGNORECASE))
                table_depth -= len(re.findall(r"</table\s*>", table_line, re.IGNORECASE))
                index += 1
            units.append(("".join(block), True))
            continue

        if _TABLE_ROW.match(stripped):
            flush_paragraph()
            block = [line]
            index += 1
            while index < len(lines) and _TABLE_ROW.match(lines[index].rstrip("\r\n")):
                check_cancelled(cancel_event)
                block.append(lines[index])
                index += 1
            units.append(("".join(block), True))
            continue

        if _HEADING.match(stripped) or _LIST_OR_QUOTE.match(stripped):
            flush_paragraph()
            block = [line]
            index += 1
            if _LIST_OR_QUOTE.match(stripped):
                while index < len(lines):
                    check_cancelled(cancel_event)
                    following = lines[index]
                    following_text = following.rstrip("\r\n")
                    if not following_text.strip():
                        block.append(following)
                        index += 1
                        if index < len(lines) and _LIST_OR_QUOTE.match(lines[index].rstrip("\r\n")):
                            continue
                        break
                    if _LIST_OR_QUOTE.match(following_text) or following_text.startswith(("  ", "\t")):
                        block.append(following)
                        index += 1
                        continue
                    break
            units.append(("".join(block), True))
            continue

        paragraph.append(line)
        index += 1
        if not stripped.strip():
            flush_paragraph()

    flush_paragraph()
    return units


def _split_section_content(text: str, max_chars: int, cancel_event: Event | None) -> list[str]:
    units = _section_units(text, cancel_event)
    chunks: list[str] = []
    current = ""
    for unit, atomic in units:
        check_cancelled(cancel_event)
        fragments = [unit] if atomic or len(unit) <= max_chars else _split_oversized_text(unit, max_chars, cancel_event)
        for fragment in fragments:
            if current and len(current) + len(fragment) > max_chars:
                chunks.append(current)
                current = ""
            if len(fragment) > max_chars:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(fragment)
            else:
                current += fragment
    if current:
        chunks.append(current)
    return chunks or [text]


def split_markdown_sections(
    markdown: str,
    *,
    max_chars: int = 0,
    cancel_event: Event | None = None,
) -> list[MarkdownSection]:
    """Split at headings and optionally size plain-text chunks without damaging code or tables."""
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 0:
        raise ValueError("The maximum section size must be a non-negative integer.")
    sections: list[MarkdownSection] = []
    heading_path: list[str] = []
    current_path: list[str] = []
    current_title = ""
    current_lines: list[str] = []
    active_fence: tuple[str, int] | None = None

    def flush() -> None:
        nonlocal current_lines
        body = "".join(current_lines)
        if body.strip():
            sections.append(MarkdownSection(current_title or "내용", current_path.copy(), body))
        current_lines = []

    for line in markdown.splitlines(keepends=True):
        check_cancelled(cancel_event)
        stripped = line.rstrip("\r\n")
        fence_match = _FENCE.match(stripped)
        if active_fence:
            current_lines.append(line)
            marker, length = active_fence
            if re.match(rf"^\s*{re.escape(marker)}{{{length},}}\s*$", stripped):
                active_fence = None
            continue
        if fence_match:
            active_fence = (fence_match.group(1)[0], len(fence_match.group(1)))
            current_lines.append(line)
            continue

        heading_match = _HEADING.match(stripped)
        if not heading_match:
            current_lines.append(line)
            continue
        flush()
        level = len(heading_match.group(1))
        title = heading_match.group(2).strip()
        heading_path = heading_path[:level - 1]
        heading_path.append(title)
        current_path = heading_path.copy()
        current_title = title
        current_lines.append(line)
    flush()
    if max_chars == 0:
        return sections

    sized: list[MarkdownSection] = []
    for section in sections:
        check_cancelled(cancel_event)
        chunks = _split_section_content(section.markdown, max_chars, cancel_event)
        for index, chunk in enumerate(chunks, 1):
            title = section.title if len(chunks) == 1 else f"{section.title} · {index}"
            sized.append(MarkdownSection(title, section.heading_path.copy(), chunk))
    return sized
