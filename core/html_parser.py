"""A small, tolerant HTML-to-Markdown converter built on HTMLParser."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from threading import Event

from core.cancellation import check_cancelled
from core.document_model import ImageAsset
from core.image_extractor import ImageStore, decode_data_url, read_local_image_reference, safe_image_alt
from core.table_converter import markdown_table

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_ALLOWED_HTML = {"a", "b", "blockquote", "br", "caption", "code", "del", "div", "em", "i", "img", "li", "ol", "p", "pre", "s", "span", "strong", "sub", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul"}
_SAFE_ATTRS = {"alt", "colspan", "rowspan", "scope", "headers", "width", "height", "align", "valign", "title"}
_SAFE_CSS = {"background-color", "color", "text-align", "vertical-align", "border", "border-color", "font-weight", "font-style", "width", "height"}


@dataclass(slots=True)
class HtmlNode:
    tag: str
    attrs: dict[str, str]
    children: list[HtmlNode | str] = field(default_factory=list)


class _TreeParser(HTMLParser):
    def __init__(self, cancel_event: Event | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.cancel_event = cancel_event
        self.root = HtmlNode("root", {})
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        check_cancelled(self.cancel_event)
        node = HtmlNode(tag.casefold(), {key.casefold(): value or "" for key, value in attrs})
        self.stack[-1].children.append(node)
        if tag.casefold() not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        check_cancelled(self.cancel_event)
        self.stack[-1].children.append(HtmlNode(tag.casefold(), {key.casefold(): value or "" for key, value in attrs}))

    def handle_endtag(self, tag: str) -> None:
        check_cancelled(self.cancel_event)
        wanted = tag.casefold()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == wanted:
                del self.stack[index:]
                break

    def handle_data(self, data: str) -> None:
        check_cancelled(self.cancel_event)
        if data:
            self.stack[-1].children.append(data)


def _plain(node: HtmlNode, cancel_event: Event | None = None) -> str:
    check_cancelled(cancel_event)
    if node.tag == "br":
        return "\n"
    if node.tag == "img":
        return node.attrs.get("alt", "")
    parts = []
    for child in node.children:
        check_cancelled(cancel_event)
        parts.append(child if isinstance(child, str) else _plain(child, cancel_event))
    return "".join(parts)


def _heading_level(node: HtmlNode) -> int | None:
    if re.fullmatch(r"h[1-6]", node.tag):
        return int(node.tag[1])
    if node.tag not in ("p", "div"):
        return None
    classes = " ".join((node.attrs.get("class", ""), node.attrs.get("style", "")))
    match = re.search(r"(?:MsoHeading\s*([1-6])|mso-outline-level\s*:\s*([1-6]))", classes, re.I)
    return int(match.group(1) or match.group(2)) if match else None


def _rows(table: HtmlNode, cancel_event: Event | None = None) -> list[list[HtmlNode]]:
    result: list[list[HtmlNode]] = []

    def visit(node: HtmlNode) -> None:
        check_cancelled(cancel_event)
        for child in node.children:
            check_cancelled(cancel_event)
            if not isinstance(child, HtmlNode):
                continue
            if child.tag == "table":
                continue
            if child.tag == "tr":
                result.append([cell for cell in child.children if isinstance(cell, HtmlNode) and cell.tag in ("td", "th")])
            else:
                visit(child)

    visit(table)
    return result


def _wrap_orphan_table_rows(node: HtmlNode, *, inside_table: bool = False) -> None:
    """Turn bare Office CF_HTML row fragments into a table node."""
    children = node.children
    normalized: list[HtmlNode | str] = []
    index = 0
    while index < len(children):
        child = children[index]
        if (not inside_table and isinstance(child, HtmlNode)
                and child.tag in {"col", "colgroup", "tr"}):
            group: list[HtmlNode | str] = []
            has_row = False
            while index < len(children):
                candidate = children[index]
                if isinstance(candidate, str) and not candidate.strip():
                    group.append(candidate)
                    index += 1
                    continue
                if isinstance(candidate, HtmlNode) and candidate.tag in {"col", "colgroup", "tr"}:
                    group.append(candidate)
                    has_row = has_row or candidate.tag == "tr"
                    index += 1
                    continue
                break
            if has_row:
                table = HtmlNode("table", {}, group)
                _wrap_orphan_table_rows(table, inside_table=True)
                normalized.append(table)
            else:
                normalized.extend(group)
            continue

        if isinstance(child, HtmlNode):
            _wrap_orphan_table_rows(child, inside_table=inside_table or child.tag == "table")
        normalized.append(child)
        index += 1
    node.children = normalized


def _contains_nested_table(node: HtmlNode, cancel_event: Event | None = None) -> bool:
    for child in node.children:
        check_cancelled(cancel_event)
        if isinstance(child, HtmlNode) and (child.tag == "table" or _contains_nested_table(child, cancel_event)):
            return True
    return False


def _has_table_color(node: HtmlNode, cancel_event: Event | None = None) -> bool:
    check_cancelled(cancel_event)
    style = node.attrs.get("style", "")
    if re.search(r"(?:^|;)\s*(?:background-color|color)\s*:", style, re.I):
        return True
    return any(_has_table_color(child, cancel_event) for child in node.children if isinstance(child, HtmlNode))


def _safe_style(style: str) -> str:
    declarations = []
    for declaration in style.split(";"):
        if ":" not in declaration:
            continue
        name, value = declaration.split(":", 1)
        name, value = name.strip().casefold(), value.strip()
        if name not in _SAFE_CSS or not value or re.search(r"url\s*\(|expression\s*\(|[<>\\]", value, re.I):
            continue
        declarations.append(f"{name}: {value}")
    return "; ".join(declarations)


def _safe_link(value: str) -> bool:
    value = value.strip()
    scheme = re.match(r"^([a-z][a-z0-9+.-]*):", value, re.I)
    return not scheme or scheme.group(1).casefold() in {"http", "https", "mailto", "tel", "file"}


class HtmlConverter:
    def __init__(self, image_store: ImageStore, *, first_row_is_header: bool = False,
                 cancel_event: Event | None = None) -> None:
        self.image_store = image_store
        self.first_row_is_header = first_row_is_header
        self.cancel_event = cancel_event
        self.warnings: list[str] = []
        self.tables: list[list[list[str]]] = []
        self.images_used: dict[str, ImageAsset] = {}

    def convert(self, html: str) -> tuple[str, str, list[list[list[str]]], list[ImageAsset], list[str]]:
        check_cancelled(self.cancel_event)
        parser = _TreeParser(self.cancel_event)
        parser.feed(html)
        parser.close()
        _wrap_orphan_table_rows(parser.root)
        source_parts = []
        for node in parser.root.children:
            check_cancelled(self.cancel_event)
            source_parts.append(_plain(node, self.cancel_event) if isinstance(node, HtmlNode) else node)
        source_text = "".join(source_parts)
        markdown = self._render_children(parser.root)
        markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()
        return markdown, source_text, self.tables, list(self.images_used.values()), self.warnings

    def _render_children(self, node: HtmlNode) -> str:
        parts = []
        for child in node.children:
            check_cancelled(self.cancel_event)
            parts.append(self._render(child) if isinstance(child, HtmlNode) else child)
        return "".join(parts)

    def _render(self, node: HtmlNode) -> str:
        check_cancelled(self.cancel_event)
        tag = node.tag
        if tag in ("script", "style"):
            content = _plain(node, self.cancel_event).strip("\n")
            language = "html" if tag == "script" else "css"
            code = f"<{tag}>\n{content}\n</{tag}>"
            fence = "```"
            while fence in code:
                fence += "`"
            self.warnings.append(f"A {tag} block was preserved as code and was not executed.")
            return f"\n\n{fence}{language}\n{code}\n{fence}\n\n"
        if tag in ("head", "title", "meta", "link"):
            return ""
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") or _heading_level(node):
            level = _heading_level(node) or int(tag[1])
            return f"\n\n{'#' * level} {self._render_children(node).strip()}\n\n"
        if tag in ("p", "div", "section", "article"):
            content = self._render_children(node).strip()
            return f"\n\n{content}\n\n" if content else ""
        if tag == "br":
            return "  \n"
        if tag == "hr":
            return "\n\n---\n\n"
        if tag in ("strong", "b"):
            return f"**{self._render_children(node)}**"
        if tag in ("em", "i"):
            return f"*{self._render_children(node)}*"
        if tag in ("del", "s", "strike"):
            return f"~~{self._render_children(node)}~~"
        if tag == "code" and not any(isinstance(child, HtmlNode) and child.tag == "pre" for child in node.children):
            content = self._render_children(node).replace("`", "\\`")
            return f"`{content}`"
        if tag == "pre":
            content = _plain(node, self.cancel_event).strip("\n")
            fence = "```"
            while fence in content:
                fence += "`"
            return f"\n\n{fence}\n{content}\n{fence}\n\n"
        if tag in ("ul", "ol"):
            return "\n\n" + self._render_list(node, 0) + "\n"
        if tag == "li":
            return self._render_children(node)
        if tag == "blockquote":
            content = self._render_children(node).strip()
            return "\n\n" + "\n".join("> " + line for line in content.splitlines()) + "\n\n"
        if tag == "a":
            content = self._render_children(node)
            href = node.attrs.get("href", "").strip()
            if href and _safe_link(href):
                return f"[{content}]({href.replace(')', '%29')})"
            if href:
                self.warnings.append("An unsafe link scheme was removed from copied HTML.")
            return content
        if tag == "img":
            return self._render_image(node)
        if tag == "table":
            return self._render_table(node)
        if tag in ("u", "sub", "sup"):
            return f"<{tag}>{self._render_children(node)}</{tag}>"
        return self._render_children(node)

    def _render_list(self, node: HtmlNode, depth: int) -> str:
        ordered = node.tag == "ol"
        try:
            start = int(node.attrs.get("start", "1"))
        except ValueError:
            start = 1
        index = start
        lines: list[str] = []
        for child in node.children:
            check_cancelled(self.cancel_event)
            if not isinstance(child, HtmlNode) or child.tag != "li":
                continue
            nested = [part for part in child.children if isinstance(part, HtmlNode) and part.tag in ("ul", "ol")]
            text_parts = [part for part in child.children if part not in nested]
            content = "".join(self._render(part) if isinstance(part, HtmlNode) else part for part in text_parts).strip()
            marker = f"{index}." if ordered else "-"
            lines.append("  " * depth + marker + " " + content)
            if ordered:
                index += 1
            for nested_list in nested:
                lines.extend(self._render_list(nested_list, depth + 1).splitlines())
        return "\n".join(lines)

    def _render_image(self, node: HtmlNode) -> str:
        check_cancelled(self.cancel_event)
        src = node.attrs.get("src", "")
        alt = safe_image_alt(node.attrs.get("alt", ""))
        inline = decode_data_url(src)
        if inline:
            asset = self.image_store.add(*inline)
            if asset:
                self.images_used[asset.sha256] = asset
                return f"![{alt}](images/{asset.filename})"
            self.warnings.append("An inline image could not be decoded and was not written.")
            return alt
        if src.casefold().startswith(("http://", "https://")):
            self.warnings.append("An external image URL was retained as a reference and was not downloaded.")
            return f"![{alt}]({src})" if alt else f"[Image]({src})"
        if src.casefold().startswith("file:"):
            local = read_local_image_reference(src)
            if local:
                asset = self.image_store.add(*local)
                if asset:
                    self.images_used[asset.sha256] = asset
                    return f"![{alt}](images/{asset.filename})"
                self.warnings.append("A local image file was found but could not be decoded; it was not copied.")
            else:
                self.warnings.append(
                    "A local image reference was unavailable, outside the temporary directory, or too large; it was not copied."
                )
            return f"![{alt}]({src})" if alt else "[Local image]"
        if src:
            self.warnings.append("An image with an unsupported source was not copied.")
        return alt

    def _render_table(self, table: HtmlNode) -> str:
        source_rows = _rows(table, self.cancel_event)
        rows = []
        for row in source_rows:
            check_cancelled(self.cancel_event)
            rows.append([_plain(cell, self.cancel_event) for cell in row])
        self.tables.append(rows)
        flattened_cells = []
        multi_header_rows = 0
        for row in source_rows:
            check_cancelled(self.cancel_event)
            flattened_cells.extend(row)
            if row and all(cell.tag == "th" for cell in row):
                multi_header_rows += 1
        complex_table = (
            _contains_nested_table(table, self.cancel_event)
            or _has_table_color(table, self.cancel_event)
            or multi_header_rows > 1
            or any(cell.attrs.get("rowspan", "1") not in ("", "1") or cell.attrs.get("colspan", "1") not in ("", "1") for cell in flattened_cells)
            or any(any(isinstance(child, HtmlNode) and child.tag in {"p", "div", "ul", "ol", "li", "table", "img"}
                       for child in _walk(cell, self.cancel_event)) for cell in flattened_cells)
        )
        semantic_header = bool(source_rows and source_rows[0] and all(cell.tag == "th" for cell in source_rows[0]))
        has_header = semantic_header or (self.first_row_is_header and bool(rows))
        if rows and has_header and not complex_table:
            return "\n\n" + markdown_table(rows, first_row_is_header=True, cancel_event=self.cancel_event) + "\n\n"
        if rows and not has_header and not complex_table:
            # Without a semantic header, keep the original first row as data.
            return "\n\n" + markdown_table(rows, first_row_is_header=False, cancel_event=self.cancel_event) + "\n\n"
        if not rows:
            self.warnings.append("An HTML table was empty or had unsupported row structure.")
            return "\n\n" + self._serialize_node(table) + "\n\n"
        self.warnings.append("A merged, nested, or multi-level table was retained as HTML.")
        return "\n\n" + self._serialize_node(table) + "\n\n"

    def _serialize_node(self, node: HtmlNode) -> str:
        check_cancelled(self.cancel_event)
        tag = node.tag
        if tag not in _ALLOWED_HTML:
            return "".join(self._serialize_node(child) if isinstance(child, HtmlNode) else escape(child, quote=False) for child in node.children)
        attributes: list[str] = []
        if tag == "img":
            replacement = self._render_image(node)
            match = re.match(r"!\[(.*?)\]\(images/([^\)]+)\)", replacement)
            if match:
                attributes.extend((f'src="images/{escape(match.group(2), quote=True)}"', f'alt="{escape(match.group(1), quote=True)}"'))
            elif node.attrs.get("src", "").casefold().startswith(("http://", "https://", "file:")):
                attributes.append(f'src="{escape(node.attrs["src"], quote=True)}"')
            else:
                return escape(replacement, quote=False)
        for key in _SAFE_ATTRS:
            if any(attribute.startswith(f'{key}="') for attribute in attributes):
                continue
            value = node.attrs.get(key, "")
            if value:
                attributes.append(f'{key}="{escape(value, quote=True)}"')
        style = _safe_style(node.attrs.get("style", ""))
        if style:
            attributes.append(f'style="{escape(style, quote=True)}"')
        raw_style = node.attrs.get("style", "")
        if raw_style and style.replace(" ", "") != raw_style.strip().replace(" ", ""):
            self.warnings.append("Unsupported or unsafe CSS declarations were omitted from an HTML table.")
        if tag == "a":
            href = node.attrs.get("href", "")
            if href and _safe_link(href):
                attributes.append(f'href="{escape(href, quote=True)}"')
        if tag in _VOID:
            return f"<{tag}{(' ' + ' '.join(attributes)) if attributes else ''}>"
        content = "".join(self._serialize_node(child) if isinstance(child, HtmlNode) else escape(child, quote=False) for child in node.children)
        return f"<{tag}{(' ' + ' '.join(attributes)) if attributes else ''}>{content}</{tag}>"


def _walk(node: HtmlNode, cancel_event: Event | None = None):
    for child in node.children:
        check_cancelled(cancel_event)
        if isinstance(child, HtmlNode):
            yield child
            yield from _walk(child, cancel_event)


def convert_html(html: str, image_store: ImageStore, *, first_row_is_header: bool = False,
                 cancel_event: Event | None = None):
    converter = HtmlConverter(image_store, first_row_is_header=first_row_is_header, cancel_event=cancel_event)
    return converter.convert(html)
