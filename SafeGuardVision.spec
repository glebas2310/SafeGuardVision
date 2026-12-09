# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

# Resources read by the default CPU Pose graph (model_complexity=1).
pose_files = {
    "modules/pose_landmark/pose_landmark_cpu.binarypb",
    "modules/pose_landmark/pose_landmark_full.tflite",
    "modules/pose_detection/pose_detection.tflite",
}
a = Analysis(
    ["launcher.py"],
    datas=[("console.qss", ".")] + collect_data_files("mediapipe", includes=sorted(pose_files)),
    binaries=collect_dynamic_libs("mediapipe"),
    # Optional training/conversion and scientific plotting paths, unused by Pose inference.
    excludes=["jax", "jaxlib", "scipy"],
    hooksconfig={"matplotlib": {"backends": ["Agg"]}},
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="SafeGuardVision",
          console=False, upx=False)
