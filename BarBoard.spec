# -*- mode: python ; coding: utf-8 -*-
# // BarBoard PyInstaller spec — one-file build //
# // Bundles templates/, static/ (incl. fonts) as read-only resources //
# // read at runtime via resource_path() / sys._MEIPASS in app.py //

a = Analysis(
    ['launcher.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('templates', 'templates'),
        ('static', 'static'),
    ],
    hiddenimports=[
        'cli',   # // imported inside launcher.main() for --reset-password //
        'flask_talisman',
        'flask_limiter',
        'flask_limiter.util',
        'werkzeug.middleware.proxy_fix',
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
    name='BarBoard',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
