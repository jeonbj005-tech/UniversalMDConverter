from __future__ import annotations

import io
import struct
import unittest

from core.document_model import ClipboardFormat, ClipboardSnapshot
from core.image_extractor import ImageStore
from core.table_converter import markdown_table
from core.rtf_parser import rtf_to_text


class RtfAndTableTests(unittest.TestCase):
    def test_rtf_escaped_braces_and_hex_bytes(self) -> None:
        value, _ = rtf_to_text(r"{\rtf1 A \{literal\} \'e9}")
        self.assertEqual(value, "A {literal} é")

    def test_rtf_surrogate_pair_becomes_utf8_safe_character(self) -> None:
        value, _ = rtf_to_text(r"{\rtf1 \u-10179?\u-8704?}")
        self.assertEqual(value, "😀")

    def test_rtf_destination_groups_do_not_leak_text(self) -> None:
        value, _ = rtf_to_text(r"{\rtf1 Visible{\*\unknown hidden} text}")
        self.assertEqual(value, "Visible text")

    def test_rtf_binary_payload_braces_are_skipped_by_byte_count(self) -> None:
        value, _ = rtf_to_text(r"{\rtf1 Before\bin3 {}xAfter}")
        self.assertEqual(value, "BeforeAfter")

    def test_rtf_hidden_text_is_omitted(self) -> None:
        value, _ = rtf_to_text(r"{\rtf1 visible \v hidden\v0 visible}")
        self.assertEqual(value, "visible visible")

    def test_rtf_invalid_unicode_escape_is_replaced_with_warning(self) -> None:
        value, warnings = rtf_to_text(r"{\rtf1 \u99999999? tail}")
        self.assertEqual(value, "\uFFFD tail")
        self.assertTrue(any("invalid Unicode escape" in warning for warning in warnings))

    def test_rtf_str_input_can_contain_literal_unicode(self) -> None:
        value, _ = rtf_to_text(r"{\rtf1 한글}")
        self.assertEqual(value, "한글")

    def test_rtf_multibyte_hex_escapes_use_the_selected_codepage(self) -> None:
        japanese, _ = rtf_to_text(r"{\rtf1\ansi\ansicpg932 \'82\'a0}")
        korean, _ = rtf_to_text(r"{\rtf1\ansi\ansicpg949 \'b0\'a1}")
        self.assertEqual(japanese, "あ")
        self.assertEqual(korean, "가")

    def test_markdown_grid_preserves_header_cells(self) -> None:
        value = markdown_table([["ID", "Description"], ["REQ-1", "a|b\nline"]], first_row_is_header=True)
        self.assertIn("| REQ-1 | a\\|b<br>line |", value)

    def test_dib_is_decoded_when_optional_pillow_is_available(self) -> None:
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is optional")
        output = io.BytesIO()
        Image.new("RGB", (2, 2), (20, 40, 60)).save(output, format="BMP")
        dib = output.getvalue()[14:]
        asset = ImageStore().add(dib, dib=True)
        self.assertIsNotNone(asset)
        self.assertEqual(asset.mime_type, "image/png")
        self.assertTrue(asset.data.startswith(b"\x89PNG"))

    def test_oversized_dib_is_rejected_before_image_decode(self) -> None:
        dib = bytearray(40)
        struct.pack_into("<IiiHHIIiiII", dib, 0, 40, 5001, 5000, 1, 24, 0, 0, 0, 0, 0, 0)
        self.assertIsNone(ImageStore().add(bytes(dib), dib=True))

    def test_diagnostic_format_names_and_bytes(self) -> None:
        from core.clipboard_diagnostics import describe_snapshot
        snapshot = ClipboardSnapshot(formats=[ClipboardFormat(13, "CF_UNICODETEXT", 42, True)])
        text = describe_snapshot(snapshot)
        self.assertIn("CF_UNICODETEXT | 13 | 42 bytes | yes", text)


if __name__ == "__main__":
    unittest.main()
