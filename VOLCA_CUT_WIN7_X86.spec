# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, collect_submodules
from pathlib import Path

ROOT = Path(SPECPATH)
datas = [
    (str(ROOT / 'azure-theme'), 'azure-theme'),
    (str(ROOT / 'volca_icon.png'), '.'),
    (str(ROOT / 'volca_icon.ico'), '.'),
    (str(ROOT / 'volca_double_v.ico'), '.'),
    (str(ROOT / 'volca_logo.png'), '.'),
    (str(ROOT / 'materiaux.csv'), '.'),
    (str(ROOT / 'tailles_feuilles.json'), '.'),
    (str(ROOT / 'outils_cnc.json'), '.'),
    (str(ROOT / 'panneaux_exemple.csv'), '.'),
]
binaries = []
hiddenimports = [
    'tkinter', 'tkinter.ttk', 'tkinter.filedialog', 'tkinter.messagebox',
    'matplotlib.backends.backend_tkagg', 'mpl_toolkits.mplot3d',
    'shapely', 'ezdxf', 'PIL',
]
for package in ('matplotlib', 'numpy', 'shapely', 'ezdxf'):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ['main.py'], pathex=[str(ROOT)], binaries=binaries, datas=datas,
    hiddenimports=hiddenimports, hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['pytest', 'IPython', 'notebook'], noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [], name='VOLCA_CUT',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, disable_windowed_traceback=False,
    icon=str(ROOT / 'volca_icon.ico'),
)
