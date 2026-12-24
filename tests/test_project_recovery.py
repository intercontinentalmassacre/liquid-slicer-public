import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
from build_plate import primitive
from project_file import load
from project_recovery import Recovery, Snapshot
from virtual_plates import Plate


SETTINGS = dict(printer=dict(name="Принтер", model="mars5-ultra", rest=1, bottom_rest=2),
                prints=dict(name="Печать", mode="manual"), resins=dict(name="Смола"))


class ProjectRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "recovery"
        self.part = primitive("cube", [3, 4, 6])
        self.plates = [Plate("Стол 1"), Plate("Стол 2", [self.part], marks=([[1, .2, .3]], [], []))]

    def snapshot(self):
        return Snapshot.capture(self.plates, 1, SETTINGS)

    def test_snapshot_uses_committed_metadata_and_shared_mesh(self):
        original = self.snapshot()
        self.plates[1].selected.append(self.part.id)
        self.assertTrue(original.matches(self.snapshot()))
        self.plates[1].marks[0].clear()
        self.assertEqual(original.plates[1].marks[0], [[1, .2, .3]])
        self.assertIs(original.plates[1].parts[0], self.part)
        self.assertFalse(original.matches(self.snapshot()))

    def test_crashed_unnamed_session_can_be_recovered_but_live_session_cannot(self):
        original = self.root.parent / "original.liquid"
        self.snapshot().save(original)
        before = original.read_bytes()
        live = Recovery.create(self.root)
        self.addCleanup(live.close)
        live.write(self.snapshot(), live.version)
        self.assertIsNone(Recovery.latest(self.root))

        script = """
import os
from pathlib import Path
import shutil
import sys
from project_recovery import Recovery
backup = Recovery.create(Path(sys.argv[1]))
shutil.copyfile(sys.argv[2], backup.path)
os._exit(37)
"""
        result = subprocess.run([sys.executable, "-c", script, str(self.root), str(original)],
                                env={**os.environ, "PYTHONPATH": sys.path[0]}, check=False)
        self.assertEqual(result.returncode, 37)
        recovered = Recovery.latest(self.root)
        self.assertIsNotNone(recovered)
        self.assertNotEqual(recovered.directory, live.directory)
        self.assertIsNone(Recovery.latest(self.root))
        recovered.release()  # Отложить, в том числе при открытии другого файла.
        recovered = Recovery.latest(self.root)
        plates, active, config = load(recovered.path, with_plates=True)
        self.assertEqual(active, 1)
        self.assertEqual(plates[1].marks, self.plates[1].marks)
        self.assertEqual(plates[1].parts[0].instance, self.part.instance)
        self.assertEqual(config["prints"]["mode"], "manual")
        self.assertEqual(original.read_bytes(), before)
        recovered.close()
        self.assertIsNone(Recovery.latest(self.root))

    def test_failed_write_preserves_last_good_backup(self):
        backup = Recovery.create(self.root)
        self.addCleanup(backup.close)
        snapshot = self.snapshot()
        backup.write(snapshot, backup.version)
        original = backup.path.read_bytes()
        with patch.object(Snapshot, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                backup.write(snapshot, backup.version)
        self.assertEqual(backup.path.read_bytes(), original)

    def test_late_writer_cannot_recreate_cleared_backup(self):
        backup = Recovery.create(self.root)
        self.addCleanup(backup.close)
        snapshot = self.snapshot()
        version = backup.version
        staged, resume = threading.Event(), threading.Event()
        wrote = []

        def paused_save(path):
            original_save(path)
            staged.set()
            resume.wait(2)

        original_save = snapshot.save
        with patch.object(snapshot, "save", side_effect=paused_save):
            writer = threading.Thread(target=lambda: wrote.append(backup.write(snapshot, version)))
            writer.start()
            try:
                self.assertTrue(staged.wait(2))
                backup.clear()
            finally:
                resume.set()
                writer.join(2)
        self.assertEqual(wrote, [False])
        self.assertFalse(backup.path.exists())
        self.assertFalse((backup.directory / "pending.liquid").exists())
