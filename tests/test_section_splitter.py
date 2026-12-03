from __future__ import annotations

import unittest

from core.document_model import PasteItem
from core.section_splitter import split_markdown_sections
from utils.file_manager import build_section_documents


class SectionSplitterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.markdown = (
            "# Overview\nIntro text.\n\n"
            "## API\nREQ-01\n\n"
            "### Fields\n0xAB\n\n"
            "```md\n## This is code, not a heading\n```\n"
        )

    def test_heading_split_keeps_hierarchy_and_ignores_fenced_headings(self) -> None:
        chunks = split_markdown_sections(self.markdown)
        self.assertEqual([chunk.heading_path for chunk in chunks], [
            ["Overview"], ["Overview", "API"], ["Overview", "API", "Fields"],
        ])
        self.assertEqual(len(chunks), 3)
        self.assertEqual("".join(chunk.markdown for chunk in chunks), self.markdown)
        self.assertIn("REQ-01", chunks[1].markdown)
        self.assertIn("0xAB", chunks[2].markdown)
        self.assertIn("This is code, not a heading", chunks[2].markdown)

    def test_heading_section_files_include_rag_metadata_and_relative_images(self) -> None:
        item = PasteItem("id", "Sheet 1", "Excel", "HTML Format",
                         self.markdown + "![plot](images/figure.png)", "source")
        documents = build_section_documents([item], mode="Markdown 제목", document_name="EICD")
        self.assertEqual(len(documents), 3)
        filename, first = documents[0]
        self.assertTrue(filename.startswith("001_Sheet 1_Overview"))
        self.assertIn('document: "EICD"', first)
        self.assertIn('source_item: "Sheet 1"', first)
        self.assertIn("heading_path:", first)
        self.assertIn("](../images/figure.png)", documents[-1][1])

    def test_target_size_splits_prose_and_keeps_markdown_structures_intact(self) -> None:
        markdown = (
            "# Overview\n\n"
            + ("A technical explanation with REQ-001 and 0xA0. " * 12)
            + "\n\n- First requirement\n\n- Second requirement\n\n"
            + "\n\n| ID | Value |\n| --- | --- |\n| MSG-1 | 0012 |\n\n"
            + "```text\n0x00AF\nsecond line\n```\n"
        )
        chunks = split_markdown_sections(markdown, max_chars=80)
        self.assertGreater(len(chunks), 2)
        self.assertEqual("".join(chunk.markdown for chunk in chunks), markdown)
        self.assertTrue(all(chunk.heading_path == ["Overview"] for chunk in chunks))
        self.assertTrue(any("| MSG-1 | 0012 |" in chunk.markdown for chunk in chunks))
        self.assertTrue(any("```text\n0x00AF\nsecond line\n```" in chunk.markdown for chunk in chunks))
        list_chunks = [chunk.markdown for chunk in chunks if "- First requirement" in chunk.markdown]
        self.assertEqual(len(list_chunks), 1)
        self.assertIn("- Second requirement", list_chunks[0])
        self.assertTrue(all(len(chunk.markdown) <= 80 or "```text" in chunk.markdown or "| ID |" in chunk.markdown
                            or "- First requirement" in chunk.markdown for chunk in chunks))

    def test_chunk_size_is_applied_to_section_files(self) -> None:
        item = PasteItem("id", "Spec", "Word", "HTML Format", "# One\n\n" + ("plain text token " * 20), "source")
        documents = build_section_documents([item], mode="Markdown 제목", max_chars=40, document_name="SRS")
        self.assertGreater(len(documents), 1)
        self.assertTrue(all('heading_path:' in content for _, content in documents))

    def test_invalid_chunk_size_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-negative"):
            split_markdown_sections(self.markdown, max_chars=-1)

    def test_nested_html_table_is_not_split(self) -> None:
        table = (
            "# Interface\n\n<table>\n<tr><td>outer</td><td><table>\n"
            "<tr><td>nested value that remains together</td></tr>\n</table></td></tr>\n</table>\n"
        )
        chunks = split_markdown_sections(table, max_chars=30)
        self.assertEqual("".join(chunk.markdown for chunk in chunks), table)
        table_chunks = [chunk.markdown for chunk in chunks if "<table>" in chunk.markdown]
        self.assertEqual(len(table_chunks), 1)
        self.assertIn("</table></td></tr>\n</table>", table_chunks[0])


if __name__ == "__main__":
    unittest.main()
