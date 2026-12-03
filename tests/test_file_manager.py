from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.document_model import ImageAsset, PasteItem
from utils.file_manager import _atomic_write, build_section_documents, safe_filename, save_project


class FileManagerTests(unittest.TestCase):
    def test_windows_name_sanitization_and_device_names(self) -> None:
        self.assertEqual(safe_filename('A:B/C?* "test".'), "A_B_C__ _test_")
        self.assertEqual(safe_filename("CON"), "_CON")
        self.assertEqual(safe_filename("CON.txt"), "_CON.txt")
        self.assertEqual(safe_filename("CONIN$.txt"), "_CONIN$.txt")
        self.assertEqual(safe_filename("COM1.report"), "_COM1.report")
        self.assertEqual(safe_filename("   "), "Document")

    def test_project_files_are_utf8_and_overwrite_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            asset = ImageAsset("figure_0001_abcd.png", b"png bytes", "image/png", "abcd")
            folder = save_project(temporary, "Spec", "# 사양\n", "# Report\n", [asset])
            self.assertEqual((folder / "Spec.md").read_bytes(), "# 사양\n".encode("utf-8"))
            self.assertEqual((folder / "conversion_report.md").read_text("utf-8"), "# Report\n")
            self.assertTrue((folder / "images").is_dir())
            self.assertEqual((folder / "images" / asset.filename).read_bytes(), asset.data)
            with self.assertRaises(FileExistsError):
                save_project(temporary, "Spec", "# New\n", "# New report\n", [], overwrite=False)
            save_project(temporary, "Spec", "# New\n", "# New report\n", [], overwrite=True)
            self.assertEqual((folder / "Spec.md").read_text("utf-8"), "# New\n")

    def test_project_always_creates_images_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = save_project(temporary, "Text only", "# Text\n", "# Report\n", [])
            self.assertTrue((folder / "images").is_dir())

    def test_atomic_replace_failure_preserves_existing_file_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "result.md"
            target.write_bytes(b"original")
            with patch("utils.file_manager.os.replace", side_effect=OSError("simulated replace failure")):
                with self.assertRaisesRegex(OSError, "simulated replace failure"):
                    _atomic_write(target, b"replacement")
            self.assertEqual(target.read_bytes(), b"original")
            self.assertEqual(list(Path(temporary).glob(".result.md.*.tmp")), [])

    def test_sections_have_safe_names_and_relative_image_paths(self) -> None:
        item = PasteItem("id", "Sheet: A/B", "Excel", "HTML Format",
                         '![plot](images/figure.png)\n<img src="images/figure.png">', "source")
        sections = build_section_documents([item])
        self.assertEqual(len(sections), 1)
        filename, markdown = sections[0]
        self.assertTrue(filename.startswith("001_Sheet_ A_B"))
        self.assertNotIn("/", filename)
        self.assertIn('source_item: "Sheet: A/B"', markdown)
        self.assertIn('source_category: "Excel"', markdown)
        self.assertIn('source_format: "HTML Format"', markdown)
        self.assertIn("heading_path: []", markdown)
        self.assertIn("](../images/figure.png)", markdown)
        self.assertIn('src="../images/figure.png"', markdown)

    def test_section_save_replaces_only_previously_managed_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = save_project(temporary, "Spec", "# Spec\n", "# Report\n", [],
                                  section_documents=[("001_old.md", "# Old\n")])
            sections = folder / "sections"
            (sections / "manual.md").write_text("# Keep\n", encoding="utf-8")
            save_project(temporary, "Spec", "# Spec v2\n", "# Report v2\n", [], overwrite=True,
                         section_documents=[("001_new.md", "# New\n")])
            self.assertFalse((sections / "001_old.md").exists())
            self.assertTrue((sections / "001_new.md").exists())
            self.assertEqual((sections / "manual.md").read_text("utf-8"), "# Keep\n")

            save_project(temporary, "Spec", "# Spec v3\n", "# Report v3\n", [], overwrite=True,
                         section_documents=[])
            self.assertFalse((sections / "001_new.md").exists())
            self.assertTrue((sections / "manual.md").exists())

    def test_case_only_section_rename_does_not_delete_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = save_project(temporary, "Spec", "# Spec\n", "# Report\n", [],
                                  section_documents=[("Case.md", "# Old\n")])
            save_project(temporary, "Spec", "# Spec v2\n", "# Report v2\n", [], overwrite=True,
                         section_documents=[("case.md", "# New\n")])
            sections = folder / "sections"
            md_files = [path for path in sections.iterdir() if path.suffix.casefold() == ".md"]
            self.assertEqual(len(md_files), 1)
            self.assertEqual(md_files[0].read_text("utf-8"), "# New\n")

    def test_invalid_image_names_are_rejected_before_any_project_write(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            assets = [
                ImageAsset("valid.png", b"png", "image/png", "one"),
                ImageAsset("../escape.png", b"bad", "image/png", "two"),
            ]
            with self.assertRaises(ValueError):
                save_project(temporary, "Spec", "# Spec\n", "# Report\n", assets)
            self.assertFalse((Path(temporary) / "Spec").exists())

    def test_windows_case_insensitive_duplicate_asset_names_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            assets = [
                ImageAsset("figure.png", b"one", "image/png", "one"),
                ImageAsset("FIGURE.PNG", b"two", "image/png", "two"),
            ]
            with self.assertRaisesRegex(ValueError, "Duplicate image"):
                save_project(temporary, "Spec", "# Spec\n", "# Report\n", assets)
            self.assertFalse((Path(temporary) / "Spec").exists())

    def test_case_insensitive_duplicate_section_names_are_rejected_before_write(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "Duplicate section"):
                save_project(temporary, "Spec", "# Spec\n", "# Report\n", [],
                             section_documents=[("A.md", "# A\n"), ("a.MD", "# a\n")])
            self.assertFalse((Path(temporary) / "Spec").exists())


if __name__ == "__main__":
    unittest.main()
