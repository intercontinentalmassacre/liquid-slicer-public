use crate::Printer;
use anyhow::{Context, Result, ensure};
use md5::{Digest, Md5};
use serde_json::Value;
use std::{
    fs::File,
    io::{self, Read, Seek, Write},
    net::{Ipv4Addr, UdpSocket},
    path::Path,
    process::{Command, Stdio},
    time::Duration,
};

mod discovery;
mod v1;
pub use discovery::discover;

fn token() -> Result<String> {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes).map_err(|error| anyhow::anyhow!("SDCP request ID: {error}"))?;
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    Ok(format!("{:032x}", u128::from_be_bytes(bytes)))
}

pub fn transfer(path: &Path, ip: Ipv4Addr, printer: Printer, board_id: Option<&str>) -> Result<()> {
    let sock = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0))?;
    sock.set_read_timeout(Some(Duration::from_secs(4)))?;
    sock.connect((ip, 3000))?;
    sock.send(b"M99999")?;
    let mut buf = [0; 8192];
    let n = sock
        .recv(&mut buf)
        .context("Принтер не ответил. Проверьте IP и подключение к локальной сети")?;
    let reply: Value = serde_json::from_slice(&buf[..n])?;
    if printer.0.sdcp_version == Some(1) {
        let device = discovery::device(&reply, printer, ip)?;
        ensure!(
            board_id.is_none_or(|id| id == device.board),
            "Адрес теперь принадлежит другому принтеру. Обновите список."
        );
        ensure!(!device.busy, "Принтер занят");
        return v1::upload(path, sock, &reply, device.board, ip);
    }
    let data = &reply["Data"];
    ensure!(board_id.is_none_or(|id| data["MainboardID"].as_str() == Some(id)),
            "Адрес теперь принадлежит другому принтеру");
    let model = data["MachineName"]
        .as_str()
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    let model = model.strip_prefix("elegoo ").unwrap_or(&model);
    let matches = printer.0.sdcp.iter().any(|name| name == model);
    ensure!(
        matches
            && data["BrandName"]
                .as_str()
                .is_some_and(|s| s.eq_ignore_ascii_case("elegoo"))
            && data["ProtocolVersion"]
                .as_str()
                .is_some_and(|s| s.trim_start_matches(['v', 'V']).starts_with("3.")),
        "Адрес {ip} сообщил другую модель или протокол: {model}"
    );
    upload(path, ip)
}

fn upload(path: &Path, ip: Ipv4Addr) -> Result<()> {
    let name = path
        .file_name()
        .and_then(|s| s.to_str())
        .context("Неверное имя файла")?;
    ensure!(
        (name.ends_with(".ctb") || name.ends_with(".goo"))
            && name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b)),
        "Для передачи используйте имя из латиницы, цифр, точки, дефиса или подчёркивания с окончанием .ctb или .goo"
    );
    let mut input = File::open(path)?;
    let size = input.metadata()?.len();
    ensure!(size > 0, "Файл пуст");
    let mut digest = Md5::new();
    io::copy(&mut input, &mut digest)?;
    let checksum = format!("S-File-MD5={:x}", digest.finalize());
    input.rewind()?;
    let uuid = token()?;
    let endpoint = format!("http://{ip}:3030/uploadFile/upload");
    let mut buf = vec![0; 1024 * 1024];
    let mut offset = 0;
    while offset < size {
        let n = (size - offset).min(buf.len() as u64) as usize;
        input.read_exact(&mut buf[..n])?;
        let mut child = Command::new("curl")
            .args([
                "--disable",
                "--noproxy",
                "*",
                "--fail",
                "--silent",
                "--show-error",
                "--connect-timeout",
                "5",
                "--max-time",
                "90",
            ])
            .args([
                "--form-string",
                &checksum,
                "--form-string",
                "Check=1",
                "--form-string",
                &format!("Offset={offset}"),
                "--form-string",
                &format!("Uuid={uuid}"),
                "--form-string",
                &format!("TotalSize={size}"),
                "--form",
                &format!("File=@-;filename={name};type=application/octet-stream"),
                &endpoint,
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .context("curl")?;
        let write = child
            .stdin
            .take()
            .context("stdin curl")?
            .write_all(&buf[..n]);
        let out = child.wait_with_output()?;
        ensure!(
            out.status.success(),
            "Передача прервана на байте {offset}: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        write?;
        let reply: Value =
            serde_json::from_slice(&out.stdout).context("Недопустимый ответ принтера")?;
        ensure!(
            reply["success"] == true && reply["code"] == "000000",
            "Принтер отклонил блок {offset}: {reply}"
        );
        offset += n as u64;
        println!(
            "Передача · {:.0}% ({offset}/{size})",
            100.0 * offset as f64 / size as f64
        );
    }
    println!("Загружен {name} на {ip}");
    Ok(())
}