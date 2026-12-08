"""
Safe Guard Vision — Компактная панель управления & Встроенный детектор падений
Все функции детекции (MediaPipe + OpenCV) и управления Arduino в одном модуле.
"""

import sys
import os
import time
import datetime
import ctypes
from ctypes import wintypes
from typing import Optional

import serial
import serial.tools.list_ports
import cv2
import mediapipe as mp

from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QLineEdit, QRadioButton,
    QButtonGroup, QCheckBox, QTextEdit, QFrame, QFileDialog,
    QMessageBox, QSizePolicy
)

user32 = ctypes.windll.user32


def get_base_dir() -> str:
    """Возвращает рабочую папку программы (рядом с .exe или .py)."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


class DetectionWorker(QThread):
    """Поток автономной детекции человека и позы (MediaPipe Pose + OpenCV)."""
    posture_changed = pyqtSignal(str)   # 'Lying down' | 'Standing'
    log_signal = pyqtSignal(str, str)   # message, level
    finished_signal = pyqtSignal()

    def __init__(self, source, alarm_enabled: bool, port: str, auto_foreground: bool):
        super().__init__()
        self.source = source
        self.alarm_enabled = alarm_enabled
        self.port = port
        self.auto_foreground = auto_foreground
        self._is_running = True
        self.arduino: Optional[serial.Serial] = None

    def run(self):
        self.log_signal.emit("[DETECTOR] Инициализация нейросети MediaPipe Pose...", "info")
        
        mp_pose = mp.solutions.pose
        pose = mp_pose.Pose(
            static_image_mode=False,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5
        )
        mp_drawing = mp.solutions.drawing_utils

        # Подключение к источнику видео
        is_webcam = False
        if isinstance(self.source, int):
            cap = cv2.VideoCapture(self.source)
            is_webcam = True
        elif isinstance(self.source, str) and self.source.isdigit():
            cap = cv2.VideoCapture(int(self.source))
            is_webcam = True
        else:
            cap = cv2.VideoCapture(str(self.source))

        if not cap.isOpened():
            self.log_signal.emit(f"[ERROR] Не удалось открыть источник: {self.source}", "error")
            pose.close()
            self.finished_signal.emit()
            return

        # Подключение к Arduino если включен тумблер сигнализации
        if self.alarm_enabled and self.port and self.port != "NONE":
            self.log_signal.emit(f"[SERIAL] Подключение к Arduino Uno ({self.port})...", "info")
            try:
                self.arduino = serial.Serial(self.port, 9600, timeout=1.0)
                time.sleep(1.5)  # Ожидание перезагрузки Arduino DTR
                self.log_signal.emit(f"[SERIAL] Arduino успешно подключен на {self.port}", "success")
            except Exception as e:
                self.log_signal.emit(f"[SERIAL WARNING] Не удалось подключить {self.port}: {e}", "warning")
                self.arduino = None

        window_name = "Safe Guard Vision — Видеопоток"
        window_focused = False
        last_posture = None
        self.log_signal.emit("[DETECTOR] Детекция активна. Окно видеопотока открыто.", "success")

        while self._is_running and cap.isOpened():
            ret, frame = cap.read()
            if not ret or frame is None:
                # Если видеофайл завершился — зацикливаем для непрерывного теста
                if not is_webcam:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                else:
                    break

            frame = cv2.resize(frame, (640, 480))
            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            results = pose.process(rgb_frame)

            current_posture = "Стоя"
            if results.pose_landmarks:
                mp_drawing.draw_landmarks(
                    frame,
                    results.pose_landmarks,
                    mp_pose.POSE_CONNECTIONS,
                    mp_drawing.DrawingSpec(color=(0, 255, 0), thickness=2, circle_radius=2),
                    mp_drawing.DrawingSpec(color=(0, 0, 255), thickness=2)
                )

                landmarks = results.pose_landmarks.landmark
                left_shoulder = landmarks[mp_pose.PoseLandmark.LEFT_SHOULDER.value]
                right_shoulder = landmarks[mp_pose.PoseLandmark.RIGHT_SHOULDER.value]
                left_hip = landmarks[mp_pose.PoseLandmark.LEFT_HIP.value]
                right_hip = landmarks[mp_pose.PoseLandmark.RIGHT_HIP.value]

                shoulder_avg_y = (left_shoulder.y + right_shoulder.y) / 2
                hip_avg_y = (left_hip.y + right_hip.y) / 2

                if abs(shoulder_avg_y - hip_avg_y) < 0.1:
                    current_posture = "Lying down"
                else:
                    current_posture = "Standing"

                # Отрисовка плашки статуса прямо на видеокадре
                if current_posture == "Lying down":
                    cv2.rectangle(frame, (0, 0), (640, 42), (0, 0, 210), -1)
                    cv2.putText(frame, "! ТРЕВОГА: ПАДЕНИЕ ЗАФИКСИРОВАНО !", (16, 29),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2, cv2.LINE_AA)
                else:
                    cv2.rectangle(frame, (0, 0), (640, 36), (0, 150, 0), -1)
                    cv2.putText(frame, "СТАТУС: СТОЯ (НОРМА)", (16, 25),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)

            # Вывод кадра OpenCV
            cv2.imshow(window_name, frame)

            # Вывод окна на передний план поверх всех окон при старте
            if self.auto_foreground and not window_focused:
                hwnd = user32.FindWindowW(None, window_name)
                if hwnd:
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002)
                    user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)
                    user32.SetForegroundWindow(hwnd)
                    window_focused = True

            # Отправка сигналов в Arduino при смене позы
            if current_posture != last_posture and current_posture in ("Lying down", "Standing"):
                last_posture = current_posture
                self.posture_changed.emit(current_posture)
                
                if self.alarm_enabled and self.arduino:
                    try:
                        if current_posture == "Lying down":
                            self.arduino.write(b"danger\n")
                            self.arduino.flush()
                            self.log_signal.emit("[ALARM] Сигнал 'danger' передан в Arduino", "alarm")
                        else:
                            self.arduino.write(b"safe\n")
                            self.arduino.flush()
                            self.log_signal.emit("[ALARM] Положение нормализовано. Команда 'safe'", "info")
                    except Exception as e:
                        self.log_signal.emit(f"[SERIAL ERROR] Сбой передачи: {e}", "error")

            # Проверка закрытия окна пользователем (клавиша Q, ESC или крестик окна)
            key = cv2.waitKey(20) & 0xFF
            if key in (ord('q'), 27):
                break
            try:
                if cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1:
                    break
            except Exception:
                pass

        # Корректное освобождение ресурсов
        cap.release()
        cv2.destroyAllWindows()
        if self.arduino:
            try:
                self.arduino.write(b"safe\n")
                self.arduino.close()
            except Exception:
                pass
            self.arduino = None

        pose.close()
        self.log_signal.emit("[DETECTOR] Детекция остановлена, ресурсы освобождены.", "info")
        self.finished_signal.emit()

    def send_safe_now(self):
        """Немедленное глушение сирены в рабочем потоке."""
        if self.arduino:
            try:
                self.arduino.write(b"safe\n")
                self.arduino.flush()
                self.log_signal.emit("[ALARM] Сирена заглушена пользователем (команда 'safe').", "success")
            except Exception as e:
                self.log_signal.emit(f"[SERIAL ERROR] Не удалось отправить safe: {e}", "error")

    def stop(self):
        self._is_running = False


class SafeGuardLauncher(QMainWindow):
    """Компактный пульт оператора Safe Guard Vision."""

    def __init__(self):
        super().__init__()
        self.base_dir = get_base_dir()
        self.data_file = os.path.join(self.base_dir, "data.txt")
        self.worker: Optional[DetectionWorker] = None
        self.alarm_active = False
        self.blink_state = False

        self.init_ui()
        self.setup_timers()
        self.load_data_txt()
        self.refresh_ports()
        self.log_message("Система готова к работе.", "info")

    def init_ui(self):
        self.setWindowTitle("Safe Guard Vision")
        self.setFixedSize(760, 480)
        self.setStyleSheet(self.get_dark_qss())

        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(10)

        # 1. Шапка
        main_layout.addWidget(self.create_header())

        # 2. Основная часть (2 колонки)
        content_layout = QHBoxLayout()
        content_layout.setSpacing(12)

        # Левая колонка: Оборудование и Источник
        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        left_col.addWidget(self.create_alarm_toggle_card())
        left_col.addWidget(self.create_source_card())
        left_col.addStretch()

        # Правая колонка: Управление и Статус
        right_col = QVBoxLayout()
        right_col.setSpacing(8)
        right_col.addWidget(self.create_controls_card())
        right_col.addWidget(self.create_console_card())

        content_layout.addLayout(left_col, stretch=5)
        content_layout.addLayout(right_col, stretch=6)
        main_layout.addLayout(content_layout)

    def get_dark_qss(self) -> str:
        return """
        QWidget {
            background-color: #111318;
            color: #E2E8F0;
            font-family: 'Segoe UI', sans-serif;
            font-size: 12px;
        }
        QFrame.card {
            background-color: #171A21;
            border: 1px solid #272C38;
            border-radius: 8px;
            padding: 8px;
        }
        QLabel.section-title {
            font-size: 12px;
            font-weight: 700;
            color: #F1F5F9;
        }
        QComboBox, QLineEdit {
            background-color: #1E222B;
            border: 1px solid #2F3646;
            border-radius: 6px;
            padding: 4px 8px;
            color: #FFFFFF;
            font-size: 11px;
            max-height: 26px;
        }
        QComboBox:focus, QLineEdit:focus {
            border-color: #0088FF;
        }
        QPushButton {
            background-color: #212632;
            color: #E2E8F0;
            border: 1px solid #313849;
            border-radius: 6px;
            padding: 4px 10px;
            font-weight: 600;
            font-size: 11px;
        }
        QPushButton:hover {
            background-color: #2B3242;
            border-color: #434D63;
        }
        QPushButton:disabled {
            background-color: #15181E;
            color: #4A5162;
            border-color: #20242D;
        }
        QPushButton.btn-start {
            background-color: #0066FF;
            color: #FFFFFF;
            font-size: 12px;
            font-weight: 700;
            border: none;
            border-radius: 6px;
            padding: 8px;
        }
        QPushButton.btn-start:hover {
            background-color: #1A75FF;
        }
        QPushButton.btn-stop {
            background-color: #3B1820;
            color: #FF5252;
            font-size: 12px;
            font-weight: 700;
            border: 1px solid #6E2230;
            border-radius: 6px;
            padding: 8px;
        }
        QPushButton.btn-stop:hover {
            background-color: #521F2B;
        }
        QPushButton.btn-emergency {
            background-color: #D60021;
            color: #FFFFFF;
            font-size: 12px;
            font-weight: 700;
            border: none;
            border-radius: 6px;
            padding: 8px;
        }
        QPushButton.btn-emergency:hover {
            background-color: #F00028;
        }
        QCheckBox, QRadioButton {
            color: #CBD5E1;
            font-size: 11px;
            spacing: 6px;
        }
        QCheckBox::indicator, QRadioButton::indicator {
            width: 14px;
            height: 14px;
            border: 1px solid #3E475B;
            border-radius: 3px;
            background-color: #1A1E26;
        }
        QRadioButton::indicator {
            border-radius: 7px;
        }
        QCheckBox::indicator:checked, QRadioButton::indicator:checked {
            background-color: #007AFF;
            border-color: #0099FF;
        }
        QTextEdit.console {
            background-color: #0A0C0F;
            color: #8CE99A;
            border: 1px solid #202530;
            border-radius: 6px;
            font-family: 'Consolas', monospace;
            font-size: 11px;
            padding: 4px;
        }
        """

    def create_header(self) -> QWidget:
        header = QFrame()
        header.setStyleSheet("background-color: #151820; border-radius: 8px; border: 1px solid #222733;")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(12, 6, 12, 6)

        title = QLabel("🛡️ SAFE GUARD VISION")
        title.setStyleSheet("font-size: 15px; font-weight: 800; color: #00D2FF; letter-spacing: 0.5px;")
        layout.addWidget(title)

        layout.addStretch()

        self.lbl_head_status = QLabel("● ГОТОВ К ЗАПУСКУ")
        self.lbl_head_status.setStyleSheet("color: #00E676; font-weight: 700; font-size: 11px;")
        layout.addWidget(self.lbl_head_status)
        return header

    def create_alarm_toggle_card(self) -> QFrame:
        """Тумблер включения/выключения светошумовой сигнализации Arduino."""
        card = QFrame()
        card.setProperty("class", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Тумблер (Чекбокс)
        top_row = QHBoxLayout()
        self.chk_alarm_enable = QCheckBox("Использовать сигнализацию (Arduino)")
        self.chk_alarm_enable.setChecked(False)  # По умолчанию выключено (чистая детекция)
        self.chk_alarm_enable.setStyleSheet("font-weight: 700; color: #F1F5F9;")
        self.chk_alarm_enable.toggled.connect(self.on_alarm_toggled)
        top_row.addWidget(self.chk_alarm_enable)
        top_row.addStretch()
        layout.addLayout(top_row)

        # Компактный блок выбора COM-порта
        self.port_container = QWidget()
        port_layout = QHBoxLayout(self.port_container)
        port_layout.setContentsMargins(0, 0, 0, 0)
        port_layout.setSpacing(6)

        lbl_port = QLabel("Порт:")
        lbl_port.setStyleSheet("color: #8C96A8; font-size: 11px;")
        
        self.combo_ports = QComboBox()
        self.combo_ports.setFixedWidth(130)

        self.btn_refresh_ports = QPushButton("🔄")
        self.btn_refresh_ports.setFixedSize(26, 26)
        self.btn_refresh_ports.setToolTip("Обновить список портов")
        self.btn_refresh_ports.clicked.connect(self.refresh_ports)

        self.btn_ping_port = QPushButton("Тест")
        self.btn_ping_port.setFixedHeight(26)
        self.btn_ping_port.clicked.connect(self.test_port_ping)

        port_layout.addWidget(lbl_port)
        port_layout.addWidget(self.combo_ports)
        port_layout.addWidget(self.btn_refresh_ports)
        port_layout.addWidget(self.btn_ping_port)
        port_layout.addStretch()

        layout.addWidget(self.port_container)

        self.lbl_alarm_mode_desc = QLabel("Режим: Только видеоанализ (без сирены)")
        self.lbl_alarm_mode_desc.setStyleSheet("color: #7A8499; font-size: 10px;")
        layout.addWidget(self.lbl_alarm_mode_desc)

        # Изначально порт отключен если тумблер выключен
        self.port_container.setEnabled(False)

        return card

    def create_source_card(self) -> QFrame:
        """Компактный выбор источника: Камера или Файл."""
        card = QFrame()
        card.setProperty("class", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        title = QLabel("Источник видео")
        title.setProperty("class", "section-title")
        layout.addWidget(title)

        # Радио переключатель
        radio_row = QHBoxLayout()
        self.radio_cam = QRadioButton("Камера")
        self.radio_file = QRadioButton("Видеофайл")
        self.radio_cam.setChecked(True)

        self.src_grp = QButtonGroup(self)
        self.src_grp.addButton(self.radio_cam)
        self.src_grp.addButton(self.radio_file)
        self.radio_cam.toggled.connect(self.on_source_radio_changed)

        radio_row.addWidget(self.radio_cam)
        radio_row.addWidget(self.radio_file)
        radio_row.addStretch()
        layout.addLayout(radio_row)

        # Блок камеры (компактный)
        self.box_cam = QWidget()
        cam_layout = QHBoxLayout(self.box_cam)
        cam_layout.setContentsMargins(0, 0, 0, 0)
        cam_layout.setSpacing(6)

        lbl_c = QLabel("Индекс:")
        lbl_c.setStyleSheet("color: #8C96A8; font-size: 11px;")
        self.combo_cam = QComboBox()
        self.combo_cam.setFixedWidth(130)
        self.combo_cam.addItems(["0 — Основная", "1 — Внешняя", "2 — Камера 2"])

        cam_layout.addWidget(lbl_c)
        cam_layout.addWidget(self.combo_cam)
        cam_layout.addStretch()
        layout.addWidget(self.box_cam)

        # Блок файла (компактный)
        self.box_file = QWidget()
        file_layout = QVBoxLayout(self.box_file)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.setSpacing(4)

        pick_row = QHBoxLayout()
        self.txt_file = QLineEdit()
        self.txt_file.setPlaceholderText("Путь к видео (.mp4)...")
        self.btn_browse = QPushButton("Обзор...")
        self.btn_browse.setFixedHeight(26)
        self.btn_browse.clicked.connect(self.browse_video)

        pick_row.addWidget(self.txt_file)
        pick_row.addWidget(self.btn_browse)
        file_layout.addLayout(pick_row)

        # Быстрые кнопки пресетов для существующих файлов
        local_vids = [f for f in os.listdir(self.base_dir) if f.lower().endswith(('.mp4', '.avi', '.mov'))]
        if local_vids:
            preset_row = QHBoxLayout()
            preset_row.setSpacing(4)
            lbl_p = QLabel("Файлы:")
            lbl_p.setStyleSheet("color: #6C7689; font-size: 10px;")
            preset_row.addWidget(lbl_p)
            for v in local_vids[:2]:
                btn = QPushButton(v)
                btn.setFixedHeight(22)
                btn.setStyleSheet("padding: 2px 6px; font-size: 10px;")
                btn.clicked.connect(lambda ch, name=v: self.txt_file.setText(name))
                preset_row.addWidget(btn)
            preset_row.addStretch()
            file_layout.addLayout(preset_row)

        layout.addWidget(self.box_file)
        self.box_file.setVisible(False)

        # Чекбокс поверх всех окон
        self.chk_foreground = QCheckBox("Выводить окно видео на передний план")
        self.chk_foreground.setChecked(True)
        layout.addWidget(self.chk_foreground)

        return card

    def create_controls_card(self) -> QFrame:
        """Кнопки Старт/Стоп и статус детекции."""
        card = QFrame()
        card.setProperty("class", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Плашка тревоги
        self.lbl_alarm_status = QLabel("● НОРМА: ТРЕВОГИ НЕТ")
        self.lbl_alarm_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_alarm_status.setStyleSheet("""
            background-color: #0E2419;
            color: #00E676;
            border: 1px solid #1A4D33;
            border-radius: 6px;
            padding: 6px;
            font-weight: 700;
            font-size: 11px;
        """)
        layout.addWidget(self.lbl_alarm_status)

        # Кнопки Старт и Стоп
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_start = QPushButton("▶  ЗАПУСТИТЬ ДЕТЕКЦИЮ")
        self.btn_start.setProperty("class", "btn-start")
        self.btn_start.setFixedHeight(34)
        self.btn_start.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_start.clicked.connect(self.start_detection)

        self.btn_stop = QPushButton("⏹  ОСТАНОВИТЬ")
        self.btn_stop.setProperty("class", "btn-stop")
        self.btn_stop.setFixedHeight(34)
        self.btn_stop.setEnabled(False)
        self.btn_stop.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_stop.clicked.connect(self.stop_detection)

        btn_row.addWidget(self.btn_start, stretch=3)
        btn_row.addWidget(self.btn_stop, stretch=2)
        layout.addLayout(btn_row)

        # Аварийная кнопка заглушения
        self.btn_mute = QPushButton("🔕  СБРОСИТЬ / ЗАГЛУШИТЬ СИРЕНУ")
        self.btn_mute.setProperty("class", "btn-emergency")
        self.btn_mute.setFixedHeight(34)
        self.btn_mute.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_mute.setEnabled(False)
        self.btn_mute.clicked.connect(self.emergency_mute)
        layout.addWidget(self.btn_mute)

        return card

    def create_console_card(self) -> QFrame:
        """Компактный лог событий."""
        card = QFrame()
        card.setProperty("class", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        header = QHBoxLayout()
        title = QLabel("Журнал")
        title.setProperty("class", "section-title")
        header.addWidget(title)
        header.addStretch()

        btn_clear = QPushButton("Очистить")
        btn_clear.setFixedHeight(20)
        btn_clear.setStyleSheet("padding: 1px 6px; font-size: 10px;")
        btn_clear.clicked.connect(lambda: self.txt_console.clear())
        header.addWidget(btn_clear)
        layout.addLayout(header)

        self.txt_console = QTextEdit()
        self.txt_console.setProperty("class", "console")
        self.txt_console.setReadOnly(True)
        self.txt_console.setFixedHeight(95)
        layout.addWidget(self.txt_console)

        return card

    # -------------------------------------------------------------
    # Логика UI и событий
    # -------------------------------------------------------------
    def setup_timers(self):
        self.blink_timer = QTimer(self)
        self.blink_timer.timeout.connect(self.on_blink_timeout)
        self.blink_timer.start(400)

    def on_blink_timeout(self):
        if not self.alarm_active:
            return
        self.blink_state = not self.blink_state
        if self.blink_state:
            self.lbl_alarm_status.setStyleSheet("""
                background-color: #E60023;
                color: #FFFFFF;
                border: 1px solid #FF5C5C;
                border-radius: 6px;
                padding: 6px;
                font-weight: 800;
                font-size: 11px;
            """)
        else:
            self.lbl_alarm_status.setStyleSheet("""
                background-color: #700615;
                color: #FFC0C7;
                border: 1px solid #991424;
                border-radius: 6px;
                padding: 6px;
                font-weight: 800;
                font-size: 11px;
            """)

    def on_alarm_toggled(self, checked: bool):
        self.port_container.setEnabled(checked)
        self.btn_mute.setEnabled(checked and (self.worker is not None))
        if checked:
            self.lbl_alarm_mode_desc.setText("Режим: Светошумовая сирена активна (Arduino)")
            self.lbl_alarm_mode_desc.setStyleSheet("color: #00C6FF; font-size: 10px;")
            self.log_message("Сигнализация включена.", "info")
        else:
            self.lbl_alarm_mode_desc.setText("Режим: Только видеоанализ (без сирены)")
            self.lbl_alarm_mode_desc.setStyleSheet("color: #7A8499; font-size: 10px;")
            self.set_alarm_state(False)
            self.log_message("Сигнализация отключена (только детекция).", "info")

    def on_source_radio_changed(self):
        is_cam = self.radio_cam.isChecked()
        self.box_cam.setVisible(is_cam)
        self.box_file.setVisible(not is_cam)

    def browse_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбор видеофайла", self.base_dir, "Видео (*.mp4 *.avi *.mov *.mkv);;Все файлы (*.*)"
        )
        if path:
            self.txt_file.setText(path)

    def refresh_ports(self):
        self.combo_ports.clear()
        ports = serial.tools.list_ports.comports()
        arduino_idx = 0

        for i, p in enumerate(ports):
            name = p.device
            desc = p.description or ""
            is_ard = any(k in (desc + p.hwid).lower() for k in ["arduino", "ch340", "ch341", "usb-serial", "ftdi"])
            label = f"{name} (Arduino)" if is_ard else name
            self.combo_ports.addItem(label, name)
            if is_ard:
                arduino_idx = i

        if self.combo_ports.count() == 0:
            self.combo_ports.addItem("Нет портов", "NONE")
        else:
            self.combo_ports.setCurrentIndex(arduino_idx)

    def test_port_ping(self):
        port = self.combo_ports.currentData()
        if not port or port == "NONE":
            QMessageBox.warning(self, "Предупреждение", "COM-порт не выбран!")
            return
        try:
            s = serial.Serial(port, 9600, timeout=0.8)
            s.close()
            self.log_message(f"Порт {port} успешно проверен.", "success")
            QMessageBox.information(self, "Тест", f"Порт {port} доступен.")
        except Exception as e:
            self.log_message(f"Ошибка порта {port}: {e}", "error")
            QMessageBox.warning(self, "Ошибка", f"Не удалось открыть {port}:\n{e}")

    def load_data_txt(self):
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    lines = [line.strip() for line in f.readlines()]
                if len(lines) >= 2:
                    src = lines[1]
                    if src.isdigit():
                        self.radio_cam.setChecked(True)
                        idx = int(src)
                        if 0 <= idx < self.combo_cam.count():
                            self.combo_cam.setCurrentIndex(idx)
                    else:
                        self.radio_file.setChecked(True)
                        self.txt_file.setText(src)
            except Exception:
                pass

    def save_data_txt(self, port: str, source: str):
        try:
            with open(self.data_file, "w", encoding="utf-8") as f:
                f.write(f"{port}\n{source}\n")
        except Exception:
            pass

    # -------------------------------------------------------------
    # Управление детекцией
    # -------------------------------------------------------------
    def start_detection(self):
        if self.worker and self.worker.isRunning():
            return

        # Источник
        if self.radio_cam.isChecked():
            source = self.combo_cam.currentIndex()
            src_str = str(source)
        else:
            source = self.txt_file.text().strip()
            if not source:
                # Дефолтный fallback на in3.mp4 если есть
                in3 = os.path.join(self.base_dir, "in3.mp4")
                source = in3 if os.path.exists(in3) else 0
            src_str = str(source)

        alarm_enabled = self.chk_alarm_enable.isChecked()
        port = self.combo_ports.currentData() or "COM5"

        # Сохранение в data.txt
        self.save_data_txt(port, src_str)

        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.btn_mute.setEnabled(alarm_enabled)
        self.lbl_head_status.setText("● ДЕТЕКЦИЯ АКТИВНА")
        self.lbl_head_status.setStyleSheet("color: #00D2FF; font-weight: 700; font-size: 11px;")

        self.worker = DetectionWorker(
            source=source,
            alarm_enabled=alarm_enabled,
            port=port,
            auto_foreground=self.chk_foreground.isChecked()
        )
        self.worker.posture_changed.connect(self.on_posture_changed)
        self.worker.log_signal.connect(self.log_message)
        self.worker.finished_signal.connect(self.on_detection_finished)
        self.worker.start()

    def on_posture_changed(self, posture: str):
        if posture == "Lying down":
            self.set_alarm_state(True)
        else:
            self.set_alarm_state(False)

    def set_alarm_state(self, is_alarm: bool):
        self.alarm_active = is_alarm
        if is_alarm:
            self.blink_state = True
            self.lbl_alarm_status.setText("🚨 ТРЕВОГА: ПАДЕНИЕ ЗАФИКСИРОВАНО!")
            self.lbl_alarm_status.setStyleSheet("""
                background-color: #E60023; color: #FFFFFF; border: 1px solid #FF5C5C;
                border-radius: 6px; padding: 6px; font-weight: 800; font-size: 11px;
            """)
        else:
            self.lbl_alarm_status.setText("● НОРМА: ТРЕВОГИ НЕТ")
            self.lbl_alarm_status.setStyleSheet("""
                background-color: #0E2419; color: #00E676; border: 1px solid #1A4D33;
                border-radius: 6px; padding: 6px; font-weight: 700; font-size: 11px;
            """)

    def stop_detection(self):
        if self.worker and self.worker.isRunning():
            self.log_message("Остановка детекции...", "warning")
            self.worker.stop()

    def on_detection_finished(self):
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.btn_mute.setEnabled(False)
        self.lbl_head_status.setText("● ГОТОВ К ЗАПУСКУ")
        self.lbl_head_status.setStyleSheet("color: #00E676; font-weight: 700; font-size: 11px;")
        self.set_alarm_state(False)
        self.worker = None

    def emergency_mute(self):
        if self.worker and self.worker.isRunning():
            self.worker.send_safe_now()
            self.set_alarm_state(False)
        else:
            port = self.combo_ports.currentData()
            if port and port != "NONE":
                try:
                    s = serial.Serial(port, 9600, timeout=0.8)
                    s.write(b"safe\n")
                    s.close()
                    self.set_alarm_state(False)
                    self.log_message("Команда 'safe' отправлена в Arduino.", "success")
                except Exception as e:
                    self.log_message(f"Ошибка сброса: {e}", "error")

    def log_message(self, message: str, level: str = "normal"):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        color_map = {
            "info": "#00C6FF",
            "success": "#00E676",
            "warning": "#FFB800",
            "error": "#FF4D4D",
            "alarm": "#FF3B30",
            "normal": "#CBD5E1"
        }
        color = color_map.get(level, "#CBD5E1")
        self.txt_console.append(f'<span style="color:#555E72;">[{timestamp}]</span> <span style="color:{color};">{message}</span>')

    def closeEvent(self, event):
        """Гарантированная остановка потока и закрытие окон при выходе."""
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(1200)
        cv2.destroyAllWindows()
        event.accept()


def main():
    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"
    app = QApplication(sys.argv)
    app.setApplicationName("Safe Guard Vision")
    app.setStyle("Fusion")
    launcher = SafeGuardLauncher()
    launcher.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
