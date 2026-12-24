"""Exercise queued transfers on loopback with the real engine and printer protocols."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from email.parser import BytesParser
from email.policy import default
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import trimesh

import test_sdcp_v1
from test_sdcp_v1 import BOARD, ID, IP

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
import fleet_queue
import resin_editor

ENGINE = ROOT / "target/release/liquid-slicer-engine"


class V3Device(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        assert self.path == "/websocket"
        self.connection.settimeout(5)
        key = self.headers["Sec-WebSocket-Key"]
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.send_response_only(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept.decode())
        self.end_headers()
        self.read_request()
        self.send_frame(1, json.dumps({"Topic": "sdcp/status/" + BOARD,
                                       "Status": self.server.status}, separators=(",", ":")).encode())
        opcode, payload = self.read_frame()
        assert opcode == 8
        self.send_frame(8, payload)
        self.close_connection = True

    def read_frame(self):
        first, second = self.rfile.read(2)
        assert second & 0x80
        length = second & 0x7f
        if length == 126:
            length = struct.unpack(">H", self.rfile.read(2))[0]
        mask = self.rfile.read(4)
        data = self.rfile.read(length)
        return first & 15, bytes(value ^ mask[i % 4] for i, value in enumerate(data))

    def read_request(self):
        opcode, payload = self.read_frame()
        request = json.loads(payload)
        assert opcode == 1 and request["Data"]["Cmd"] == 0 and request["Id"] == ID
        assert request["Topic"] == "sdcp/request/" + BOARD and request["Data"]["MainboardID"] == BOARD

    def send_frame(self, opcode, data):
        n = len(data)
        length = bytes([n]) if n <= 125 else bytes([126]) + struct.pack(">H", n)
        self.wfile.write(bytes([0x80 | opcode]) + length + data)

    def do_POST(self):
        assert self.path == "/uploadFile/upload"
        content_type = self.headers["Content-Type"]
        data = self.rfile.read(int(self.headers["Content-Length"]))
        multipart = BytesParser(policy=default).parsebytes(f"Content-Type: {content_type}\r\n\r\n".encode() + data)
        fields = {item.get_param("name", header="Content-Disposition"): item for item in multipart.iter_parts()}
        chunk = fields["File"].get_payload(decode=True)
        self.server.parts.append((fields["File"].get_filename(), chunk,
                                  {name: item.get_content() for name, item in fields.items() if name != "File"}))
        reply = b'{"success":true,"code":"000000"}'
        self.send_response(200)
        self.send_header("Content-Length", len(reply))
        self.end_headers()
        self.wfile.write(reply)


@contextmanager
def peer(ip, receive):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp, ThreadPoolExecutor(max_workers=1) as workers:
        udp.bind((ip, 3000))
        udp.settimeout(6)
        future = workers.submit(receive, udp)
        yield
        future.result()


def discovery(udp, data):
    message, sender = udp.recvfrom(100)
    assert message == b"M99999"
    udp.sendto(json.dumps({"Id": ID, "Data": data}).encode(), sender)


class FleetQueue(unittest.TestCase):
    def with_print(self, model, suffix):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        mesh, output = root / "cube.stl", root / ("plate." + suffix)
        trimesh.creation.box(extents=(2, 2, .08)).export(mesh)
        subprocess.run([ENGINE, "slice", mesh, output, "--printer", model], check=True, capture_output=True)
        queue = fleet_queue.Queue(root / "fleet")
        app = patch.object(resin_editor, "APP", ENGINE.parent)
        app.start()
        self.addCleanup(app.stop)
        return queue, output

    def test_v3_assign_upload_reserve_and_finish(self):
        ip = "127.0.0.20"
        model = "mars5-ultra"
        queue, output = self.with_print(model, "ctb")
        queue.register(ip, model, "Тест", "Группа")
        queue.enqueue(output, model, "Другая смола", "Группа")
        queue.enqueue(output, model, "Тест", "Группа", pinned=ip)
        queue.enqueue(output, model, "Тест", "Группа")
        data = {"BrandName": "ELEGOO", "MachineName": "ELEGOO Mars 5 Ultra",
                "ProtocolVersion": "V3.0.0", "MainboardID": BOARD}
        with ThreadingHTTPServer((ip, 3030), V3Device) as http, ThreadPoolExecutor(max_workers=1) as workers:
            http.parts = []
            server = workers.submit(http.serve_forever)
            try:
                def roll(status, samples=1, filename=None):
                    http.status = {"CurrentStatus": status}
                    if filename is not None:
                        http.status["PrintInfo"] = {"Filename": filename}
                    with peer(ip, lambda udp: [discovery(udp, data) for _ in range(samples)]):
                        queue.poll()
                    return [job["state"] for job in queue.list()[1]]

                self.assertEqual(roll([0], 2), ["waiting", "sent", "waiting"])
                self.assertEqual(queue.list()[0][0]["board"], BOARD)
                self.assertEqual(queue.list()[1][1]["device"], ip)
                self.assertEqual(roll([0]), ["waiting", "sent", "waiting"])
                with self.assertRaisesRegex(ValueError, "зарезервирован"):
                    queue.unregister(ip)
                self.assertEqual(roll([1], filename="other.ctb"), ["waiting", "sent", "waiting"])
                self.assertEqual(roll([0]), ["waiting", "sent", "waiting"])
                self.assertEqual(roll([1]), ["waiting", "sent", "waiting"])
                self.assertEqual(roll([0]), ["waiting", "sent", "waiting"])
                filename = queue.list()[1][1]["file"]
                self.assertEqual(roll([1], filename="/local/" + filename), ["waiting", "printing", "waiting"])
                self.assertEqual(roll([0]), ["waiting", "done", "waiting"])
                previous = 0
                content = output.read_bytes()
                self.assertTrue(http.parts)
                for filename, chunk, fields in http.parts:
                    self.assertEqual(filename, queue.list()[1][1]["file"])
                    self.assertEqual(int(fields["Offset"]), previous)
                    self.assertEqual(int(fields["TotalSize"]), len(content))
                    self.assertEqual(fields["S-File-MD5"], hashlib.md5(content).hexdigest())
                    self.assertEqual(chunk, content[previous:previous+len(chunk)])
                    previous += len(chunk)
                self.assertEqual(previous, len(content))
            finally:
                http.shutdown()
                server.result()

    def test_v1_assign_upload_and_finish(self):
        model = "elegoo-mars-4-ultra"
        queue, output = self.with_print(model, "goo")
        queue.register(IP, model, "Тест", "Группа")
        queue.enqueue(output, model, "Тест", "Группа")
        path = queue.folder / queue.list()[1][0]["file"]
        name = "ELEGOO Mars 4 Ultra"
        def device_data(status):
            return {"Attributes": {"MachineName": name, "ProtocolVersion": "V1.0.0", "MainboardID": BOARD},
                    "Status": {"CurrentStatus": status, "PrintInfo": {"Filename": path.name}}}
        def upload(udp):
            discovery(udp, device_data(0))
            test_sdcp_v1.WifiTransfer().emulate(udp, path, name, "ok")
        with peer(IP, upload):
            queue.poll()
        self.assertEqual(queue.list()[1][0]["state"], "sent")
        self.assertEqual(queue.list()[0][0]["board"], BOARD)
        for status, state in [(1, "printing"), (0, "done")]:
            with peer(IP, lambda udp: discovery(udp, device_data(status))):
                queue.poll()
            self.assertEqual(queue.list()[1][0]["state"], state)
