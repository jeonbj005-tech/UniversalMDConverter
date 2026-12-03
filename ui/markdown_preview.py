"""Safe, local Tk text preview for the Markdown features this app emits."""

from __future__ import annotations

from html import unescape
from html.parser import HTMLParser
import re
import tkinter as tk


def format_table_preview(tables: list[list[list[str]]], *, max_rows: int = 200,
                         max_columns: int = 50, max_cell_chars: int = 120) -> str:
    """Format captured table models as a bounded, inert text preview."""
    if not tables:
        return "선택 항목에 표 데이터가 없습니다."
    blocks: list[str] = []
    for table_index, rows in enumerate(tables, 1):
        width = max((len(row) for row in rows), default=0)
        blocks.append(f"표 {table_index} — {len(rows):,}행 × {width:,}열")
        for row in rows[:max_rows]:
            values = []
            for cell in row[:max_columns]:
                value = cell.replace("\r\n", "\n").replace("\r", "\n")
                value = value.replace("\t", "\\t").replace("\n", "\\n").replace("|", "\\|")
                if len(value) > max_cell_chars:
                    value = value[:max_cell_chars] + "…"
                values.append(value)
            if width > max_columns:
                values.append(f"… ({width - max_columns:,}열 생략)")
            blocks.append(" | ".join(values))
        if len(rows) > max_rows:
            blocks.append(f"… 나머지 {len(rows) - max_rows:,}행 생략")
    return "\n\n".join(blocks)


class _TableTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append("\n")
        elif tag == "img" and self._cell is not None:
            self._cell.append(dict(attrs).get("alt", "[Image]"))

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            if self._row is not None:
                self._row.append("".join(self._cell))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None


def html_table_rows(source: str) -> list[list[str]]:
    """Read table text for display; HTML is never inserted into a browser."""
    parser = _TableTextParser()
    parser.feed(source)
    parser.close()
    return parser.rows


def markdown_table_row(source: str) -> list[str]:
    line = source.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells: list[str] = []
    buffer: list[str] = []
    escaped = False
    for char in line:
        if escaped:
            buffer.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append("".join(buffer).strip())
            buffer.clear()
        else:
            buffer.append(char)
    if escaped:
        buffer.append("\\")
    cells.append("".join(buffer).strip())
    return cells


_INLINE = re.compile(r"(!\[[^\]]*\]\([^)]*\)|\[[^\]]+\]\([^)]*\)|\*\*.+?\*\*|~~.+?~~|`[^`]+`|(?<!\*)\*[^*]+\*(?!\*))")


def _insert_inline(widget: tk.Text, text: str) -> None:
    # HTML in ordinary Markdown paragraphs is displayed as text content, never rendered.
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    cursor = 0
    for match in _INLINE.finditer(text):
        if match.start() > cursor:
            widget.insert("end", unescape(text[cursor:match.start()]))
        token = match.group(0)
        if token.startswith("!["):
            image = re.match(r"!\[([^\]]*)\]\(([^)]*)\)", token)
            alt, path = image.groups() if image else ("Image", "")
            shown = f"[이미지: {alt}]" + (f" ({path})" if path else "")
            widget.insert("end", shown, "image")
        elif token.startswith("["):
            link = re.match(r"\[([^\]]+)\]\(([^)]*)\)", token)
            label, href = link.groups() if link else (token, "")
            widget.insert("end", label, "link")
            if href:
                widget.insert("end", f" ({href})", "link")
        elif token.startswith("**"):
            widget.insert("end", token[2:-2], "strong")
        elif token.startswith("~~"):
            widget.insert("end", token[2:-2], "strike")
        elif token.startswith("`"):
            widget.insert("end", token[1:-1], "code")
        else:
            widget.insert("end", token[1:-1], "emphasis")
        cursor = match.end()
    if cursor < len(text):
        widget.insert("end", unescape(text[cursor:]))


def _is_table_separator(row: list[str]) -> bool:
    return bool(row) and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in row)


def render_markdown_preview(widget: tk.Text, markdown: str) -> None:
    """Render headings, inline emphasis, lists, code, and tables as inert Tk text."""
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.tag_configure("h1", font=("Segoe UI", 20, "bold"), spacing1=8, spacing3=8)
    widget.tag_configure("h2", font=("Segoe UI", 17, "bold"), spacing1=7, spacing3=6)
    widget.tag_configure("h3", font=("Segoe UI", 14, "bold"), spacing1=6, spacing3=4)
    widget.tag_configure("h4", font=("Segoe UI", 12, "bold"), spacing1=5, spacing3=3)
    widget.tag_configure("strong", font=("Segoe UI", 10, "bold"))
    widget.tag_configure("emphasis", font=("Segoe UI", 10, "italic"))
    widget.tag_configure("strike", overstrike=True)
    widget.tag_configure("code", font=("Consolas", 10), background="#f0f2f5", foreground="#7a294a")
    widget.tag_configure("codeblock", font=("Consolas", 10), background="#f0f2f5", lmargin1=12, lmargin2=12, spacing1=4, spacing3=6)
    widget.tag_configure("quote", foreground="#52657a", lmargin1=18, lmargin2=18)
    widget.tag_configure("link", foreground="#1769aa", underline=True)
    widget.tag_configure("image", foreground="#6b4c9a")
    widget.tag_configure("table", font=("Consolas", 10), lmargin1=4)

    lines = markdown.splitlines()
    index = 0
    in_code = False
    fence = "````````````````````````````````````````````````````````````````````````"
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~~"):
            marker = stripped[:3] if stripped.startswith("```") else stripped[:4]
            if not in_code:
                fence, in_code = marker, True
                index += 1
                continue
            if stripped.startswith(fence):
                in_code = False
                widget.insert("end", "\n")
                index += 1
                continue
        if in_code:
            widget.insert("end", line + "\n", "codeblock")
            index += 1
            continue

        if stripped.casefold().startswith("<table"):
            table_lines = [line]
            index += 1
            while index < len(lines):
                table_lines.append(lines[index])
                if "</table>" in lines[index].casefold():
                    index += 1
                    break
                index += 1
            rows = html_table_rows("\n".join(table_lines))
            for row in rows:
                widget.insert("end", "  │  ".join(cell.replace("\n", " / ") for cell in row) + "\n", "table")
            widget.insert("end", "\n")
            continue

        if stripped.startswith("|") and index + 1 < len(lines) and lines[index + 1].strip().startswith("|"):
            rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                row = markdown_table_row(lines[index])
                if not _is_table_separator(row):
                    rows.append(row)
                index += 1
            for row_index, row in enumerate(rows):
                widget.insert("end", "  │  ".join(row) + "\n", ("table", "strong") if row_index == 0 else "table")
            widget.insert("end", "\n")
            continue

        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.*)$", line)
        if heading:
            level = min(len(heading.group(1)), 4)
            _insert_inline(widget, heading.group(2))
            widget.insert("end", "\n\n", f"h{level}")
            index += 1
            continue
        if not stripped:
            widget.insert("end", "\n")
            index += 1
            continue
        if re.fullmatch(r"\s{0,3}([-*_]\s*){3,}", line):
            widget.insert("end", "────────────────────────────────────────\n\n", "quote")
            index += 1
            continue
        quote = re.match(r"^\s*>\s?(.*)$", line)
        if quote:
            _insert_inline(widget, quote.group(1))
            widget.insert("end", "\n", "quote")
            index += 1
            continue
        bullet = re.match(r"^(\s*)([-+*]|\d+[.)])\s+(.*)$", line)
        if bullet:
            depth = len(bullet.group(1)) // 2
            widget.insert("end", "  " * depth + ("• " if bullet.group(2) in "-*+" else bullet.group(2) + " "))
            _insert_inline(widget, bullet.group(3))
            widget.insert("end", "\n")
            index += 1
            continue
        _insert_inline(widget, line)
        widget.insert("end", "\n")
        index += 1
    widget.configure(state="disabled")
