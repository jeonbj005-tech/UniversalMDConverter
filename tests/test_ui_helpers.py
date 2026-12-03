from __future__ import annotations

import unittest
from io import BytesIO

from core.document_model import PasteItem
from ui.main_window import MainWindow
from ui.image_preview import make_thumbnail
from ui.markdown_preview import format_table_preview, html_table_rows, markdown_table_row


class UiHelperTests(unittest.TestCase):
    def test_markdown_table_preview_unescapes_pipe_without_losing_cells(self) -> None:
        self.assertEqual(markdown_table_row("| ID | A\\|B |  |"), ["ID", "A|B", ""])

    def test_html_table_preview_extracts_cells_without_rendering_html(self) -> None:
        rows = html_table_rows('<table><tr><th>ID</th><td>001<br>second</td></tr></table>')
        self.assertEqual(rows, [["ID", "001\nsecond"]])

    def test_table_preview_escapes_controls_and_limits_large_grids(self) -> None:
        rendered = format_table_preview([[ ["A|B", "line\nsecond", "x\ty"] ]], max_rows=1)
        self.assertIn(r"A\|B | line\nsecond | x\ty", rendered)
        limited = format_table_preview([[ [str(row), "x"] for row in range(3) ]], max_rows=2)
        self.assertIn("… 나머지 1행 생략", limited)

    def test_svg_is_not_opened_as_an_image_preview(self) -> None:
        image, warning = make_thumbnail(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
        self.assertIsNone(image)
        self.assertIn("SVG", warning)

    def test_raster_thumbnail_is_bounded_when_pillow_is_available(self) -> None:
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is optional")
        buffer = BytesIO()
        Image.new("RGB", (200, 100), color="red").save(buffer, format="PNG")
        thumbnail, warning = make_thumbnail(buffer.getvalue(), max_size=(50, 50))
        self.assertIsNone(warning)
        self.assertLessEqual(max(thumbnail.size), 50)

    def test_append_combines_paste_content_and_grid_dimensions(self) -> None:
        original = PasteItem("a", "시트 1", "Excel", "Clipboard TSV", "첫 범위", "첫 범위", [[ ["1", "2"] ]], stats={"rows": 1, "columns": 2})
        addition = PasteItem("b", "시트 1", "Excel", "Clipboard TSV", "둘째 범위", "둘째 범위", [[ ["3"] ], [ ["4"] ]], stats={"rows": 2, "columns": 1})
        MainWindow._append_item(original, addition)
        self.assertEqual(original.markdown, "첫 범위\n\n둘째 범위")
        self.assertEqual(original.source_text, "첫 범위\n둘째 범위")
        self.assertEqual(original.stats["rows"], 3)
        self.assertEqual(original.stats["columns"], 2)
        self.assertEqual(len(original.table_rows), 3)


if __name__ == "__main__":
    unittest.main()
