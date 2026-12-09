"""Регрессии панели и протокола. Реальный COM-порт для тестов не нужен."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import serial
from PyQt6.QtWidgets import QApplication

from detector import DetectionWorker
from launcher import SafeGuardLauncher


class ConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        (self.base / "data.txt").write_text("COM5\n2\n", encoding="utf-8")
        with patch("launcher.get_base_dir", return_value=self.base), patch(
            "launcher.list_ports.comports", return_value=[]
        ):
            self.window = SafeGuardLauncher()
        self.addCleanup(self.window.close)

    def test_existing_settings_and_no_hardware(self):
        self.assertEqual(self.window.combo_cam.currentIndex(), 2)
        self.assertEqual(self.window.combo_ports.currentData(), "NONE")
        self.assertFalse(self.window.btn_ping.isEnabled())
        self.assertFalse(self.window.btn_mute.isEnabled())
        self.assertFalse(self.window.console.toPlainText())
        self.window.save_data_txt("COM8", "цех 1.mp4")
        self.window.load_data_txt()
        self.assertTrue(self.window.radio_file.isChecked())
        self.assertEqual(self.window.txt_file.text(), "цех 1.mp4")
        self.assertEqual(self.window.preferred_port, "COM8")

    def test_missing_file_preserves_settings_and_allows_retry(self):
        self.window.radio_file.setChecked(True)
        self.window.txt_file.setText("missing.mp4")
        self.window.btn_start.click()
        self.assertEqual(self.window.headline.text(), "Файл не найден")
        self.assertIsNone(self.window.worker)
        self.assertTrue(self.window.btn_start.isEnabled())
        self.assertEqual((self.base / "data.txt").read_text().splitlines(), ["COM5", "2"])

    def test_unknown_pose_keeps_alarm_until_standing(self):
        self.window.phase = "running"
        self.window.on_posture_changed("Lying down")
        self.window.on_posture_changed("Unknown")
        self.assertTrue(self.window.alarm_active)
        self.assertTrue(self.window.blink.isActive())
        self.window.on_posture_changed("Standing")
        self.assertFalse(self.window.alarm_active)
        self.assertFalse(self.window.blink.isActive())

    def test_serial_commands_and_mute_over_loopback(self):
        worker = DetectionWorker(0, True, "loop://", False)
        with serial.serial_for_url("loop://", timeout=0.2) as port:
            worker.arduino = port
            self.assertTrue(worker.send_command(b"danger\n"))
            self.assertEqual(port.readline(), b"danger\n")
            self.assertTrue(worker.send_safe_now())
            self.assertEqual(port.readline(), b"safe\n")
            worker.disconnect_alarm()
            self.assertFalse(port.is_open)


if __name__ == "__main__":
    unittest.main()
