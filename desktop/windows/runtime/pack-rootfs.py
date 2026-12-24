"""Export the staged filesystem with its WSL numeric ownership."""

from pathlib import Path
import sys
import tarfile


def wsl_metadata(entry):
    name = entry.name.removeprefix("./")
    if name == ".liquid-runtime-prepared":
        return None
    home = name == "home/liquid" or name.startswith("home/liquid/")
    entry.uid, entry.gid = (1000, 1000) if home else base_owners.get(name, (0, 0))
    entry.uname = entry.gname = ""
    if name in {"tmp", "var/tmp"}:
        entry.mode = 0o1777
    return entry


base, root, archive = map(Path, sys.argv[1:])
with tarfile.open(base) as original:
    base_owners = {
        entry.name.removeprefix("./"): (entry.uid, entry.gid)
        for entry in original
        if entry.uid or entry.gid
    }
temporary = archive.with_suffix(".gz.tmp")
try:
    with tarfile.open(temporary, "w:gz", compresslevel=3) as output:
        output.add(root, arcname=".", filter=wsl_metadata)
    temporary.replace(archive)
finally:
    temporary.unlink(missing_ok=True)
