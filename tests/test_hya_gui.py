import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    import hya_gui
except ImportError as exc:
    raise unittest.SkipTest(f"GUI dependencies are not installed: {exc}")


class DesktopWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def test_window_starts_in_vietnamese_and_switches_to_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            with (
                patch.object(hya_gui.backend, "APP_DATA_DIR", app_dir),
                patch.object(hya_gui.backend, "DEFAULT_INVENTORY", app_dir / "inventory.json"),
            ):
                window = hya_gui.MainWindow()
                window.show()
                self.qt_app.processEvents()
                self.assertTrue(window.isVisible())
                self.assertEqual("vi", window.locale)
                self.assertEqual("Nhận diện & kiểm tra", window.preflight_button.text())
                self.assertEqual("Kiểm tra đăng nhập SSH OOB", window.verify_ssh_button.text())

                window.language_combo.setCurrentIndex(window.language_combo.findData("en"))
                self.qt_app.processEvents()
                self.assertEqual("en", window.locale)
                self.assertEqual("Identify & check", window.preflight_button.text())
                self.assertEqual("Test OOB SSH login", window.verify_ssh_button.text())
                self.assertEqual(
                    "Both switches do not have both profile SVL ports Up/Ready.",
                    window._translate_backend_text(
                        "SVL chưa có đủ hai cổng profile ở trạng thái Up/Ready trên cả hai switch."
                    ),
                )
                self.assertEqual(
                    "Chassis FOC1234 was staged with a different IOS XE; synchronize the pair before staging this chassis.",
                    window._translate_backend_text(
                        "Chassis FOC1234 đã stage khác IOS XE; đồng bộ cặp trước khi stage chassis này."
                    ),
                )
                window.close()


if __name__ == "__main__":
    unittest.main()
