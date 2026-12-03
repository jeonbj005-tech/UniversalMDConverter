from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile
import json

from core.document_model import ClipboardFormat, ImageAsset, PasteItem
from core.image_extractor import ImageStore
from utils.session_manager import load_session, save_session


class SessionManagerTests(unittest.TestCase):
    def test_session_round_trip_restores_settings_items_formats_and_images(self) -> None:
        image_bytes = b"synthetic image payload"
        digest = hashlib.sha256(image_bytes).hexdigest()
        asset = ImageAsset("figure_0001_test.png", image_bytes, "image/png", digest)
        item = PasteItem(
            item_id="item-1", title="시트 1", category="Excel", source_format="Clipboard TSV",
            markdown="![plot](images/figure_0001_test.png)", source_text="0012\t0xAB",
            table_rows=[[ ["0012", "0xAB"] ]], warnings=["fixture warning"], image_assets=[asset],
            formats=[ClipboardFormat(13, "CF_UNICODETEXT", 20, True)],
            stats={"rows": 1, "columns": 2, "table_shapes": [{"rows": 1, "columns": 2}]},
            fingerprint="fixture-fingerprint",
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = save_session(
                Path(temporary) / "work", document_name="기술 문서", category="Excel",
                output_directory="C:/Exports", first_row_is_header=True, split_sections=True, items=[item],
                section_mode="Markdown 제목", section_max_chars=1200,
            )
            self.assertEqual(path.suffix, ".umdc")
            restored = load_session(path)

        self.assertEqual(restored.document_name, "기술 문서")
        self.assertEqual(restored.category, "Excel")
        self.assertEqual(restored.output_directory, "C:/Exports")
        self.assertTrue(restored.first_row_is_header)
        self.assertTrue(restored.split_sections)
        self.assertEqual(restored.section_mode, "Markdown 제목")
        self.assertEqual(restored.section_max_chars, 1200)
        self.assertEqual(len(restored.items), 1)
        loaded = restored.items[0]
        self.assertEqual(loaded.item_id, item.item_id)
        self.assertEqual(loaded.table_rows, item.table_rows)
        self.assertEqual(loaded.formats[0].name, "CF_UNICODETEXT")
        self.assertEqual(loaded.image_assets[0].data, image_bytes)
        self.assertEqual(loaded.image_assets[0].filename, asset.filename)
        image_store = ImageStore()
        image_store.seed(loaded.image_assets)
        self.assertEqual(image_store.add(image_bytes, "image/png").filename, asset.filename)

    def test_invalid_or_unsafe_session_archive_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "unsafe.umdc"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("session.json", "{}")
                archive.writestr("../outside.txt", "must not be extracted")
            with self.assertRaisesRegex(ValueError, "unsafe"):
                load_session(path)

    def test_version_two_session_defaults_chunk_size(self) -> None:
        legacy = {
            "version": 2,
            "document_name": "Legacy",
            "category": "자동",
            "output_directory": "C:/Exports",
            "first_row_is_header": False,
            "split_sections": True,
            "section_mode": "Markdown 제목",
            "items": [],
            "assets": {},
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "legacy.umdc"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("session.json", json.dumps(legacy))
            restored = load_session(path)
        self.assertEqual(restored.section_max_chars, 0)


if __name__ == "__main__":
    unittest.main()
