"""Transport contract test. Uses loopback exclusively, including discovery."""
from contextlib import ExitStack
from email import policy
from email.parser import BytesParser
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import subprocess
import tempfile
from threading import Thread
import unittest

import trimesh

ROOT = Path(__file__).resolve().parents[1]
LOOPBACK = "127.0.0.17"


class Transfer(unittest.TestCase):
    def test_chunks_and_rejection(self):
        with ExitStack() as stack:
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            binary = ROOT / "target/release/liquid-slicer-engine"
            model = temp / "cube.stl"
            trimesh.creation.box(extents=(2, 2, .15)).export(model)
            path = temp / "cube.ctb"
            subprocess.run([binary, "slice", model, path], check=True, capture_output=True)
            # Pad a valid native CTB to exercise two full chunks and a final partial chunk.
            with path.open("ab") as stream:
                stream.write(bytes(range(251)) * 9000)
            payload = path.read_bytes()
            blocks = []
            reject_offset = None

            class Receiver(BaseHTTPRequestHandler):
                def do_POST(self):
                    body = self.rfile.read(int(self.headers["Content-Length"]))
                    prefix = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
                    parts = BytesParser(policy=policy.default).parsebytes(prefix + body)
                    fields = {p.get_param("name", header="Content-Disposition"): p for p in parts.iter_parts()}
                    offset = int(fields["Offset"].get_content())
                    blocks.append((self.path, offset, fields["Uuid"].get_content(),
                                   fields["S-File-MD5"].get_content(), int(fields["TotalSize"].get_content()),
                                   fields["File"].get_filename(), fields["File"].get_payload(decode=True)))
                    accepted = offset != reject_offset
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": accepted, "code": "000000" if accepted else "000004"}).encode())

                def log_message(self, *args):
                    pass

            http = stack.enter_context(HTTPServer((LOOPBACK, 3030), Receiver))
            Thread(target=http.serve_forever, daemon=True).start()
            stack.callback(http.shutdown)
            udp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            udp.bind((LOOPBACK, 3000))
            udp.settimeout(10)

            def run(model="Mars 5 Ultra"):
                def identify():
                    data, addr = udp.recvfrom(100)
                    if data == b"M99999":
                        udp.sendto(json.dumps({"Data": {"MachineName": model, "BrandName": "ELEGOO",
                                                        "ProtocolVersion": "V3.0.0"}}).encode(), addr)
                th = Thread(target=identify, daemon=True)
                th.start()
                result = subprocess.run([binary, "upload", path, LOOPBACK], capture_output=True, timeout=15)
                th.join(10)
                return result

            result = run()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([b[1] for b in blocks], [0, 1048576, 2097152])
            self.assertEqual(b"".join(b[6] for b in blocks), payload)
            self.assertEqual(len({b[2] for b in blocks}), 1)
            for endpoint, _, _, md5, size, filename, _ in blocks:
                self.assertEqual(endpoint, "/uploadFile/upload")
                self.assertEqual(md5, hashlib.md5(payload).hexdigest())
                self.assertEqual((size, filename), (len(payload), path.name))
            blocks.clear()
            reject_offset = 1048576
            self.assertNotEqual(run().returncode, 0)
            self.assertEqual([b[1] for b in blocks], [0, 1048576])
            blocks.clear()
            self.assertNotEqual(run("Saturn 4 Ultra").returncode, 0)
            self.assertFalse(blocks)
            reject_offset = None
            path = temp / "cube.goo"
            subprocess.run([binary, "slice", model, path], check=True, capture_output=True)
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(b"".join(b[6] for b in blocks), path.read_bytes())
            self.assertTrue(all(b[5] == path.name for b in blocks))


if __name__ == "__main__":
    unittest.main()
