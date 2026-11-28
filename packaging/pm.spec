# PyInstaller build for Windows: one folder, no console window.
# Run from the repo root:  pyinstaller packaging/pm.spec --noconfirm
import os
from PyInstaller.utils.hooks import collect_dynamic_libs

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
datas = [(os.path.join(ROOT, "pm", "icon.png"), "pm"), (os.path.join(ROOT, "pm", "icon.ico"), "pm"),
         (os.path.join(ROOT, "pm", "data", "PC01.pmset"), os.path.join("pm", "data"))]
binaries = collect_dynamic_libs("rtmidi")

a = Analysis([os.path.join(ROOT, "run_pm.py")], pathex=[ROOT], binaries=binaries, datas=datas,
             hiddenimports=["rtmidi", "mido", "mido.backends.rtmidi"],
             excludes=["tkinter", "matplotlib", "numpy", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PatternManager", console=False,
          icon=os.path.join(ROOT, "pm", "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="PatternManager")
