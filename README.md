# SafeGuardVision

[Скачать готовый EXE для Windows x64](https://github.com/glebas2310/SafeGuardVision/releases/download/windows-dark/SafeGuardVision-Dark.exe)

SafeGuardVision — приложение для Windows с тёмным интерфейсом. Оно анализирует видео с камеры или из файла через MediaPipe Pose, показывает тревоги при распознавании положения лёжа и ведёт журнал событий. Arduino можно подключить через COM-порт.

## Быстрый запуск

В папке проекта на Windows x64 с Python 3.12 x64 выполните:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe launcher.py
```

На вкладке **Источник** выберите камеру или видеофайл и нажмите **Запустить**.

## Сборка EXE

После создания окружения выполните:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm SafeGuardVision.spec
```

Запустите `dist\SafeGuardVision.exe`. Для переноса настроек положите существующий `data.txt` рядом с EXE.
