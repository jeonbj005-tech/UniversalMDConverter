from __future__ import annotations

import base64
from pathlib import Path
import tempfile
import unittest

from core.clipboard_reader import decode_cf_unicode_text, extract_cf_html_fragment
from core.document_model import ClipboardFormat, ClipboardSnapshot
from core.image_extractor import ImageStore
from core.markdown_writer import assemble_markdown, convert_snapshot, create_paste_item
from core.validation_engine import build_report, validate_item
from utils.file_manager import save_project


def make_cf_html(fragment: str) -> bytes:
    header_template = (
        "Version:1.0\r\n"
        "StartHTML:{start_html:08d}\r\n"
        "EndHTML:{end_html:08d}\r\n"
        "StartFragment:{start_fragment:08d}\r\n"
        "EndFragment:{end_fragment:08d}\r\n"
    )
    before = b"<html><body><!--StartFragment-->"
    after = b"<!--EndFragment--></body></html>"
    fragment_bytes = fragment.encode("utf-8")
    provisional_header = header_template.format(start_html=0, end_html=0, start_fragment=0, end_fragment=0).encode("ascii")
    start_html = len(provisional_header)
    start_fragment = start_html + len(before)
    end_fragment = start_fragment + len(fragment_bytes)
    end_html = end_fragment + len(after)
    header = header_template.format(start_html=start_html, end_html=end_html,
                                    start_fragment=start_fragment, end_fragment=end_fragment).encode("ascii")
    return header + before + fragment_bytes + after


class ClipboardFormatTests(unittest.TestCase):
    def test_cf_html_offsets_are_byte_offsets_for_multibyte_text(self) -> None:
        expected = "<p>요구사항 SYS-001: 0xA0</p>"
        extracted, warning = extract_cf_html_fragment(make_cf_html(expected))
        self.assertEqual(extracted, expected)
        self.assertIsNone(warning)

    def test_cf_html_falls_back_to_fragment_markers(self) -> None:
        raw = b"Version:1.0\r\nStartFragment:99999999\r\nEndFragment:99999999\r\n<!--StartFragment--><p>OK</p><!--EndFragment-->"
        extracted, warning = extract_cf_html_fragment(raw)
        self.assertEqual(extracted, "<p>OK</p>")
        self.assertIn("markers", warning or "")

    def test_empty_html_clipboard_falls_back_to_rtf_before_plain_text(self) -> None:
        rtf = r"{\rtf1\ansi RTF fallback 0xA1}"
        plain = "Plain fallback 0xB2"
        snapshot = ClipboardSnapshot(payloads={
            "HTML Format": make_cf_html(""),
            "Rich Text Format": rtf.encode("ascii"),
            "CF_UNICODETEXT": plain.encode("utf-16-le") + b"\0\0",
        })
        output = convert_snapshot(snapshot)
        self.assertEqual(output.source_format, "Rich Text Format")
        self.assertIn("RTF fallback 0xA1", output.markdown)
        self.assertNotIn("Plain fallback", output.markdown)
        self.assertTrue(any("HTML clipboard payload was empty" in warning for warning in output.warnings))

    def test_empty_html_clipboard_falls_back_to_unicode_text(self) -> None:
        plain = "Plain fallback 0012"
        snapshot = ClipboardSnapshot(payloads={
            "HTML Format": make_cf_html(""),
            "CF_UNICODETEXT": plain.encode("utf-16-le") + b"\0\0",
        })
        output = convert_snapshot(snapshot)
        self.assertEqual(output.source_format, "CF_UNICODETEXT")
        self.assertEqual(output.markdown, plain)

    def test_unicode_clipboard_decoding(self) -> None:
        self.assertEqual(decode_cf_unicode_text("한글 · English · Русский\x00ignored".encode("utf-16-le")), "한글 · English · Русский")

    def test_html_headings_links_and_semantic_header_table(self) -> None:
        html = """<html><body><p class='MsoHeading2'>3. 인터페이스</p><p><b>REQ-3</b> <a href='https://example.test/a'>링크</a></p>
        <table><thead><tr><th>ID</th><th>주기</th></tr></thead><tbody><tr><td>MSG-01</td><td>10 ms</td></tr></tbody></table></body></html>"""
        snapshot = ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)})
        output = convert_snapshot(snapshot)
        self.assertIn("## 3. 인터페이스", output.markdown)
        self.assertIn("**REQ-3**", output.markdown)
        self.assertIn("| ID | 주기 |", output.markdown)
        self.assertEqual(len(output.table_rows), 1)
        self.assertEqual(output.table_rows[0][1], ["MSG-01", "10 ms"])

    def test_html_table_without_header_is_not_given_one(self) -> None:
        html = "<table><tr><td>001</td><td>0xAB</td></tr><tr><td></td><td>2.50</td></tr></table>"
        output = convert_snapshot(ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)}))
        self.assertIn("<table>", output.markdown)
        self.assertIn("<td>001</td>", output.markdown)
        self.assertIn("<td></td>", output.markdown)
        self.assertNotIn("| --- |", output.markdown)

    def test_excel_header_choice_applies_to_html_clipboard_tables(self) -> None:
        html = "<table><tr><td>ID</td><td>Period</td></tr><tr><td>MSG-1</td><td>10 ms</td></tr></table>"
        snapshot = ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)})
        output = convert_snapshot(snapshot, category="Excel", first_row_is_header=True)
        self.assertIn("| ID | Period |", output.markdown)
        self.assertIn("| MSG-1 | 10 ms |", output.markdown)

    def test_excel_clipboard_orphan_rows_become_table_without_preview_images(self) -> None:
        html = """<col width="69" span="2"><tr><td>ID</td><td>Value</td></tr>
        <tr><td>0012</td><td>0xA5</td></tr><tr><td>REQ-EXCEL-001</td><td>3.25</td></tr>"""
        preview = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pWQAAAAASUVORK5CYII=")
        snapshot = ClipboardSnapshot(
            formats=[
                ClipboardFormat(0, "HTML Format", 0, True),
                ClipboardFormat(49155, "Biff8", None, False),
                ClipboardFormat(2, "CF_BITMAP", len(preview), True),
            ],
            payloads={"HTML Format": make_cf_html(html), "CF_BITMAP": preview},
        )
        output = convert_snapshot(snapshot, category="Excel", first_row_is_header=True)
        self.assertIn("| ID | Value |", output.markdown)
        self.assertIn("| 0012 | 0xA5 |", output.markdown)
        self.assertIn("| REQ-EXCEL-001 | 3.25 |", output.markdown)
        self.assertEqual(output.table_rows, [[
            ["ID", "Value"], ["0012", "0xA5"], ["REQ-EXCEL-001", "3.25"],
        ]])
        self.assertEqual(output.image_assets, [])
        self.assertNotIn("![Pasted image", output.markdown)

    def test_merged_table_stays_html_and_keeps_span(self) -> None:
        html = "<table><tr><th rowspan='2'>Group</th><th>Value</th></tr><tr><td>10</td></tr></table>"
        output = convert_snapshot(ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)}))
        self.assertIn('rowspan="2"', output.markdown)
        self.assertIn("retained as HTML", " ".join(output.warnings))

    def test_table_color_survives_as_safe_html_style(self) -> None:
        html = '<table><tr><td style="background-color:#f00; color:#fff; background-image:url(https://evil.test/x)">Status</td></tr></table>'
        output = convert_snapshot(ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)}))
        self.assertIn("background-color: #f00", output.markdown)
        self.assertIn("color: #fff", output.markdown)
        self.assertNotIn("background-image", output.markdown)
        self.assertNotIn("evil.test", output.markdown)

    def test_script_content_is_fenced_and_never_executed(self) -> None:
        html = "<p>before</p><script>alert(1)</script><p>after</p>"
        output = convert_snapshot(ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)}))
        self.assertIn("```html", output.markdown)
        self.assertIn("alert(1)", output.markdown)
        self.assertTrue(any("was not executed" in warning for warning in output.warnings))

    def test_inline_image_is_saved_once_and_referenced(self) -> None:
        pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pWQAAAAASUVORK5CYII="
        html = f'<p>Figure 1</p><img alt="plot" src="data:image/png;base64,{pixel}">'
        snapshot = ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)})
        store = ImageStore()
        output = convert_snapshot(snapshot, image_store=store)
        self.assertEqual(len(output.image_assets), 1)
        self.assertIn("![plot](images/figure_0001_", output.markdown)
        self.assertEqual(store.add(base64.b64decode(pixel), "image/png"), output.image_assets[0])

    def test_local_temp_image_is_copied_to_project_and_referenced(self) -> None:
        pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pWQAAAAASUVORK5CYII=")
        with tempfile.TemporaryDirectory() as source_directory:
            source = Path(source_directory) / "diagram with spaces.png"
            source.write_bytes(pixel)
            html = f'<table><tr><td rowspan="2"><img alt="diagram" src="{source.as_uri()}"></td><td>REQ-01</td></tr><tr><td>OK</td></tr></table>'
            output = convert_snapshot(ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)}))

            self.assertEqual(len(output.image_assets), 1)
            asset = output.image_assets[0]
            self.assertIn(f'<img src="images/{asset.filename}" alt="diagram">', output.markdown)
            self.assertNotIn(source.as_uri(), output.markdown)

            with tempfile.TemporaryDirectory() as destination:
                folder = save_project(destination, "Design", output.markdown, "# Report\n", output.image_assets)
                self.assertEqual((folder / "images" / asset.filename).read_bytes(), pixel)
                self.assertIn(f'<img src="images/{asset.filename}" alt="diagram">',
                              (folder / "Design.md").read_text(encoding="utf-8"))

    def test_local_image_outside_temp_is_not_read(self) -> None:
        pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pWQAAAAASUVORK5CYII=")
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as source_directory:
            source = Path(source_directory) / "private.png"
            source.write_bytes(pixel)
            output = convert_snapshot(ClipboardSnapshot(payloads={
                "HTML Format": make_cf_html(f'<p><img alt="diagram" src="{source.as_uri()}"></p>'),
            }))

        self.assertEqual(output.image_assets, [])
        self.assertIn(source.as_uri(), output.markdown)
        self.assertTrue(any("outside the temporary directory" in warning for warning in output.warnings))

    def test_converted_cf_bitmap_png_is_saved_and_deduplicated(self) -> None:
        pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pWQAAAAASUVORK5CYII=")
        snapshot = ClipboardSnapshot(payloads={"CF_BITMAP": pixel, "PNG": pixel})
        output = convert_snapshot(snapshot)
        self.assertEqual(len(output.image_assets), 1)
        self.assertTrue(output.image_assets[0].filename.endswith(".png"))
        self.assertEqual(output.markdown.count("![Pasted image"), 1)

    def test_prior_item_images_do_not_leak_into_later_paste(self) -> None:
        pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pWQAAAAASUVORK5CYII=")
        store = ImageStore()
        convert_snapshot(ClipboardSnapshot(payloads={"PNG": pixel}), image_store=store)
        text = "Next item"
        output = convert_snapshot(ClipboardSnapshot(payloads={"CF_UNICODETEXT": text.encode("utf-16-le") + b"\0\0"}), image_store=store)
        self.assertEqual(output.image_assets, [])
        self.assertNotIn("images/figure_", output.markdown)

    def test_external_image_is_not_downloaded(self) -> None:
        html = '<img alt="diagram" src="https://example.test/diagram.png">'
        output = convert_snapshot(ClipboardSnapshot(payloads={"HTML Format": make_cf_html(html)}))
        self.assertEqual(output.image_assets, [])
        self.assertIn("not downloaded", " ".join(output.warnings))
        self.assertIn("https://example.test/diagram.png", output.markdown)

    def test_rtf_fallback_extracts_unicode_paragraphs_and_skips_font_table(self) -> None:
        rtf = r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}Hello\tab 001\par \u54620?\u44544? \emdash end}"
        output = convert_snapshot(ClipboardSnapshot(payloads={"Rich Text Format": rtf.encode("ascii")}))
        self.assertIn("Hello\t001", output.markdown)
        self.assertIn("한글 —end", output.markdown)
        self.assertTrue(any("RTF fallback" in warning for warning in output.warnings))

    def test_tsv_keeps_leading_zeroes_blank_cells_and_rows(self) -> None:
        payload = "0012\t0xAB\t2.50\t\r\nA\t\tB\r\n\r\n".encode("utf-16-le") + b"\0\0"
        snapshot = ClipboardSnapshot(payloads={"CF_UNICODETEXT": payload})
        output = convert_snapshot(snapshot, category="Excel")
        self.assertEqual(output.table_rows[0], [["0012", "0xAB", "2.50", ""], ["A", "", "B"], [""]])
        self.assertIn("<td>0012</td>", output.markdown)
        self.assertIn("<td>0xAB</td>", output.markdown)
        self.assertIn("No header row was inferred", " ".join(output.warnings))

    def test_validation_detects_reordered_cells(self) -> None:
        text = "A\tB"
        payload = text.encode("utf-16-le") + b"\0\0"
        output = convert_snapshot(ClipboardSnapshot(payloads={"CF_UNICODETEXT": payload}), category="Excel")
        item = create_paste_item(output, title="Sheet 1", category="Excel")
        result = validate_item(item)
        self.assertTrue(result["table_cell_order_valid"])

        item.markdown = "<table><tbody><tr><td>B</td><td>A</td></tr></tbody></table>"
        result = validate_item(item)
        self.assertFalse(result["table_cell_order_valid"])
        self.assertEqual(result["status"], "FAIL")

    def test_explicit_header_choice_uses_markdown_grid(self) -> None:
        text = "ID\tPeriod\r\nMSG-1\t10 ms\r\n"
        payload = text.encode("utf-16-le") + b"\0\0"
        output = convert_snapshot(ClipboardSnapshot(payloads={"CF_UNICODETEXT": payload}), category="Excel", first_row_is_header=True)
        self.assertIn("| ID | Period |", output.markdown)
        self.assertIn("| MSG-1 | 10 ms |", output.markdown)

    def test_unformatted_text_is_not_rewritten(self) -> None:
        text = "1.1 절 번호\n00A1  1.250 ms\n"
        output = convert_snapshot(ClipboardSnapshot(payloads={"CF_UNICODETEXT": text.encode("utf-16-le") + b"\0\0"}))
        self.assertEqual(output.markdown, text)
        item = create_paste_item(output, title="Paste 1", category="Word")
        self.assertEqual(validate_item(item)["status"], "PASS")

    def test_report_limits_its_claim_to_clipboard_payload(self) -> None:
        text = "REQ-01: 10 ms"
        output = convert_snapshot(ClipboardSnapshot(payloads={"CF_UNICODETEXT": text.encode("utf-16-le") + b"\0\0"}))
        item = create_paste_item(output, title="Paste 1", category="Auto")
        status, report = build_report("Spec", [item])
        self.assertEqual(status, "PASS")
        self.assertIn("does not compare against the full source document", report)


if __name__ == "__main__":
    unittest.main()
