"""Local durable queue for SDCP uploads. The operator starts the print on the device."""
from contextlib import closing, contextmanager
from platform_files import lock_exclusive
from ipaddress import IPv4Address
import json
import os
import re
from pathlib import Path
import shutil
import socket
import sqlite3
import time
from uuid import uuid4

from resin_editor import MACHINES, run_job


def field(value):
    if not isinstance(value, str) or not value.strip() or not value.strip().isprintable() or len(value) > 120:
        raise ValueError("Введите название длиной до 120 символов.")
    return value.strip()


def printer_state(device):
    """Probe only explicitly registered devices; bind the reported status to its board."""
    ip = device["ip"]
    spec = MACHINES[device["model"]]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        sock.connect((ip, 3000))
        sock.send(b"M99999")
        reply = json.loads(sock.recv(16384))
    data = reply["Data"]
    legacy = spec.get("sdcp_version") == 1
    attr = data["Attributes"] if legacy else data
    model = attr["MachineName"].strip().lower().removeprefix("elegoo ")
    board = attr["MainboardID"]
    if (model not in spec["sdcp"] or not isinstance(board, str) or not board
            or device["board"] and device["board"] != board
            or not legacy and str(attr.get("BrandName", "")).lower() != "elegoo"
            or not attr["ProtocolVersion"].lower().lstrip("v").startswith("1." if legacy else "3.")):
        raise ValueError("Адрес принадлежит другому принтеру")
    if legacy:
        status = data["Status"]
    else:
        from websockets.sync.client import connect
        with connect(f"ws://{ip}:3030/websocket", open_timeout=3, close_timeout=1, proxy=None) as ws:
            command = dict(Cmd=0, Data={}, RequestID=uuid4().hex, MainboardID=board,
                           TimeStamp=int(time.time()), From=0)
            ws.send(json.dumps(dict(Id=reply["Id"], Data=command, Topic="sdcp/request/" + board)))
            deadline = time.monotonic() + 3
            while True:
                frame = json.loads(ws.recv(timeout=max(.001, deadline-time.monotonic())))
                if frame.get("Topic") == "sdcp/status/" + board:
                    status = frame["Status"]
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("Нет статуса принтера")
    current = status["CurrentStatus"]
    codes = current if isinstance(current, list) else [current]
    if not codes or any(type(code) is not int for code in codes):
        raise ValueError("Неизвестное состояние принтера")
    state = "idle" if all(code == 0 for code in codes) else "printing" if 1 in codes else "busy"
    info = status.get("PrintInfo")
    filename = info.get("Filename") if isinstance(info, dict) else None
    return board, state, Path(filename).name if isinstance(filename, str) else None


class Queue:
    def __init__(self, folder):
        self.folder = Path(folder)

    @contextmanager
    def database(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.folder / "queue.sqlite", timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS devices
                (ip TEXT PRIMARY KEY, model TEXT, material TEXT, pool TEXT, board TEXT, status TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs
                (id INTEGER PRIMARY KEY, file TEXT UNIQUE, name TEXT, model TEXT, material TEXT,
                 pool TEXT, pinned TEXT, state TEXT DEFAULT 'waiting', device TEXT, error TEXT)""")
            yield db

    def register(self, ip, model, material, pool):
        ip, material, pool = str(IPv4Address(ip)), field(material), field(pool)
        if not MACHINES.get(model, {}).get("sdcp"):
            raise ValueError("Для этой модели недоступна передача SDCP.")
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.reserved(db, ip):
                raise ValueError("Сначала завершите назначенное задание этого принтера.")
            db.execute("""INSERT INTO devices VALUES(?,?,?,?,NULL,'—')
                ON CONFLICT(ip) DO UPDATE SET model=excluded.model, material=excluded.material,
                pool=excluded.pool, board=NULL, status='—'""", (ip, model, material, pool))

    def enqueue(self, source, model, material, pool, pinned=""):
        material, pool = field(material), field(pool)
        if not MACHINES.get(model, {}).get("sdcp"):
            raise ValueError("Для очереди нужен сетевой принтер SDCP.")
        pinned = str(IPv4Address(pinned)) if pinned else ""
        self.folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", source.stem).strip("-")[:32] or "plate"
        copy = self.folder / (stem + "-" + uuid4().hex[:16] + source.suffix.lower())
        try:
            with source.open("rb") as src, copy.open("xb") as dst:
                shutil.copyfileobj(src, dst)
                dst.flush()
                os.fsync(dst.fileno())
            run_job(["verify-print", copy, "--printer", model], lambda _: None)
            with self.database() as db:
                db.execute("INSERT INTO jobs(file,name,model,material,pool,pinned) VALUES(?,?,?,?,?,?)",
                           (copy.name, source.name, model, material, pool, pinned))
        except BaseException:
            copy.unlink(missing_ok=True)
            raise

    @staticmethod
    def reserved(db, ip):
        return db.execute("""SELECT * FROM jobs WHERE device=? AND
            state IN ('sending','sent','printing','check') LIMIT 1""", (ip,)).fetchone()

    def poll(self, probe=printer_state, upload=run_job):
        if not (self.folder / "queue.sqlite").exists():
            return
        with (self.folder / "dispatch.lock").open("a") as lock:
            try:
                lock_exclusive(lock, blocking=False)
            except BlockingIOError:
                return
            with self.database() as db:
                # Receiver may already have the file if the app stopped mid-transfer.
                db.execute("UPDATE jobs SET state='check', error='Передача прервалась' WHERE state='sending'")
                devices = db.execute("SELECT * FROM devices ORDER BY ip").fetchall()
            for device in devices:
                ip = device["ip"]
                try:
                    board, state, filename = probe(device)
                except Exception as exc:
                    with self.database() as db:
                        db.execute("UPDATE devices SET status=? WHERE ip=?", (str(exc) or "Нет связи", ip))
                    continue
                with self.database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    updated = db.execute("""UPDATE devices SET board=?,status=? WHERE ip=? AND model=?
                        AND material=? AND pool=? AND (board IS NULL OR board=?)""",
                        (board, state, ip, device["model"], device["material"], device["pool"], board))
                    if not updated.rowcount:
                        continue
                    prior = self.reserved(db, ip)
                    if prior:
                        if prior["state"] == "sent" and state == "printing" and filename == prior["file"]:
                            db.execute("UPDATE jobs SET state='printing' WHERE id=?", (prior["id"],))
                        elif prior["state"] == "printing" and state == "idle":
                            db.execute("UPDATE jobs SET state='done' WHERE id=?", (prior["id"],))
                        continue
                    if state != "idle":
                        continue
                    job = db.execute("""SELECT * FROM jobs WHERE state='waiting' AND pool=? AND model=?
                        AND material=? AND (pinned='' OR pinned=?) ORDER BY id LIMIT 1""",
                        (device["pool"], device["model"], device["material"], ip)).fetchone()
                    if not job:
                        continue
                    db.execute("UPDATE jobs SET state='sending',device=? WHERE id=?", (ip, job["id"]))
                args = ["upload", self.folder / job["file"], ip, "--printer", device["model"], "--board-id", board]
                try:
                    upload(args, lambda _: None)
                    result, error = "sent", None
                except Exception as exc:
                    result, error = "check", str(exc)
                with self.database() as db:
                    db.execute("UPDATE jobs SET state=?,error=? WHERE id=?", (result, error, job["id"]))

    def list(self):
        with self.database() as db:
            return (db.execute("SELECT * FROM devices ORDER BY pool,ip").fetchall(),
                    db.execute("SELECT * FROM jobs ORDER BY id").fetchall())

    def change(self, job, action):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            if not row:
                return
            if action == "retry" and row["state"] == "check":
                db.execute("UPDATE jobs SET state='waiting',device=NULL,error=NULL WHERE id=?", (job,))
            elif action == "finish" and row["state"] in ("sent","printing","check"):
                db.execute("UPDATE jobs SET state='done',error=NULL WHERE id=?", (job,))
            elif action == "remove" and row["state"] in ("waiting","done"):
                db.execute("DELETE FROM jobs WHERE id=?", (job,))
            else:
                raise ValueError("Состояние задания изменилось. Обновите очередь.")
        if action == "remove":
            (self.folder / row["file"]).unlink(missing_ok=True)

    def unregister(self, ip):
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.reserved(db, ip):
                raise ValueError("Принтер зарезервирован заданием.")
            db.execute("DELETE FROM devices WHERE ip=?", (ip,))
