#!/usr/bin/env python3
"""Build a relocatable Windows GTK runtime from pinned MSYS2 packages and wheels."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import zipfile


HERE = Path(__file__).resolve().parent
LOCK = HERE / "packages.lock.json"
INSTALLED_LOCK = "gtk-packages.lock.json"
BASE = "https://repo.msys2.org/mingw/ucrt64/"
PREFIX = "mingw-w64-ucrt-x86_64-"
# The manifold package links to TBB even when its dependency metadata omits it.
ROOT_PACKAGES = ("libadwaita", "python-gobject", "python-numpy", "librsvg", "manifold", "tbb",
                 "ttf-dejavu")
WHEELS = {"PyOpenGL": "3.1.10", "trimesh": "4.12.2", "websockets": "16.0"}


def download(url, output):
    with urlopen(url, timeout=60) as response, output.open("wb") as target:
        shutil.copyfileobj(response, target)


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def records(database):
    raw = subprocess.check_output(["tar", "-xOf", database], text=True)
    by_name = {}
    providers = {}
    for entry in re.split(r"(?=^%FILENAME%$)", raw, flags=re.MULTILINE):
        if not entry.strip():
            continue
        fields = {}
        for block in entry.strip().split("\n\n"):
            key, *values = block.splitlines()
            fields[key.strip("%")] = values
        name = fields["NAME"][0]
        by_name[name] = fields
        for provide in fields.get("PROVIDES", []):
            providers.setdefault(re.split(r"[<=>]", provide, maxsplit=1)[0], []).append(name)
    return by_name, providers


def resolve(cache):
    database = cache / "ucrt64.db"
    download(BASE + "ucrt64.db", database)
    packages, providers = records(database)
    selected = {}
    pending = [PREFIX + name for name in ROOT_PACKAGES]
    while pending:
        requirement = pending.pop()
        name = re.split(r"[<=>]", requirement, maxsplit=1)[0]
        if name not in packages:
            options = providers.get(name, [])
            if len(options) != 1:
                raise RuntimeError(f"Expected a single provider for {requirement}: {options}")
            name = options[0]
        if name in selected:
            continue
        fields = packages[name]
        selected[name] = {"url": BASE + fields["FILENAME"][0],
                          "sha256": fields["SHA256SUM"][0]}
        pending.extend(fields.get("DEPENDS", ()))

    wheel_urls = {}
    for name, version in WHEELS.items():
        with urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60) as response:
            files = json.load(response)["urls"]
        (wheel,) = [file for file in files if file["filename"].endswith("-py3-none-any.whl")]
        wheel_urls[name] = {"url": wheel["url"], "sha256": wheel["digests"]["sha256"]}
    LOCK.write_text(json.dumps({"packages": selected, "wheels": wheel_urls},
                               sort_keys=True, indent=2) + "\n", encoding="utf-8")


def fetch(cache, entry):
    url = entry["url"]
    file = cache / url.rsplit("/", 1)[1]
    expected = entry["sha256"]
    if file.exists() and checksum(file) == expected:
        return file
    temporary = file.with_name(file.name + ".partial")
    try:
        download(url, temporary)
        if checksum(temporary) != expected:
            raise RuntimeError(f"SHA-256 mismatch: {url}")
        temporary.replace(file)
    finally:
        temporary.unlink(missing_ok=True)
    return file


def install_packages(stage, archives):
    for archive in archives:
        subprocess.run(["tar", "--extract", "--file", archive, "--directory", stage,
                        "--strip-components=1", "--exclude=ucrt64/include",
                        "--exclude=ucrt64/lib/*.a", "--exclude=ucrt64/lib/pkgconfig",
                        "--exclude=ucrt64/lib/cmake", "--exclude=ucrt64/share/gir-1.0",
                        "--exclude=ucrt64/share/man", "--exclude=ucrt64/share/gtk-doc",
                        "--exclude=ucrt64/share/doc", "--exclude=*/__pycache__/*"], check=True)


def enable_utf8_code_page(executable):
    # Fontconfig uses Win32 ANSI file APIs even inside Python's UTF-8 mode.
    image = executable.read_bytes()
    (manifest,) = re.findall(rb"<\?xml[^>]+>\s*<assembly .*?</assembly>", image, re.DOTALL)
    if b"activeCodePage" in manifest:
        if b">UTF-8</activeCodePage>" not in manifest:
            raise RuntimeError("The Windows Python manifest uses a different active code page")
        return
    compact = re.sub(rb"<!--.*?-->", b"", manifest, flags=re.DOTALL)
    compact = re.sub(rb">\s+<", b"><", compact)
    code_page = (b'<activeCodePage xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings">'
                 b'UTF-8</activeCodePage>')
    if compact.count(b"</windowsSettings>") != 1:
        raise RuntimeError("The Windows Python manifest has no unique windowsSettings element")
    updated = compact.replace(b"</windowsSettings>", code_page + b"</windowsSettings>")
    if len(updated) > len(manifest):
        raise RuntimeError("The UTF-8 manifest does not fit the existing Windows PE resource")
    executable.write_bytes(image.replace(manifest, updated.ljust(len(manifest)), 1))


def build(output, cache):
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    packages = list(lock["packages"].values())
    wheels = list(lock["wheels"].values())

    def cached(entry):
        return fetch(cache, entry)

    with ThreadPoolExecutor(max_workers=8) as pool:
        archives = list(pool.map(cached, packages + wheels))
    with tempfile.TemporaryDirectory(prefix="gtk-runtime-", dir=output.parent) as temp:
        stage = Path(temp)
        install_packages(stage, archives[:len(packages)])
        (site_packages,) = (stage / "lib").glob("python*/site-packages")
        for wheel in archives[len(packages):]:
            with zipfile.ZipFile(wheel) as files:
                files.extractall(site_packages)

        schemas = stage / "share" / "glib-2.0" / "schemas"
        subprocess.run(["glib-compile-schemas", "--strict", schemas], check=True)
        shutil.copyfile(HERE / "09-liquid-slicer-fonts.conf",
                        stage / "etc" / "fonts" / "conf.d" / "09-liquid-slicer-fonts.conf")
        (loaders,) = (stage / "lib" / "gdk-pixbuf-2.0").glob("*/loaders")
        loader_cache = (HERE / "loaders.cache").read_text(encoding="utf-8")
        cached_loaders = set(re.findall(r'[^"\\]+\.dll(?=")', loader_cache))
        if cached_loaders != {module.name for module in loaders.glob("*.dll")}:
            raise RuntimeError("Regenerate the relative GdkPixbuf cache with gdk-pixbuf-query-loaders.exe")
        (loaders.parent / "loaders.cache").write_text(loader_cache, encoding="utf-8")
        enable_utf8_code_page(stage / "bin" / "python.exe")
        assert (stage / "lib" / "girepository-1.0" / "Adw-1.typelib").is_file()
        shutil.copyfile(LOCK, stage / INSTALLED_LOCK)
        if output.exists():
            if not (output / INSTALLED_LOCK).is_file():
                raise RuntimeError(f"Refusing to replace an unrelated directory: {output}")
            if (output / "cad").is_dir():
                shutil.copytree(output / "cad", stage / "cad")
            shutil.rmtree(output)
        stage.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-lock", action="store_true", help="Resolve current official packages")
    parser.add_argument("--output", type=Path, default=HERE.parents[2] / "target/windows-native/runtime")
    options = parser.parse_args()
    output = options.output.resolve()
    cache = output.parent / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    if options.refresh_lock:
        resolve(cache)
    build(output, cache)


if __name__ == "__main__":
    main()
