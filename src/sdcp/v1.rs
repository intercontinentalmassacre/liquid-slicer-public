// SPDX-License-Identifier: AGPL-3.0-only
//! SDCP v1 printers connect back to the sender for MQTT and fetch the GOO over HTTP.
use super::token;
use anyhow::{Context, Result, anyhow, bail, ensure};
use bytes::BytesMut;
use md5::{Digest, Md5};
use mqttbytes::{QoS, v4::*};
use serde_json::{Value, json};
use std::{
    fs::File,
    io::{self, Read, Write},
    net::{Ipv4Addr, TcpListener, TcpStream, UdpSocket},
    path::Path,
    thread,
    time::{Duration, Instant},
};
mod file_server;
use file_server::FileOffer;

const HANDSHAKE: Duration = Duration::from_secs(12);
const STALL: Duration = Duration::from_secs(90);

struct Session {
    stream: TcpStream,
    input: BytesMut,
    board: String,
    id: String,
}

impl Session {
    fn packet(&mut self, deadline: Instant) -> Result<Option<Packet>> {
        loop {
            let Some(timeout) = deadline.checked_duration_since(Instant::now()) else {
                return Ok(None);
            };
            match mqttbytes::v4::read(&mut self.input, 128 * 1024) {
                Ok(packet) => return Ok(Some(packet)),
                Err(mqttbytes::Error::InsufficientBytes(_)) => {}
                Err(error) => bail!("Некорректный пакет MQTT: {error}"),
            }
            self.stream
                .set_read_timeout(Some(timeout.max(Duration::from_millis(1))))?;
            let mut buffer = [0; 8192];
            let count = match self.stream.read(&mut buffer) {
                Ok(count) => count,
                Err(e)
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut
                    ) =>
                {
                    continue;
                }
                Err(e) => return Err(e).context("Прервано соединение по Wi-Fi"),
            };
            ensure!(count != 0, "Принтер закрыл соединение Wi-Fi");
            self.input.extend_from_slice(&buffer[..count]);
        }
    }

    fn subscribe(&mut self, deadline: Instant) -> Result<()> {
        ensure!(
            matches!(self.packet(deadline)?.context("Принтер не открыл сеанс MQTT")?, Packet::Connect(c) if c.client_id == self.board),
            "Другая плата подключилась к каналу передачи"
        );
        self.stream.write_all(&[0x20, 2, 0, 0])?; // CONNACK
        let request = format!("/sdcp/request/{}", self.board);
        loop {
            match self
                .packet(deadline)?
                .context("Принтер не подписался на канал передачи")?
            {
                Packet::Subscribe(sub) => {
                    let mut found = false;
                    let codes = sub
                        .filters
                        .iter()
                        .map(|filter| {
                            if filter.path == request {
                                found = true;
                                SubscribeReasonCode::Success(QoS::AtMostOnce)
                            } else {
                                SubscribeReasonCode::Failure
                            }
                        })
                        .collect();
                    let mut ack = BytesMut::new();
                    SubAck::new(sub.pkid, codes)
                        .write(&mut ack)
                        .map_err(|e| anyhow!("{e}"))?;
                    self.stream.write_all(&ack)?;
                    if found {
                        return Ok(());
                    }
                }
                packet => {
                    self.message(packet)?;
                }
            }
        }
    }

    fn message(&mut self, packet: Packet) -> Result<Option<(String, Value)>> {
        match packet {
            Packet::Publish(p) => {
                if p.qos == QoS::AtLeastOnce {
                    let mut ack = BytesMut::new();
                    PubAck::new(p.pkid)
                        .write(&mut ack)
                        .map_err(|e| anyhow!("{e}"))?;
                    self.stream.write_all(&ack)?;
                }
                if p.topic == format!("/sdcp/status/{}", self.board)
                    || p.topic == format!("/sdcp/response/{}", self.board)
                {
                    let body: Value = serde_json::from_slice(&p.payload)?;
                    if body["Data"]["MainboardID"] == self.board {
                        return Ok(Some((p.topic, body)));
                    }
                }
            }
            Packet::PingReq => self.stream.write_all(&[0xd0, 0])?,
            Packet::Disconnect => bail!("Принтер прервал передачу по Wi-Fi"),
            _ => {}
        }
        Ok(None)
    }

    fn send(&mut self, cmd: u16, data: Value) -> Result<String> {
        let request = token()?;
        let payload = json!({"Id": self.id, "Data": {"Cmd": cmd, "Data": data, "From": 0,
            "MainboardID": self.board, "RequestID": request,
            "TimeStamp": chrono::Utc::now().timestamp_millis()}});
        let mut buffer = BytesMut::new();
        Publish::new(
            format!("/sdcp/request/{}", self.board),
            QoS::AtMostOnce,
            serde_json::to_vec(&payload)?,
        )
        .write(&mut buffer)
        .map_err(|e| anyhow!("{e}"))?;
        self.stream.write_all(&buffer)?;
        Ok(request)
    }

    fn wait(&mut self, request: &str, file: Option<(&str, &FileOffer)>) -> Result<()> {
        let mut deadline = Instant::now() + if file.is_some() { STALL } else { HANDSHAKE };
        let mut acknowledged = false;
        let mut complete = false;
        let mut last_offset = 0;
        let mut last_checked = 0;
        let mut http_progress = 0;
        let mut percent = 0;
        while !acknowledged || (file.is_some() && !complete) {
            let Some(packet) = self.packet(deadline)? else {
                if let Some((_, offer)) = file
                    && offer.bytes_read() > http_progress
                {
                    http_progress = offer.bytes_read();
                    deadline = Instant::now() + STALL;
                    continue;
                }
                bail!(
                    "Принтер не подтвердил передачу. Проверьте Wi-Fi и доступ с принтера к компьютеру"
                );
            };
            let Some((topic, body)) = self.message(packet)? else {
                continue;
            };
            let data = &body["Data"];
            if topic.starts_with("/sdcp/response/") && data["RequestID"] == request {
                let code = &data["Data"]["Ack"];
                ensure!(
                    code.as_u64() == Some(0),
                    "Принтер отклонил команду передачи (Ack {code})"
                );
                acknowledged = true;
            }
            if let Some((name, offer)) = file
                && topic.starts_with("/sdcp/status/")
            {
                let size = offer.size;
                let status = &data["Status"];
                let info = &status["FileTransferInfo"];
                // Some firmware clears the name and counters in the terminal status.
                if info["Filename"]
                    .as_str()
                    .is_some_and(|n| !n.is_empty() && n != name)
                {
                    continue;
                }
                ensure!(
                    info["Status"] != 3,
                    "Принтер сообщил об ошибке при получении GOO"
                );
                let checked = info["CheckOffset"].as_u64().unwrap_or(0);
                if checked > last_checked {
                    last_checked = checked;
                    deadline = Instant::now() + STALL;
                }
                let offset = info["DownloadOffset"].as_u64().unwrap_or(0).min(size);
                if offset > last_offset {
                    last_offset = offset;
                    deadline = Instant::now() + STALL;
                    let current = offset * 100 / size;
                    if current > percent {
                        percent = current;
                        println!("Передача GOO · {percent}%");
                    }
                }
                complete |= info["Status"] == 2
                    && status["CurrentStatus"] == 0
                    && offer.bytes_read() == size
                    && !info["FileTotalSize"]
                        .as_u64()
                        .is_some_and(|n| n != 0 && n != size);
            }
        }
        Ok(())
    }
}

pub(super) fn upload(
    path: &Path,
    udp: UdpSocket,
    reply: &Value,
    board: String,
    ip: Ipv4Addr,
) -> Result<()> {
    let id = reply["Id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .context("Нет идентификатора SDCP")?;
    let name = path
        .file_name()
        .and_then(|s| s.to_str())
        .context("Неверное имя файла")?;
    ensure!(
        (name.ends_with(".ctb") || name.ends_with(".goo"))
            && name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b)),
        "Для передачи используйте имя из латиницы и цифр с окончанием .ctb или .goo"
    );
    let mut file = File::open(path)?;
    let size = file.metadata()?.len();
    ensure!(
        (1..=u32::MAX as u64).contains(&size),
        "Размер файла выходит за пределы SDCP v1"
    );
    let mut digest = Md5::new();
    io::copy(&mut file, &mut digest)?;
    let checksum = format!("{:x}", digest.finalize());
    let local = udp.local_addr()?.ip();
    let listener = TcpListener::bind((local, 0))?;
    listener.set_nonblocking(true)?;
    udp.send(format!("M66666 {}", listener.local_addr()?.port()).as_bytes())?;
    let deadline = Instant::now() + HANDSHAKE;
    let stream = loop {
        ensure!(
            Instant::now() < deadline,
            "Принтер не подключился. Проверьте доступ по TCP с принтера к компьютеру"
        );
        match listener.accept() {
            Ok((s, peer)) if peer.ip() == ip => break s,
            Ok(_) => continue,
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                thread::sleep(Duration::from_millis(30))
            }
            Err(e) => return Err(e.into()),
        }
    };
    stream.set_write_timeout(Some(HANDSHAKE))?;
    let mut session = Session {
        stream,
        input: BytesMut::new(),
        board,
        id: id.into(),
    };
    session.subscribe(deadline)?;
    for (cmd, args) in [
        (0, Value::Null),
        (1, Value::Null),
        (512, json!({"TimePeriod":5000})),
    ] {
        let request = session.send(cmd, args)?;
        session.wait(&request, None)?;
    }

    let offer = FileOffer::new(local, ip, file, size, &checksum, name.ends_with(".ctb"))?;
    let payload = json!({"Check":0, "CleanCache":0, "Compress":0, "FileSize":size,
        "Filename":name, "MD5":checksum, "URL":offer.url});
    println!("Принтер подключён · передача {name}");
    let request = session.send(256, payload)?;
    session.wait(&request, Some((name, &offer)))?;
    println!("Загружен {name} на {ip}");
    Ok(())
}