from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.logger import get_app_logger


class LoggerTests(unittest.TestCase):
    def test_rotating_logger_writes_local_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            logger = get_app_logger(log_directory=temporary, logger_name="test_universal_md_converter")
            logger.info("synthetic diagnostic")
            for handler in logger.handlers:
                handler.flush()
            log_file = Path(temporary) / "universal_md_converter.log"
            with log_file.open(encoding="utf-8") as stream:
                self.assertIn("synthetic diagnostic", stream.read())
            for handler in list(logger.handlers):
                handler.close()
                logger.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
