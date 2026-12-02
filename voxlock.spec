# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the VoxLock desktop app.

Build with:
    python -m PyInstaller --noconfirm voxlock.spec

The result is a one-folder distribution in ``dist/VoxLock``. The pretrained
speaker model (~85 MB) and the default configuration are bundled read-only;
writable state (profiles, audit log, lockout state) is created next to the
executable at first run.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

# On Windows, PyInstaller imports every collected package in an isolated
# subprocess to record DLL search paths added at import time. Importing torch,
# torchaudio, or sympy in that subprocess takes 20+ minutes on this Windows
# build (Windows Defender scans the multi-hundred-megabyte torch DLLs on every
# import), and sentencepiece crashes it outright with 0xC0000005. The native
# libraries those packages need are already collected by hooks/hook-torch.py,
# so filter them out of that import pass.
import PyInstaller.building.build_main as _pyi_build_main

_SLOW_IMPORT_PACKAGES = {"torch", "torchaudio", "sentencepiece", "sympy"}
_original_find_binary_dependencies = _pyi_build_main.find_binary_dependencies


def _find_binary_dependencies(binaries, import_packages, symlink_suppression_patterns):
    filtered = [
        package
        for package in import_packages
        if package.split(".", 1)[0] not in _SLOW_IMPORT_PACKAGES
    ]
    return _original_find_binary_dependencies(
        binaries, filtered, symlink_suppression_patterns
    )


_pyi_build_main.find_binary_dependencies = _find_binary_dependencies

ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "config" / "system_config.json"), "config"),
    (str(ROOT / "windows" / "app_icon.ico"), "windows"),
    (str(ROOT / "licenses" / "LGPL-3.0.txt"), "licenses"),
    (str(ROOT / "licenses" / "GPL-3.0.txt"), "licenses"),
    (
        str(ROOT / "ai_models" / "pretrained" / "spkrec-ecapa-voxceleb"),
        "ai_models/pretrained/spkrec-ecapa-voxceleb",
    ),
]

# SpeechBrain loads its YAML/checkpoint files from disk at runtime.
datas += collect_data_files("speechbrain")

# Only the modules used by the speaker-verification path. Do not enumerate all
# of SpeechBrain: its optional integrations pull TensorFlow, Transformers, DVC,
# and other multi-gigabyte packages into the build.
hiddenimports = [
    # pywin32's win32crypt is imported dynamically for DPAPI.
    "win32crypt",
    # Leaf modules used by the ECAPA inference path. Do not list packages here:
    # PyInstaller recursively imports every submodule of a package-level hidden
    # import, which pulls optional integrations and can take 20+ minutes.
    "speechbrain.inference.speaker",
    "speechbrain.inference.interfaces",
    "speechbrain.utils.fetching",
    "speechbrain.utils.parameter_transfer",
    "speechbrain.utils.checkpoints",
    "speechbrain.utils.quirks",
    "speechbrain.utils.importutils",
    "speechbrain.processing.features",
    "speechbrain.processing.signal_processing",
    "speechbrain.lobes.models.ECAPA_TDNN",
    "speechbrain.nnet.containers",
    "speechbrain.nnet.normalization",
]

# Experimental modules are not part of the product path and are intentionally
# excluded to keep the installer small.
excludes = [
    # The GUI is PySide6 (LGPL). Do not pull in other bindings.
    "PyQt5",
    "PyQt6",
    "tkinter",
    "tensorflow",
    "keras",
    "cv2",
    "matplotlib",
    "sklearn",
    "pandas",
    "twilio",
    "win10toast",
    "OpenGL",
    "pyttsx3",
    "torchvision",
    "torchaudio",
    "onnxruntime",
    "h5py",
    "transformers",
    "datasets",
    "accelerate",
    "dvc",
    "av",
    "nltk",
    "timm",
    "zmq",
    "uvicorn",
    "fastapi",
    "flask",
    "IPython",
    "notebook",
    "jupyter",
    # Optional SpeechBrain/Torch integrations. ECAPA inference does not use
    # them, and importing sentencepiece crashes the PyInstaller child process
    # on this Windows build (0xC0000005).
    "sentencepiece",
    "gradio",
    "gradio_client",
    "openai",
    "pydub",
    "tensorboard",
    "torch.utils.tensorboard",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(ROOT / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
    # SpeechBrain's ``__init__.py`` calls ``lazy_export_all``, which scans its
    # own package directories with ``os.listdir``. With the default PYZ
    # collection those directories do not exist on disk in the frozen build, so
    # every import fails with WinError 3. Ship SpeechBrain as loose .py files.
    module_collection_mode={"speechbrain": "py"},
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VoxLock",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(ROOT / "windows" / "app_icon.ico")],
    version=str(ROOT / "windows" / "version_info.txt"),
    contents_directory=".",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="VoxLock",
)
