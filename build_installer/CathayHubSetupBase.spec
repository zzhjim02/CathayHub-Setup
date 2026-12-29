# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:\\Users\\zzhjim\\WorkBuddy\\2026-12-27-23-43-58\\_CathayHub-Setup\\hub_wizard.py'],
    pathex=[],
    binaries=[],
    datas=[('C:\\Users\\zzhjim\\WorkBuddy\\2026-12-27-23-43-58\\_CathayHub-Setup\\assets\\7za.exe', '.'), ('C:\\Users\\zzhjim\\WorkBuddy\\2026-12-27-23-43-58\\_CathayHub-Setup\\version.json', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='CathayHubSetupBase',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:\\Users\\zzhjim\\WorkBuddy\\2026-12-27-23-43-58\\_CathayHub-Setup\\assets\\hub_icon.ico'],
)
