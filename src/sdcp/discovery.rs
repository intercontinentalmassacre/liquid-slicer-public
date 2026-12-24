// SPDX-License-Identifier: AGPL-3.0-only
use crate::Printer;
use anyhow::{Context, Result, ensure};
use if_addrs::IfAddr;
use serde::Serialize;
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    io,
    net::{Ipv4Addr, SocketAddr, UdpSocket},
    time::{Duration, Instant},
};

#[derive(Serialize)]
pub struct Device {
    pub(super) board: String,
    name: String,
    ip: Ipv4Addr,
    pub(super) busy: bool,
}

pub(super) fn device(reply: &Value, printer: Printer, ip: Ipv4Addr) -> Result<Device> {
    let data = &reply["Data"];
    let attr = &data["Attributes"];
    let model = attr["MachineName"]
        .as_str()
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    ensure!(
        printer
            .0
            .sdcp
            .iter()
            .any(|n| model.strip_prefix("elegoo ").unwrap_or(&model) == n)
            && attr["ProtocolVersion"]
                .as_str()
                .is_some_and(|s| s.trim_start_matches(['v', 'V']).starts_with("1."))
            && attr["Capabilities"]
                .as_array()
                .is_some_and(|c| c.iter().any(|v| v == "FILE_TRANSFER")),
        "По адресу {ip} другая модель или отсутствует передача SDCP v1: {model}"
    );
    let board = attr["MainboardID"]
        .as_str()
        .filter(|s| !s.is_empty())
        .context("Нет идентификатора платы")?;
    let name = attr["Name"]
        .as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty() && !s.chars().any(char::is_control))
        .unwrap_or(&printer.0.name);
    let status = data["Status"]["CurrentStatus"]
        .as_u64()
        .context("Нет состояния принтера")?;
    Ok(Device {
        board: board.into(),
        name: name.into(),
        ip,
        busy: status != 0,
    })
}

pub fn discover(printer: Printer) -> Result<Vec<Device>> {
    ensure!(
        printer.0.sdcp_version == Some(1),
        "Автопоиск доступен для принтеров SDCP v1"
    );
    let mut targets = BTreeSet::new();
    for interface in if_addrs::get_if_addrs()? {
        if interface.is_oper_up()
            && !interface.is_loopback()
            && !interface.is_p2p()
            && let IfAddr::V4(v4) = interface.addr
            && let Some(broadcast) = v4.broadcast
            && !broadcast.is_unspecified()
        {
            targets.insert(broadcast);
        }
    }
    ensure!(!targets.is_empty(), "Нет подключения к локальной сети IPv4");
    let sock = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0))?;
    sock.set_broadcast(true)?;
    let mut devices = BTreeMap::new();
    let mut buffer = [0; 8192];
    for _ in 0..2 {
        let mut sent = false;
        for ip in &targets {
            sent |= sock.send_to(b"M99999", (*ip, 3000)).is_ok();
        }
        ensure!(sent, "Не удалось отправить запрос поиска в локальную сеть");
        let end = Instant::now() + Duration::from_millis(950);
        while let Some(left) = end.checked_duration_since(Instant::now()) {
            sock.set_read_timeout(Some(left.max(Duration::from_millis(1))))?;
            match sock.recv_from(&mut buffer) {
                Ok((len, SocketAddr::V4(peer))) => {
                    if let Ok(reply) = serde_json::from_slice(&buffer[..len])
                        && let Ok(found) = device(&reply, printer, *peer.ip())
                    {
                        devices.insert(found.board.clone(), found);
                    }
                }
                Err(e)
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut
                    ) =>
                {
                    break;
                }
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(e) => return Err(e.into()),
                _ => {}
            }
        }
    }
    let mut devices: Vec<_> = devices.into_values().collect();
    devices.sort_by_key(|d| (d.busy, d.name.to_lowercase(), d.ip));
    Ok(devices)
}
