# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['tools\\remote_control_agent.py'],
    pathex=['tools'],
    binaries=[],
    datas=[],
    hiddenimports=[
        'uia_capturer',
        'comtypes',
        'comtypes.client',
        'comtypes.automation',
        'comtypes.safearray',
        'comtypes.typeinfo',
        'comtypes.stream',
    ],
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
    name='DCM_RemoteAgent',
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
)
