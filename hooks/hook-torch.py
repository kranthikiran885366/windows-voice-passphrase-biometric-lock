"""Minimal PyInstaller hook for torch.

The hook shipped with ``pyinstaller-hooks-contrib`` calls
``collect_submodules("torch")``. That imports every torch subpackage in an
isolated child process, which takes 20+ minutes on Windows and can hang
indefinitely.

VoxLock only uses torch for ECAPA inference, so the modules that are
actually imported are found by normal static analysis. Only torch's native
libraries are collected here; its headers, CMake files, and test data are not
needed at runtime.
"""

from PyInstaller.utils.hooks import collect_dynamic_libs

module_collection_mode = "pyz+py"

datas = []

binaries = collect_dynamic_libs("torch")

hiddenimports = []
