# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['src/main.py'],
    pathex=['.'],
    binaries=[],
    datas=[('icon/RecR_icon_B2_radio_wave.ico', 'icon')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 未使用の大きな依存を除外してexeサイズを抑える:
    # PillowのAVIF対応とフォント描画(どちらも未使用)。numpy はCM指紋の作成とCMチャプター付け（utils/cm_fingerprint.py・utils/cm_detect.py）で使う
    excludes=['PIL._avif', 'PIL.AvifImagePlugin', 'PIL._imagingft'],
    noarchive=False,
    optimize=0,
)
# sounddevice は64bit版の libportaudio64bit.dll だけを使う。32bit版・ARM版と、
# Steinberg の ASIO を組み込んだ版（*-asio.dll。環境変数 SD_ENABLE_ASIO のときだけ使う）は入れない
a.binaries = [
    b for b in a.binaries
    if not ('portaudio-binaries' in b[0]
            and not b[0].replace('\\', '/').endswith('/libportaudio64bit.dll'))
]
a.datas = [d for d in a.datas if not d[0].endswith('libportaudio.dylib')]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='RecR',
    icon='icon/RecR_icon_B2_radio_wave.ico',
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
