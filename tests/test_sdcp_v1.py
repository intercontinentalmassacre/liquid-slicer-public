"""Emulate an SDCP v1 printer on loopback, including the reverse MQTT and HTTP connections."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import unittest
from urllib.parse import urlsplit

import trimesh

ENGINE = Path(__file__).resolve().parents[1] / "target/release/liquid-slicer-engine"
IP = "127.0.0.19"
BOARD = "AABBCCDDEEFF0011"
ID = "1234567890abcdef" * 2


def field(text):
    raw = text.encode()
    return struct.pack(">H", len(raw)) + raw


def packet(header, data):
    size = len(data)
    result = bytearray([header])
    while True:
        size, digit = divmod(size, 128)
        result.append(digit + (128 if size else 0))
        if not size:
            return bytes(result) + data


def read_packet(reader):
    first = reader.read(1)
    if not first:
        raise EOFError("No MQTT packet")
    size = 0
    for shift in range(0, 28, 7):
        digit = reader.read(1)[0]
        size |= (digit & 127) << shift
        if digit < 128:
            break
    return first[0], reader.read(size)


class WifiTransfer(unittest.TestCase):
    def emulate(self, udp, path, name, outcome):
        message, sender = udp.recvfrom(100)
        self.assertEqual(message, b"M99999")
        model = "ELEGOO Saturn 4 Ultra" if outcome == "mismatch" else name
        attributes = {"MachineName": model, "ProtocolVersion": "V1.0.0", "MainboardID": BOARD,
                      "Capabilities": ["FILE_TRANSFER", "PRINT_CONTROL"]}
        status = {"CurrentStatus": int(outcome == "busy")}
        udp.sendto(json.dumps({"Id": ID, "Data": {"Attributes": attributes, "Status": status}}).encode(), sender)
        if outcome in ("mismatch", "busy", "changed-board"):
            return
        connect, sender = udp.recvfrom(100)
        command, port = connect.split()
        self.assertEqual(command, b"M66666")
        with socket.create_connection((sender[0], int(port)), 4, source_address=(IP, 0)) as mqtt, mqtt.makefile("rb") as read:
            mqtt.sendall(packet(0x10, field("MQTT") + b"\x04\x02\x00\x3c" + field(BOARD)))
            self.assertEqual(read_packet(read), (0x20, b"\0\0"))
            topic = "/sdcp/request/" + BOARD
            mqtt.sendall(packet(0x82, b"\0\x01" + field(topic) + b"\x01"))
            self.assertEqual(read_packet(read), (0x90, b"\0\x01\0"))

            def publish(topic_type, data):
                body = json.dumps({"Id": ID, "Data": {**data, "MainboardID": BOARD}}).encode()
                mqtt.sendall(packet(0x32, field("/sdcp/" + topic_type + "/" + BOARD) + b"\0\x07" + body))
                self.assertEqual(read_packet(read), (0x40, b"\0\x07"))

            for cmd in [0, 1, 512, 256]:
                header, data = read_packet(read)
                self.assertEqual(header, 0x30)
                self.assertTrue(data.startswith(field(topic)))
                body = json.loads(data[len(field(topic)):])
                self.assertEqual(body["Id"], ID)
                request = body["Data"]
                self.assertEqual((request["Cmd"], request["MainboardID"]), (cmd, BOARD))
                ack = 4 if cmd == 256 and outcome == "reject" else 0
                publish("response", {"Cmd": cmd, "Data": {"Ack": ack}, "RequestID": request["RequestID"]})
            if outcome in ("reject", "disconnect"):
                return
            if outcome == "stale":
                publish("status", {"Status": {"CurrentStatus": 0, "FileTransferInfo": {"Status": 2}}})
                return
            args = request["Data"]
            source = path.read_bytes()
            checksum = hashlib.md5(source).hexdigest()
            self.assertEqual((args["Filename"], args["FileSize"], args["MD5"]), (path.name, len(source), checksum))
            self.assertEqual(args["CleanCache"], 0)
            url = urlsplit(args["URL"].replace("${ipaddr}", sender[0]))
            self.assertTrue(url.path.endswith(path.suffix))
            http = HTTPConnection(url.hostname, url.port, timeout=4, source_address=(IP, 0))
            try:
                for method in ["HEAD", "GET"]:
                    http.request(method, url.path)
                    r = http.getresponse()
                    self.assertEqual((r.status, r.getheader("ETag"), int(r.getheader("Content-Length"))),
                                     (200, checksum, len(source)))
                    self.assertEqual(r.read(), source if method == "GET" else b"")
            finally:
                http.close()
            info = {"Filename": path.name, "FileTotalSize": len(source), "DownloadOffset": len(source)}
            publish("status", {"Status": {"CurrentStatus": 2, "FileTransferInfo": {**info, "Status": 0}}})
            publish("status", {"Status": {"CurrentStatus": 0,
                    "FileTransferInfo": {**info, "Status": 3 if outcome == "failed" else 2}}})

    def test_wifi(self):
        with tempfile.TemporaryDirectory() as tmp:
            mesh = Path(tmp, "cube.stl")
            trimesh.creation.box(extents=(2, 2, .08)).export(mesh)
            for family, suffix in [("Mars 4", ".goo"), ("Saturn 3", ".goo"), ("Saturn 3", ".ctb")]:
                name = "ELEGOO " + family + " Ultra"
                key = name.lower().replace(" ", "-")
                path = Path(tmp, key + suffix)
                subprocess.run([ENGINE, "slice", mesh, path, "--printer", key], check=True, capture_output=True)
                outcomes = ["ok"] if family == "Saturn 3" else ["ok", "busy", "mismatch", "reject", "disconnect", "failed", "stale", "changed-board"]
                for outcome in outcomes:
                    with self.subTest(model=name, outcome=outcome), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                        udp.bind((IP, 3000))
                        udp.settimeout(5)
                        with ThreadPoolExecutor(max_workers=1) as pool:
                            peer = pool.submit(self.emulate, udp, path, name, outcome)
                            board_id = "previous-board" if outcome == "changed-board" else BOARD
                            result = subprocess.run([ENGINE, "upload", path, IP, "--printer", key, "--board-id", board_id],
                                                    capture_output=True, timeout=10, text=True)
                            peer.result()
                        if outcome == "ok":
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertIn("Загружен", result.stdout)
                        else:
                            self.assertNotEqual(result.returncode, 0)
                            self.assertNotIn("Загружен", result.stdout)
