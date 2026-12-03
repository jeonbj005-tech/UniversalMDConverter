from __future__ import annotations

from threading import Event
import unittest

from core.cancellation import OperationCancelled
from core.document_model import PasteItem
from core.excel_parser import tsv_to_markdown
from core.html_parser import convert_html
from core.image_extractor import ImageStore
from core.markdown_writer import assemble_markdown
from core.rtf_parser import rtf_to_text
from core.section_splitter import split_markdown_sections


class CancellationTests(unittest.TestCase):
    def test_tsv_parser_stops_when_cancelled(self) -> None:
        cancel = Event()
        cancel.set()
        with self.assertRaises(OperationCancelled):
            tsv_to_markdown("A\tB\n1\t2", cancel_event=cancel)

    def test_html_parser_stops_when_cancelled(self) -> None:
        cancel = Event()
        cancel.set()
        with self.assertRaises(OperationCancelled):
            convert_html("<p>large input</p>", ImageStore(), cancel_event=cancel)

    def test_html_script_rendering_keeps_checking_cancellation(self) -> None:
        class CancelAfterChecks:
            def __init__(self) -> None:
                self.calls = 0

            def is_set(self) -> bool:
                self.calls += 1
                return self.calls >= 10

        with self.assertRaises(OperationCancelled):
            convert_html("<script>large script</script>", ImageStore(), cancel_event=CancelAfterChecks())

    def test_rtf_parser_stops_when_cancelled(self) -> None:
        cancel = Event()
        cancel.set()
        with self.assertRaises(OperationCancelled):
            rtf_to_text(r"{\rtf1 text}", cancel_event=cancel)

    def test_document_assembly_stops_when_cancelled(self) -> None:
        cancel = Event()
        cancel.set()
        item = PasteItem("id", "Page 1", "PDF", "CF_UNICODETEXT", "Text", "Text")
        with self.assertRaises(OperationCancelled):
            assemble_markdown("Doc", [item], cancel_event=cancel)

    def test_section_chunking_stops_during_a_large_paragraph(self) -> None:
        class CancelAfterChecks:
            def __init__(self) -> None:
                self.calls = 0

            def is_set(self) -> bool:
                self.calls += 1
                return self.calls >= 4

        with self.assertRaises(OperationCancelled):
            split_markdown_sections("# Spec\n" + ("long prose " * 200), max_chars=128,
                                    cancel_event=CancelAfterChecks())


if __name__ == "__main__":
    unittest.main()
