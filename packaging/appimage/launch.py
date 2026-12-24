"""Run only bundled Python code, without user site packages or .pth files."""
from pathlib import Path
import runpy
import sys

lib = Path(__file__).resolve().parent
app = lib / 'liquid-slicer'
sys.path[:0] = [str(app), str(lib / 'packages')]
if sys.argv[1:] == ['--self-test']:
    sys.argv[1:] = [str(app)]
    runpy.run_path(str(lib / 'smoke_desktop_runtime.py'), run_name='__main__')
else:
    runpy.run_path(str(app / 'liquid_slicer.py'), run_name='__main__')
