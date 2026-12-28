# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

import mediapipe
from PyInstaller.utils.hooks import (
    collect_submodules,
    collect_dynamic_libs,
    collect_data_files,
)

block_cipher = None
factory_profile = (Path(SPECPATH) / '.github/scripts/factory-profile.txt').read_text(encoding='utf-8').splitlines()

# -------------------------------------------------
# MediaPipe: critical collections
# -------------------------------------------------
mp_hiddenimports = collect_submodules("mediapipe.tasks")

mp_binaries = collect_dynamic_libs("mediapipe")

mp_datas = collect_data_files(
    "mediapipe",
    includes=[
        "tasks/**",
        "modules/**",
    ],
)

# -------------------------------------------------
# Analysis
# -------------------------------------------------
app = Analysis(
    ['run_app.py'],
    pathex=[],
    binaries=[
        *mp_binaries,
    ],
    datas=[
        # MediaPipe data (tasks + modules)
        *mp_datas,

        ('assets', 'assets'),
        # Only the factory profile belongs in the release.
        *((source, Path(source).parent.as_posix()) for source in factory_profile),

        # CustomTkinter
        *collect_data_files('customtkinter'),
    ],
    hiddenimports=[
        *mp_hiddenimports,
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# -------------------------------------------------
# PYZ
# -------------------------------------------------
pyz_app = PYZ(
    app.pure,
    app.zipped_data,
    cipher=block_cipher
)

# -------------------------------------------------
# EXE
# -------------------------------------------------
exe_app = EXE(
    pyz_app,
    app.scripts,
    [],
    exclude_binaries=True,
    name='run_app',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# -------------------------------------------------
# COLLECT (onedir)
# -------------------------------------------------
coll = COLLECT(
    exe_app,
    app.binaries,
    app.zipfiles,
    app.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='project_gameface',
)

# Use the planned COLLECT entries so files added to the output directory are excluded.
bundle_paths = sorted(
    (Path(destination) if kind in {'EXECUTABLE', 'PKG'} else Path(coll.contents_directory) / destination).as_posix()
    for destination, _, kind in coll.toc
    if kind != 'DEPENDENCY'
)
(Path(DISTPATH) / 'windows-bundle-files.txt').write_text('\n'.join(bundle_paths) + '\n', encoding='utf-8')
