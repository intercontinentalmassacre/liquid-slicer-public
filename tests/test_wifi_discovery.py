"""Exercise directed SDCP broadcasts on an isolated Linux network."""
from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import unittest

ENGINE = Path(__file__).resolve().parents[1] / "target/release/liquid-slicer-engine"
BROADCAST = "192.0.2.255"
# Deliberately include two printers with the same display name.
PRINTERS = [
    ("192.0.2.5", "Mars 4 Ultra", "Workshop", "board5", 0),
    ("192.0.2.6", "Mars 4 Ultra", "Workshop", "board6", 0),
    ("192.0.2.7", "Mars 4 Ultra", "Desk", "board7", 1),
    ("192.0.2.8", "Saturn 3 Ultra", "Saturn", "board8", 0),
]


def setup_network():
    for args in [["link", "set", "lo", "up"], ["link", "add", "testlan", "type", "dummy"],
                 ["addr", "add", "192.0.2.1/24", "brd", "+", "dev", "testlan"],
                 ["link", "set", "testlan", "up"]]:
        subprocess.run(["ip", *args], check=True)
    for ip, *_ in PRINTERS:
        subprocess.run(["ip", "addr", "add", ip + "/32", "dev", "lo"], check=True)


def responders(stack, printers=PRINTERS):
    udp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    udp.bind((BROADCAST, 3000))
    udp.settimeout(.1)
    devices = []
    for ip, model, name, board, busy in printers:
        sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        sock.bind((ip, 0))
        attributes = {"MachineName": "ELEGOO " + model, "Name": name, "MainboardID": board,
                      "ProtocolVersion": "V1.0.0", "Capabilities": ["FILE_TRANSFER"],
                      "MainboardIP": "192.0.2.200"}
        data = {"Id": board, "Data": {"Attributes": attributes, "Status": {"CurrentStatus": busy}}}
        devices.append((sock, json.dumps(data).encode()))
    stop = threading.Event()

    def run():
        while not stop.is_set():
            try:
                query, addr = udp.recvfrom(128)
            except TimeoutError:
                continue
            if query == b"M99999":
                udp.sendto(b"invalid JSON", addr)
                for sock, data in devices:
                    sock.sendto(data, addr)

    worker = threading.Thread(target=run)
    worker.start()
    stack.callback(worker.join)
    stack.callback(stop.set)


def isolated_checks():
    setup_network()
    with ExitStack() as stack:
        responders(stack)
        for model in ["Mars 4 Ultra", "Saturn 3 Ultra"]:
            output = subprocess.check_output([ENGINE, "discover", "--printer", "elegoo-" + model.lower().replace(" ", "-")],
                                             timeout=6)
            found = json.loads(output)
            expected = [(ip, board, bool(busy)) for ip, family, _, board, busy in PRINTERS if model == family]
            assert [(d["ip"], d["board"], d["busy"]) for d in found] == expected, found


class DiscoveryTest(unittest.TestCase):
    def test_private_lan(self):
        if not all(shutil.which(cmd) for cmd in ("unshare", "ip")):
            self.skipTest("Linux network namespaces and iproute2 required")
        namespace = ["unshare", "-Urn"]
        probe = subprocess.run([*namespace, "ip", "link", "add", "testlan", "type", "dummy"], capture_output=True)
        if probe.returncode:
            self.skipTest("Private network interfaces unavailable")
        subprocess.run([*namespace, sys.executable, __file__], check=True, timeout=15)


if __name__ == "__main__":
    isolated_checks()
