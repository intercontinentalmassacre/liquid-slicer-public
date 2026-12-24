"""Build the native Windows x64 desktop ZIP on a Linux build host."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

WINDOWS = Path(__file__).resolve().parent
ROOT = WINDOWS.parents[1]


OUT = ROOT / 'target/windows-native'
CHROME_VERSION = '158.0.8127.107'
CHROME_SHA256 = '8d16d67cab7cd6a45a90af8cb56446c02afad7e5d6f2e3741f026054607b7de8'


def browser():
    url = f'https://storage.googleapis.com/chrome-for-testing-public/{CHROME_VERSION}/win64/chrome-headless-shell-win64.zip'
    archive = OUT / 'cache' / f'chrome-headless-shell-{CHROME_VERSION}-win64.zip'
    if not archive.exists():
        partial = archive.with_suffix('.tmp')
        try:
            with urlopen(url, timeout=90) as response, partial.open('wb') as target:
                shutil.copyfileobj(response, target)
            with partial.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != CHROME_SHA256:
                    raise ValueError('Chrome for Testing ZIP checksum mismatch')
            partial.replace(archive)
        finally:
            partial.unlink(missing_ok=True)
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != CHROME_SHA256:
            raise ValueError(f'Chrome for Testing ZIP checksum mismatch: {archive}')
    with ZipFile(archive) as source:
        source.extractall(OUT / 'browser')


def build(reuse):
    (OUT / 'cache').mkdir(parents=True, exist_ok=True)
    runtime = OUT / 'runtime'
    if not reuse:
        subprocess.run([sys.executable, WINDOWS / 'native-runtime/build-runtime.py'], check=True)
        subprocess.run([sys.executable, WINDOWS / 'native-cad/build.py', runtime / 'cad', OUT / 'cache/cad'], check=True)
    for binary in (runtime / 'bin/python.exe', runtime / 'cad/python.exe'):
        if not binary.is_file():
            raise SystemExit(f'Missing native dependency: {binary}')
    browser()
    target = 'x86_64-pc-windows-gnu'
    subprocess.run(['cargo', 'build', '--locked', '--release', '--target', target,
                    '--target-dir', ROOT / 'target'], cwd=ROOT, check=True)
    app = OUT / 'app'
    app.mkdir(exist_ok=True)
    for src in (ROOT / 'desktop').glob('*.py'):
        if src.name != 'build_assets.py':
            shutil.copyfile(src, app / src.name)
    (app / 'windows').mkdir(exist_ok=True)
    shutil.copyfile(WINDOWS / 'webview.py', app / 'windows/webview.py')
    for name in ('printers.json', 'resins.json', 'liquid-slicer-yaru.png'):
        shutil.copyfile(ROOT / 'desktop' / name, app / name)
    for name in ('LICENSE', 'THIRD_PARTY.md'):
        shutil.copyfile(ROOT / name, app / name)
    (app / 'docs/examples').mkdir(parents=True, exist_ok=True)
    for name in ('liquidmodel.md', 'liquidmodel.schema.json', 'examples/two-hole-plate.liquidmodel', 'examples/hole-row.liquidmodel',
                 'examples/bolt-circle.liquidmodel'):
        shutil.copyfile(ROOT / 'docs' / name, app / 'docs' / name)
    subprocess.run([sys.executable, ROOT / 'desktop/build_assets.py', app / 'desktop.html'], check=True)
    shutil.copyfile(ROOT / 'target' / target / 'release/liquid-slicer-engine.exe', app / 'liquid-slicer-engine.exe')
    gui = OUT / 'Liquid Slicer.exe'
    linker = os.environ.get('CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER', 'x86_64-w64-mingw32-gcc')
    resources = OUT / 'launcher-resources.o'
    subprocess.run(['x86_64-w64-mingw32-windres', '--preprocessor', linker,
                    '--preprocessor-arg=-E', '--preprocessor-arg=-xc', '--preprocessor-arg=-DRC_INVOKED',
                    'native-launcher.rc', '-O', 'coff', '-o', resources], cwd=WINDOWS, check=True)
    subprocess.run(['rustc', '--edition=2024', '--target', target, '-C', 'opt-level=s',
                    '-C', 'strip=symbols', '-C', f'linker={linker}', '-C', f'link-arg={resources}',
                    WINDOWS / 'native-launcher.rs', '-o', gui], check=True)

    def source_filter(entry):
        if '__pycache__' in Path(entry.name).parts or entry.name.endswith('.pyc'):
            return None
        return entry

    with tarfile.open(app / 'source.tar.gz', 'w:gz') as archive:
        for name in ('Cargo.toml', 'Cargo.lock', 'LICENSE', 'THIRD_PARTY.md', 'README.md',
                     'src', 'desktop', 'tests', 'docs', 'install.sh'):
            archive.add(ROOT / name, name, filter=source_filter)
    version = tomllib.loads((ROOT / 'Cargo.toml').read_text(encoding='utf-8'))['package']['version']
    name = f'Liquid-Slicer-{version}-windows-x64-native'
    dest = ROOT / 'target/windows'
    dest.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest) as work:
        bundle = Path(work) / f'{name}.zip'
        with ZipFile(bundle, 'w', ZIP_DEFLATED, compresslevel=3) as archive:
            archive.write(gui, f'{name}/{gui.name}')
            archive.write(WINDOWS / 'README-native.txt', f'{name}/README.txt')
            for folder in (runtime, OUT / 'browser', app):
                for path in sorted(folder.rglob('*')):
                    if path.is_file() and '__pycache__' not in path.parts:
                        archive.write(path, f'{name}/{path.relative_to(OUT).as_posix()}')
        bundle.replace(dest / bundle.name)
    print(dest / f'{name}.zip')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse-runtime', action='store_true', help='Reuse the previously built native GTK and CAD runtimes')
    build(parser.parse_args().reuse_runtime)
