"""Package the Windows launchers, Windows engine and full offline editor runtime."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


ROOT = Path(__file__).resolve().parents[2]
WINDOWS = ROOT / "desktop" / "windows"
TARGET = "x86_64-pc-windows-" + ("msvc" if os.name == "nt" else "gnu")


def compile_gui(compiler, source, output, resources):
    subprocess.run([
        compiler, "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
        "/codepage:65001", "/reference:System.Drawing.dll", "/reference:System.Windows.Forms.dll",
        "/win32manifest:desktop/windows/LiquidSlicer.manifest",
        "/win32icon:desktop/windows/LiquidSlicer.ico", f"/out:{output}", *resources,
        WINDOWS / source,
    ], cwd=ROOT, check=True)


def add_sources(archive):
    for name in ("Cargo.toml", "Cargo.lock", "LICENSE", "THIRD_PARTY.md", "README.md", "install.sh"):
        archive.write(ROOT / name, name)
    for folder in ("src", "desktop", "tests", "docs"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and not path.name.endswith("~"):
                archive.write(path, path.relative_to(ROOT))


def build(runtime):
    if not runtime.is_file():
        raise SystemExit(f"Build the WSL runtime first (see README.md), or pass --runtime PATH. Missing: {runtime}")
    compiler = os.environ.get("CSC") or shutil.which("csc")
    if not compiler and os.name == "nt":
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not compiler or not shutil.which(compiler):
        raise SystemExit("Set CSC to a .NET Framework C# compiler (csc) or add csc to PATH.")

    target_dir = ROOT / "target"
    subprocess.run(["cargo", "build", "--release", "--locked", "--target", TARGET,
                    "--target-dir", target_dir], cwd=ROOT, check=True)
    engine = target_dir / TARGET / "release" / "liquid-slicer-engine.exe"
    version = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["package"]["version"]
    release = f"Liquid-Slicer-{version}-windows-x64-full"
    dist = target_dir / "windows"
    dist.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dist) as work:
        work = Path(work)
        with runtime.open("rb") as stream:
            image_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        identity = work / "rootfs.id"
        identity.write_text(f"{version}-{image_hash[:16]}", encoding="ascii")
        gui = work / "Liquid Slicer.exe"
        compile_gui(compiler, "WslLauncher.cs", gui, [f"/resource:{identity},liquid-slicer-rootfs.id"])
        simple_gui = work / "Liquid Slicer STL.exe"
        compile_gui(compiler, "LiquidSlicer.cs", simple_gui, ["/reference:System.Web.Extensions.dll",
                     "/resource:desktop/printers.json,printers.json"])

        source = work / "source.zip"
        with ZipFile(source, "w", ZIP_DEFLATED) as archive:
            add_sources(archive)
        bundle = work / f"{release}.zip"
        with ZipFile(bundle, "w", ZIP_DEFLATED) as archive:
            for path in (gui, simple_gui, engine, WINDOWS / "README.txt", ROOT / "LICENSE",
                         ROOT / "THIRD_PARTY.md", source):
                archive.write(path, f"{release}/{path.name}")
            archive.write(runtime, f"{release}/liquid-slicer-rootfs.tar.gz", compress_type=ZIP_STORED)
        bundle.replace(dist / bundle.name)
    print(dist / bundle.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=ROOT / "target/windows-runtime/rootfs.tar.gz")
    build(parser.parse_args().runtime)
