"""Операторская панель SafeGuardVision для Windows."""
import datetime
import html
import os
from pathlib import Path
import sys
import tempfile

import serial
from serial.tools import list_ports
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QApplication, QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton, QRadioButton,
    QScrollArea, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from detector import DetectionWorker


def get_base_dir():
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


def label(text, name="", wrap=False):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    return widget


def button(text, slot, name=""):
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(slot)
    return widget


def page():
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(22, 16, 22, 18)
    layout.setSpacing(10)
    return widget, layout


class SafeGuardLauncher(QMainWindow):
    def __init__(self):
        super().__init__()
        self.base_dir = get_base_dir()
        self.data_file = self.base_dir / "data.txt"
        self.worker = None
        self.preferred_port = None
        self.error = ""
        self.alarm_active = False
        self.closing = False
        self.phase = "idle"
        self.init_ui()
        self.load_data_txt()
        self.refresh_ports()

    def init_ui(self):
        self.setWindowTitle("SafeGuardVision")
        self.resize(760, 560)
        self.setMinimumSize(420, 360)
        self.setStyleSheet((Path(__file__).with_name("console.qss")).read_text(encoding="utf-8"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.setCentralWidget(scroll)
        body = QWidget()
        body.setObjectName("body")
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(14)

        header = QHBoxLayout()
        mark = label("S", "mark")
        mark.setFixedSize(32, 32)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(mark)
        header.addWidget(label("SafeGuardVision", "brand"))
        header.addStretch()
        layout.addLayout(header)

        self.hero = QFrame()
        self.hero.setObjectName("hero")
        card = QVBoxLayout(self.hero)
        card.setContentsMargins(22, 16, 22, 18)
        card.setSpacing(8)
        card.addWidget(label("МОНИТОРИНГ", "eyebrow"))
        self.headline = label("Ожидание запуска", "headline", True)
        self.detail = label("Выберите источник видео и запустите анализ.", "detail", True)
        card.addWidget(self.headline)
        card.addWidget(self.detail)
        controls = QHBoxLayout()
        self.btn_start = button("Запустить", self.start_detection, "primary")
        self.btn_stop = button("Остановить", self.stop_detection)
        self.btn_mute = button("Заглушить сирену", self.emergency_mute, "mute")
        self.btn_mute.setEnabled(False)
        self.btn_stop.setEnabled(False)
        controls.addWidget(self.btn_start)
        controls.addWidget(self.btn_stop)
        controls.addWidget(self.btn_mute)
        controls.addStretch()
        self.controls = controls
        card.addLayout(controls)
        layout.addWidget(self.hero)

        self.tabs = QTabWidget()
        self.source_page = self.create_source()
        self.hardware_page = self.create_hardware()
        self.tabs.addTab(self.source_page, "Источник")
        self.tabs.addTab(self.hardware_page, "Сигнализация")
        self.tabs.addTab(self.create_log(), "Журнал")
        layout.addWidget(self.tabs, 1)

        self.blink = QTimer(self)
        self.blink.setInterval(400)
        self.blink.timeout.connect(self.pulse)
        self.paint_hero("idle")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "controls"):
            direction = (QBoxLayout.Direction.TopToBottom if event.size().width() < 570
                         else QBoxLayout.Direction.LeftToRight)
            self.controls.setDirection(direction)

    def create_source(self):
        widget, layout = page()
        layout.addWidget(label("Источник видео", "section"))
        row = QHBoxLayout()
        self.radio_cam = QRadioButton("Камера")
        self.radio_file = QRadioButton("Видеофайл")
        self.group = QButtonGroup(self)
        for radio in (self.radio_cam, self.radio_file):
            self.group.addButton(radio)
            row.addWidget(radio)
        row.addStretch()
        layout.addLayout(row)
        self.combo_cam = QComboBox()
        self.combo_cam.setAccessibleName("Индекс камеры")
        self.combo_cam.addItems(["0 — Основная камера", "1 — Внешняя камера", "2 — Камера 2"])
        layout.addWidget(self.combo_cam)
        self.file_box = QWidget()
        files = QVBoxLayout(self.file_box)
        files.setContentsMargins(0, 0, 0, 0)
        pick = QHBoxLayout()
        self.txt_file = QLineEdit()
        self.txt_file.setAccessibleName("Путь к видеофайлу")
        self.txt_file.setPlaceholderText("Путь к видеофайлу")
        pick.addWidget(self.txt_file, 1)
        pick.addWidget(button("Обзор…", self.browse_video))
        files.addLayout(pick)
        local = sorted(p for p in self.base_dir.iterdir() if p.is_file() and p.suffix.lower() in
                       {".mp4", ".avi", ".mov", ".mkv"})
        if local:
            presets = QComboBox()
            presets.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            presets.setAccessibleName("Файлы рядом с программой")
            presets.setPlaceholderText("Файлы рядом с программой")
            presets.addItems([p.name for p in local])
            presets.setCurrentIndex(-1)
            presets.textActivated.connect(self.txt_file.setText)
            files.addWidget(presets)
        layout.addWidget(self.file_box)
        self.radio_cam.toggled.connect(self.combo_cam.setVisible)
        self.radio_cam.toggled.connect(lambda cam: self.file_box.setVisible(not cam))
        self.radio_cam.setChecked(True)
        self.chk_foreground = QCheckBox("Вывести окно видео на передний план")
        self.chk_foreground.setChecked(True)
        layout.addWidget(self.chk_foreground)
        layout.addStretch()
        return widget

    def create_hardware(self):
        widget, layout = page()
        layout.addWidget(label("Сигнализация Arduino", "section"))
        self.chk_alarm_enable = QCheckBox("Передавать сигналы через COM-порт")
        layout.addWidget(self.chk_alarm_enable)
        self.port_box = QWidget()
        ports = QVBoxLayout(self.port_box)
        ports.setContentsMargins(0, 0, 0, 0)
        self.combo_ports = QComboBox()
        self.combo_ports.setAccessibleName("COM-порт")
        ports.addWidget(self.combo_ports)
        actions = QHBoxLayout()
        actions.addWidget(button("Обновить", self.refresh_ports))
        self.btn_ping = button("Проверить порт", self.test_port_ping)
        actions.addWidget(self.btn_ping)
        actions.addStretch()
        ports.addLayout(actions)
        layout.addWidget(self.port_box)
        self.port_box.setEnabled(False)
        self.port_note = label("Работает только видеоанализ.", "hint", True)
        layout.addWidget(self.port_note)
        self.chk_alarm_enable.toggled.connect(self.on_alarm_toggled)
        layout.addStretch()
        return widget

    def create_log(self):
        widget, layout = page()
        row = QHBoxLayout()
        row.addWidget(label("Журнал событий", "section"))
        row.addStretch()
        row.addWidget(button("Очистить", lambda: self.console.clear()))
        layout.addLayout(row)
        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setPlaceholderText("Событий пока нет. Здесь появятся сообщения сеанса.")
        self.console.setAccessibleName("Журнал событий")
        layout.addWidget(self.console)
        return widget

    def paint_hero(self, tone):
        self.hero.setProperty("tone", tone)
        self.hero.style().unpolish(self.hero)
        self.hero.style().polish(self.hero)
        self.hero.update()

    def pulse(self):
        self.paint_hero("alert" if self.hero.property("tone") == "pulse" else "pulse")

    def status(self, title, detail, tone="idle"):
        self.headline.setText(title)
        self.detail.setText(detail)
        self.blink.stop()
        self.paint_hero(tone)
        if tone == "alert":
            self.blink.start()

    def on_alarm_toggled(self, checked):
        self.port_box.setEnabled(checked)
        if checked and self.combo_ports.currentData() == "NONE":
            self.port_note.setText("Подключите устройство и обновите список портов.")
        else:
            self.port_note.setText("Порт открывается при запуске анализа." if checked else
                                   "Работает только видеоанализ.")
        self.log_message("Передача на Arduino включена." if checked else "Передача на Arduino отключена.")

    def browse_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбор видео", str(self.base_dir),
            "Видео (*.mp4 *.avi *.mov *.mkv);;Все файлы (*.*)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if path:
            self.txt_file.setText(path)

    def refresh_ports(self):
        preferred = self.combo_ports.currentData() or self.preferred_port
        self.combo_ports.clear()
        candidates = []
        try:
            for port in list_ports.comports():
                desc = f"{port.description} {port.hwid}".lower()
                arduino = any(key in desc for key in ("arduino", "ch340", "ch341", "usb-serial", "ftdi"))
                self.combo_ports.addItem(f"{port.device} (Arduino)" if arduino else port.device, port.device)
                if arduino:
                    candidates.append(self.combo_ports.count() - 1)
        except (OSError, serial.SerialException) as error:
            self.log_message(f"Не удалось получить список портов: {error}", "error")
        self.btn_ping.setEnabled(self.combo_ports.count() > 0)
        if not self.combo_ports.count():
            self.combo_ports.addItem("Нет доступных COM-портов", "NONE")
        else:
            index = self.combo_ports.findData(preferred)
            self.combo_ports.setCurrentIndex(index if index >= 0 else (candidates or [0])[0])

    def test_port_ping(self):
        port = self.combo_ports.currentData()
        try:
            with serial.Serial(port, 9600, timeout=0.8):
                pass
            self.port_note.setText(f"Порт {port} доступен.")
            self.log_message(self.port_note.text(), "success")
        except (OSError, serial.SerialException) as error:
            self.port_note.setText(f"Порт {port} недоступен: {error}")
            self.log_message(self.port_note.text(), "error")

    def load_data_txt(self):
        try:
            lines = self.data_file.read_text(encoding="utf-8-sig").splitlines()
        except FileNotFoundError:
            return
        except (OSError, UnicodeError) as error:
            self.log_message(f"Не удалось прочитать настройки: {error}", "error")
            return
        if len(lines) >= 2:
            self.preferred_port, source = (s.strip() for s in lines[:2])
            if source.isdigit() and int(source) < self.combo_cam.count():
                self.combo_cam.setCurrentIndex(int(source))
            elif source:
                self.radio_file.setChecked(True)
                self.txt_file.setText(source)

    def save_data_txt(self, port, source):
        name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.base_dir,
                                             delete=False) as stream:
                name = stream.name
                stream.write(f"{port}\n{source}\n")
            os.replace(name, self.data_file)
        except OSError as error:
            self.log_message(f"Не удалось сохранить настройки: {error}", "error")
        finally:
            if name:
                try:
                    Path(name).unlink(missing_ok=True)
                except OSError as error:
                    self.log_message(f"Не удалось удалить временный файл настроек: {error}", "warning")

    def start_detection(self):
        if self.worker is not None:
            return
        if self.radio_cam.isChecked():
            source = self.combo_cam.currentIndex()
            setting = str(source)
        else:
            setting = self.txt_file.text().strip()
            if not setting:
                setting = "in3.mp4" if (self.base_dir / "in3.mp4").is_file() else "0"
            source = int(setting) if setting.isdigit() else str(self.base_dir / setting)
            if isinstance(source, str) and not Path(source).is_file():
                self.status("Файл не найден", setting, "error")
                self.log_message(f"Файл не найден: {setting}", "error")
                return
        port = self.combo_ports.currentData()
        self.save_data_txt(port, setting)
        self.phase = "starting"
        self.error = ""
        self.alarm_active = False
        self.status("Подготовка сеанса", f"Загружаем модель и открываем источник · {setting}")
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.source_page.setEnabled(False)
        self.hardware_page.setEnabled(False)
        self.worker = DetectionWorker(source, self.chk_alarm_enable.isChecked(), port,
                                      self.chk_foreground.isChecked())
        self.worker.ready.connect(self.on_ready)
        self.worker.posture_changed.connect(self.on_posture_changed)
        self.worker.log_signal.connect(self.log_message)
        self.worker.connected.connect(self.on_connected)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self.on_finished)
        self.worker.start()

    def on_ready(self):
        if self.phase == "starting":
            self.phase = "running"
            self.status("Анализ активен", "Ожидание данных о положении человека.")
            self.log_message("Открыт видеопоток.", "success")

    def on_connected(self, connected):
        self.btn_mute.setEnabled(connected and self.phase in ("starting", "running"))
        self.port_note.setText("Порт открыт." if connected else "Порт закрыт.")

    def on_posture_changed(self, posture):
        if self.phase != "running":
            return
        if posture == "Lying down":
            self.alarm_active = True
            self.status("Обнаружено падение", "Детектор распознал положение лёжа.", "alert")
            self.log_message("Детектор распознал положение лёжа.", "alarm")
        elif posture == "Standing":
            self.alarm_active = False
            self.status("Человек стоит", "Видеопоток активен.", "active")
            self.log_message("Детектор распознал положение стоя.", "success")
        elif self.alarm_active:
            self.status("Тревога сохраняется", "Человек вне распознавания. Последнее положение — лёжа.", "alert")
        else:
            self.status("Положение не определено", "Видеопоток активен. Ориентиры тела не найдены.")

    def on_failed(self, message):
        self.error = message
        self.status("Ошибка сеанса", message, "error")

    def stop_detection(self):
        if self.worker is not None:
            self.phase = "stopping"
            self.btn_stop.setEnabled(False)
            self.btn_mute.setEnabled(False)
            self.status("Остановка сеанса", "Закрываем видеопоток и освобождаем оборудование.")
            self.worker.stop()

    def on_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.phase = "idle"
        self.alarm_active = False
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.btn_mute.setEnabled(False)
        self.source_page.setEnabled(True)
        self.hardware_page.setEnabled(True)
        if not self.error:
            self.status("Сеанс завершён", "Источник можно изменить или запустить снова.")
        if self.closing:
            self.close()

    def emergency_mute(self):
        if self.worker and self.worker.send_safe_now():
            self.detail.setText("Команда safe передана. Подтверждение от сирены не предусмотрено.")

    def log_message(self, message, level="info"):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        colors = {"success": "#9de3c2", "warning": "#f2cd88", "error": "#ffafb6", "alarm": "#ffafb6"}
        color = colors.get(level, "#ecf0ee")
        self.console.append(f'<span style="color:#a7b6ae">{timestamp}</span> &nbsp; '
                            f'<span style="color:{color}">{html.escape(message)}</span>')

    def closeEvent(self, event):
        if self.worker is not None:
            self.closing = True
            self.stop_detection()
            event.ignore()
        else:
            event.accept()


def apply_dark_theme(app):
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    app.setStyle("Fusion")
    palette = app.style().standardPalette()
    role = QPalette.ColorRole
    palette.setColor(role.Window, QColor("#202321"))
    palette.setColor(role.Base, QColor("#1a1d1b"))
    palette.setColor(role.AlternateBase, QColor("#282d2a"))
    palette.setColor(role.PlaceholderText, QColor("#adbab1"))
    palette.setColor(role.Highlight, QColor("#366550"))
    palette.setColor(role.Accent, QColor("#366550"))
    palette.setColor(role.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SafeGuardVision")
    apply_dark_theme(app)
    window = SafeGuardLauncher()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
