// SPDX-License-Identifier: AGPL-3.0-only
use super::token;
use anyhow::{Context, Result, anyhow};
use std::{
    fs::File,
    io::{self, Read, Seek},
    net::{IpAddr, Ipv4Addr},
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU64, Ordering},
    },
    thread,
    time::Duration,
};
use tiny_http::{Header, Method, Response, Server};

pub(super) struct FileOffer {
    pub size: u64,
    pub url: String,
    active: Arc<AtomicBool>,
    read: Arc<AtomicU64>,
}

struct Download<'a> {
    file: &'a mut File,
    read: &'a AtomicU64,
    active: &'a AtomicBool,
}

impl Read for Download<'_> {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        if !self.active.load(Ordering::Acquire) {
            return Ok(0);
        }
        let count = self.file.read(buffer)?;
        self.read.fetch_add(count as u64, Ordering::Release);
        Ok(count)
    }
}

impl FileOffer {
    pub(super) fn new(
        local: IpAddr,
        ip: Ipv4Addr,
        mut file: File,
        size: u64,
        checksum: &str,
        ctb: bool,
    ) -> Result<Self> {
        let server = Server::http((local, 0)).map_err(|e| anyhow!("{e}"))?;
        let port = server
            .server_addr()
            .to_ip()
            .context("Нет адреса HTTP")?
            .port();
        let extension = if ctb { "ctb" } else { "goo" };
        let route = format!("/{}.{extension}", token()?);
        let tag = Header::from_bytes("ETag", checksum).unwrap();
        let content = Header::from_bytes("Content-Type", "application/octet-stream").unwrap();
        let offer = Self {
            size,
            url: format!("http://${{ipaddr}}:{port}{route}"),
            active: Arc::new(AtomicBool::new(true)),
            read: Arc::new(AtomicU64::new(0)),
        };
        let active = Arc::clone(&offer.active);
        let read = Arc::clone(&offer.read);
        thread::Builder::new()
            .name("sdcp-print-http".into())
            .spawn(move || -> io::Result<()> {
                while active.load(Ordering::Acquire) {
                    let Some(req) = server.recv_timeout(Duration::from_millis(150))? else {
                        continue;
                    };
                    if req.remote_addr().map(|peer| peer.ip()) != Some(ip.into())
                        || req.url() != route
                    {
                        let _ = req.respond(Response::empty(404));
                        continue;
                    }
                    if !matches!(req.method(), Method::Get | Method::Head) {
                        let _ = req.respond(Response::empty(405));
                        continue;
                    }
                    if req.method() == &Method::Get {
                        file.rewind()?;
                        read.store(0, Ordering::Release);
                    }
                    let body = Download {
                        file: &mut file,
                        read: &read,
                        active: &active,
                    };
                    let response = Response::new(
                        200.into(),
                        vec![tag.clone(), content.clone()],
                        body,
                        Some(size as usize),
                        None,
                    )
                    .with_chunked_threshold(usize::MAX);
                    // The printer may reconnect and fetch the same URL again.
                    let _ = req.respond(response);
                }
                Ok(())
            })?;
        Ok(offer)
    }

    pub(super) fn bytes_read(&self) -> u64 {
        self.read.load(Ordering::Acquire)
    }
}

impl Drop for FileOffer {
    fn drop(&mut self) {
        self.active.store(false, Ordering::Release);
    }
}