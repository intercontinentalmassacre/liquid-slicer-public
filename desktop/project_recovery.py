"""Private, process-owned recovery copies of editable projects."""
from copy import deepcopy
from dataclasses import dataclass
from platform_files import lock_exclusive
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from threading import Lock
import os

import project_file
from virtual_plates import Plate


@dataclass
class Snapshot:
    plates: list
    active: int
    settings: dict | None

    @classmethod
    def capture(cls, plates, active, settings):
        # Edits replace parts and their mesh buffers. Copy only mutable plate metadata.
        return cls([Plate(p.name, tuple(p.parts), marks=deepcopy(p.marks), locked=p.locked,
                          raft_overlap=p.raft_overlap) for p in plates], active, settings)

    def matches(self, other):
        return (other is not None and self.active == other.active and self.settings == other.settings
                and len(self.plates) == len(other.plates)
                and all(a.name == b.name and a.locked == b.locked and a.raft_overlap == b.raft_overlap
                        and a.marks == b.marks and len(a.parts) == len(b.parts)
                        and all(x is y for x, y in zip(a.parts, b.parts))
                        for a, b in zip(self.plates, other.plates)))

    def save(self, path):
        project_file.save_plates(path, self.plates, self.active, self.settings)


class Recovery:
    def __init__(self, directory, lease):
        self.directory = directory
        self.path = directory / "project.liquid"
        self.lease = lease
        self.guard = Lock()
        self.version = 0

    @classmethod
    def create(cls, root):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory = Path(mkdtemp(prefix="session-", dir=root))
        lease = (directory / "lease").open("xb")
        lock_exclusive(lease)
        return cls(directory, lease)

    @classmethod
    def latest(cls, root):
        if not root.is_dir():
            return None
        candidates = []
        for directory in root.glob("session-*"):
            try:
                candidates.append(((directory / "project.liquid").stat().st_mtime, directory))
            except FileNotFoundError:
                continue
        for _, directory in sorted(candidates, reverse=True):
            try:
                lease = (directory / "lease").open("r+b")
            except FileNotFoundError:
                continue
            try:
                lock_exclusive(lease, blocking=False)
                backup = cls(directory, lease)
                if backup.path.is_file():
                    return backup
            except BlockingIOError:
                pass
            lease.close()
        return None

    def write(self, snapshot, version):
        pending = self.directory / "pending.liquid"
        try:
            snapshot.save(pending)
            with pending.open("r+b") as file:
                os.fsync(file.fileno())
            with self.guard:
                if version != self.version:
                    return False
                pending.replace(self.path)
                return True
        finally:
            pending.unlink(missing_ok=True)

    def clear(self):
        with self.guard:
            self.version += 1
            self.path.unlink(missing_ok=True)

    def close(self):
        with self.guard:
            self.version += 1
            self.path.unlink(missing_ok=True)
            self.release()
            rmtree(self.directory)

    def release(self):
        self.lease.close()
