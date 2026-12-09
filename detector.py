"""Поток анализа видео и обмена с Arduino. ML загружается при старте сеанса."""
import ctypes
import threading

import serial
from PyQt6.QtCore import QThread, pyqtSignal


class DetectionWorker(QThread):
    ready = pyqtSignal()
    posture_changed = pyqtSignal(str)
    log_signal = pyqtSignal(str, str)
    failed = pyqtSignal(str)
    connected = pyqtSignal(bool)

    def __init__(self, source, alarm_enabled, port, auto_foreground):
        super().__init__()
        self.source = source
        self.alarm_enabled = alarm_enabled
        self.port = port
        self.auto_foreground = auto_foreground
        self.stopping = threading.Event()
        self.serial_lock = threading.Lock()
        self.arduino = None

    def run(self):
        try:
            self.analyze()
        except Exception as error:
            message = str(error) or type(error).__name__
            self.log_signal.emit(message, "error")
            self.failed.emit(message)

    def analyze(self):
        self.log_signal.emit("Загрузка MediaPipe Pose…", "info")
        import cv2
        import mediapipe as mp

        if self.stopping.is_set():
            return
        source = self.source
        is_camera = isinstance(source, int)
        stream = cv2.VideoCapture(source)
        try:
            if not stream.isOpened():
                raise RuntimeError(f"Не удалось открыть источник: {source}")
            with mp.solutions.pose.Pose(static_image_mode=False, min_detection_confidence=0.5,
                                        min_tracking_confidence=0.5) as pose:
                self.connect_alarm()
                if not self.stopping.is_set():
                    self.read_frames(cv2, mp, stream, pose, is_camera)
        finally:
            try:
                self.disconnect_alarm()
            finally:
                stream.release()
                cv2.destroyAllWindows()
                self.log_signal.emit("Сеанс завершён.", "info")

    def connect_alarm(self):
        if not self.alarm_enabled or self.stopping.is_set():
            return
        if self.port == "NONE":
            self.log_signal.emit("Нет COM-порта. Работает только видеоанализ.", "warning")
            return
        try:
            self.arduino = serial.Serial(self.port, 9600, timeout=1.0, write_timeout=1.0)
        except serial.SerialException as error:
            self.log_signal.emit(f"Сигнализация недоступна ({self.port}): {error}", "warning")
            return
        if not self.stopping.wait(1.5):
            self.connected.emit(True)
            self.log_signal.emit(f"Arduino подключена к {self.port}.", "success")

    def read_frames(self, cv2, mp, stream, pose, is_camera):
        window = "SafeGuardVision - Video"
        first_frame = True
        focused = False
        rewound = False
        last_command = None
        last_observation = None
        drawing = mp.solutions.drawing_utils
        skeleton = mp.solutions.pose
        while not self.stopping.is_set():
            ok, frame = stream.read()
            if not ok or frame is None:
                if is_camera:
                    raise RuntimeError("Камера перестала передавать кадры.")
                if rewound or not stream.set(cv2.CAP_PROP_POS_FRAMES, 0):
                    raise RuntimeError("Не удалось прочитать видеокадр.")
                rewound = True
                continue
            rewound = False
            frame = cv2.resize(frame, (640, 480))
            results = pose.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            posture = "Unknown"
            if results.pose_landmarks:
                drawing.draw_landmarks(frame, results.pose_landmarks, skeleton.POSE_CONNECTIONS,
                                       drawing.DrawingSpec(color=(0, 255, 0), thickness=2, circle_radius=2),
                                       drawing.DrawingSpec(color=(0, 0, 255), thickness=2))
                points = results.pose_landmarks.landmark
                index = skeleton.PoseLandmark
                shoulder_y = (points[index.LEFT_SHOULDER].y + points[index.RIGHT_SHOULDER].y) / 2
                hip_y = (points[index.LEFT_HIP].y + points[index.RIGHT_HIP].y) / 2
                falling = abs(shoulder_y - hip_y) < 0.1
                posture = "Lying down" if falling else "Standing"
                cv2.rectangle(frame, (0, 0), (640, 36), (39, 48, 176) if falling else (65, 105, 45), -1)
                cv2.putText(frame, "FALL ALERT" if falling else "Standing", (16, 25),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.imshow(window, frame)
            if first_frame:
                first_frame = False
                self.ready.emit()
            if self.auto_foreground and not focused:
                user32 = ctypes.windll.user32
                hwnd = user32.FindWindowW(None, window)
                if hwnd:
                    user32.ShowWindow(hwnd, 9)
                    for z in (-1, -2):
                        user32.SetWindowPos(hwnd, z, 0, 0, 0, 0, 3)
                    user32.SetForegroundWindow(hwnd)
                    focused = True
            if posture != last_observation:
                self.posture_changed.emit(posture)
                last_observation = posture
            # Потеря ориентиров не должна сбрасывать аппаратную тревогу.
            if posture != "Unknown" and posture != last_command:
                last_command = posture
                self.send_command(b"danger\n" if posture == "Lying down" else b"safe\n")
            if cv2.waitKey(20) & 0xFF in (ord('q'), 27):
                break
            try:
                if cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                    break
            except cv2.error:
                break

    def send_command(self, command):
        with self.serial_lock:
            if self.arduino is None:
                return False
            try:
                self.arduino.write(command)
                self.arduino.flush()
            except serial.SerialException as error:
                self.log_signal.emit(f"Ошибка передачи: {error}", "error")
                return False
        self.log_signal.emit(f"Передана команда {command.decode().strip()}.",
                             "alarm" if command == b"danger\n" else "info")
        return True

    def send_safe_now(self):
        return self.send_command(b"safe\n")

    def disconnect_alarm(self):
        if self.arduino is not None:
            try:
                self.send_safe_now()
            finally:
                with self.serial_lock:
                    self.arduino.close()
                    self.arduino = None
                self.connected.emit(False)

    def stop(self):
        self.stopping.set()
