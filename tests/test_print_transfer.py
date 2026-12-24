from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
from print_transfer import Gio, GLib, copy_to_folder, octoprint_upload


@contextmanager
def octoprint(plugin=True, status=201):
    requests = []

    class Host(BaseHTTPRequestHandler):
        def answer(self, code, data):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            requests.append((self.path, self.headers["X-Api-Key"]))
            if self.path == "/bridge/api/version":
                self.answer(200, {"text": "OctoPrint 1.11"})
            elif self.path == "/bridge/api/plugin/chituboard" and plugin:
                self.answer(200, {"layerString": "-"})
            else:
                self.answer(404, {})

        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            fields = BytesParser(policy=policy.default).parsebytes(
                f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + data)
            fields = {f.get_param("name", header="Content-Disposition"): f for f in fields.iter_parts()}
            requests.append((self.path, self.headers["X-Api-Key"], fields["file"].get_filename(),
                             fields["file"].get_payload(decode=True), fields["path"].get_content(),
                             fields["print"].get_content()))
            self.answer(status, {"files": {"local": {"path": "resin/test.ctb"}}})

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Host) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/bridge", requests
        finally:
            server.shutdown()
            thread.join()


class PrintTransferTest(unittest.TestCase):
    def test_octoprint_upload_and_rejection(self):
        with TemporaryDirectory() as directory:
            file = Path(directory, "test.ctb")
            file.write_bytes(bytes(range(256)) * 6500)
            with octoprint() as (address, requests):
                octoprint_upload(file, address, "secret", lambda _: None)
                self.assertEqual(requests[-1], ("/bridge/api/files/local", "secret", file.name,
                                                file.read_bytes(), "resin", "false"))
            with octoprint(plugin=False) as (address, requests):
                with self.assertRaisesRegex(ValueError, "404"):
                    octoprint_upload(file, address, "secret", lambda _: None)
                self.assertEqual(len(requests), 2)
            with octoprint(status=415) as (address, _):
                with self.assertRaisesRegex(ValueError, "415"):
                    octoprint_upload(file, address, "secret", lambda _: None)

    def test_copy_preserves_name_and_existing_file(self):
        with TemporaryDirectory() as directory:
            source = Path(directory, "model.gktwo.ctb")
            source.write_bytes(b"first")
            folder = Path(directory, "drive")
            folder.mkdir()
            destination = Gio.File.new_for_path(str(folder))
            copy_to_folder(source, destination)
            source.write_bytes(b"second")
            with self.assertRaises(GLib.Error):
                copy_to_folder(source, destination)
            self.assertEqual(list(folder.iterdir()), [folder / source.name])
            self.assertEqual((folder / source.name).read_bytes(), b"first")

    def test_verify_formats_and_wrong_model(self):
        binary = ROOT / "target/release/liquid-slicer-engine"
        with TemporaryDirectory() as directory:
            mesh = Path(directory, "small.stl")
            trimesh.creation.box(extents=(2, 2, .08)).export(mesh)
            for model, ext in [("creality-ld-002h", "ctb"), ("uniformation-gktwo", "gktwo.ctb"),
                               ("elegoo-mars-5", "goo"), ("voxelab-proxima-6", "fdg")]:
                with self.subTest(model=model):
                    output = Path(directory, "part." + ext)
                    subprocess.run([binary, "slice", mesh, output, "--printer", model], check=True, capture_output=True)
                    subprocess.run([binary, "verify-print", output, "--printer", model], check=True, capture_output=True)
                    wrong = subprocess.run([binary, "verify-print", output, "--printer", "elegoo-saturn"], capture_output=True)
                    self.assertNotEqual(wrong.returncode, 0)
                    output.unlink()
