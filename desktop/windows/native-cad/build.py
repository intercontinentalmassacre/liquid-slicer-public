"""Install the embedded CPython and its pinned Windows CAD wheels."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def fetch(cache, digest, url):
    local = cache / url.rsplit("/", 1)[-1]
    if local.is_file() and sha256(local) == digest:
        return local
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temp:
        downloaded = Path(temp.name)
        try:
            with urlopen(url, timeout=60) as response:
                shutil.copyfileobj(response, temp)
            temp.close()
            if sha256(downloaded) != digest:
                raise ValueError(f"SHA-256 mismatch for {url}")
            downloaded.replace(local)
        finally:
            downloaded.unlink(missing_ok=True)
    return local


def build(destination, cache):
    cache.mkdir(parents=True, exist_ok=True)
    destination.mkdir(parents=True, exist_ok=True)
    sources = Path(__file__).with_name("sources.txt")
    with ThreadPoolExecutor(max_workers=5) as pool:
        archives = list(pool.map(lambda row: fetch(cache, *row.split()), sources.read_text().splitlines()))
    for archive in archives:
        with ZipFile(archive) as source:
            source.extractall(destination if archive.suffix == ".zip" else destination / "packages")
    (destination / "python314._pth").write_text("python314.zip\n.\npackages\n", encoding="ascii")
    shutil.copyfile(Path(__file__).with_name("worker.py"), destination / "worker.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    build(args.destination, args.cache)
