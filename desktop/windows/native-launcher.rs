// SPDX-License-Identifier: AGPL-3.0-only
#![windows_subsystem = "windows"]

use std::collections::VecDeque;
use std::env;
use std::ffi::{OsStr, OsString};
use std::io::{self, BufRead, BufReader};
use std::os::windows::ffi::{OsStrExt, OsStringExt};
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};

#[link(name = "shell32")]
unsafe extern "system" {
    fn SHGetFolderPathW(hwnd: usize, csidl: i32, token: usize, flags: u32, path: *mut u16) -> i32;
}
#[link(name = "user32")]
unsafe extern "system" {
    fn MessageBoxW(hwnd: usize, text: *const u16, caption: *const u16, flags: u32) -> i32;
}

fn user_folder(csidl: i32) -> io::Result<PathBuf> {
    let mut buffer = [0u16; 260]; // SHGetFolderPathW writes at most MAX_PATH characters.
    let result = unsafe { SHGetFolderPathW(0, csidl, 0, 0, buffer.as_mut_ptr()) };
    if result < 0 {
        return Err(io::Error::other(format!(
            "Не удалось найти папку пользователя ({result:#x})."
        )));
    }
    let length = buffer.iter().position(|&n| n == 0).unwrap_or(buffer.len());
    Ok(PathBuf::from(OsString::from_wide(&buffer[..length])))
}

fn run() -> io::Result<()> {
    let executable = env::current_exe()?;
    let root = executable
        .parent()
        .ok_or_else(|| io::Error::other("Не найдена папка программы."))?;
    let runtime = root.join("runtime");
    let bin = runtime.join("bin");
    let old_path = env::var_os("PATH").unwrap_or_default();
    let path = env::join_paths(std::iter::once(bin.clone()).chain(env::split_paths(&old_path)))
        .map_err(io::Error::other)?;
    let mut child = Command::new(bin.join("python.exe"))
        .arg(root.join("app/liquid_slicer.py"))
        .args(env::args_os().skip(1))
        .env_remove("PYTHONHOME")
        .env_remove("PYTHONPATH")
        .env("PYTHONUTF8", "1")
        .env("PYTHONNOUSERSITE", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("PATH", path)
        .env("GI_TYPELIB_PATH", runtime.join("lib/girepository-1.0"))
        .env("XDG_DATA_DIRS", runtime.join("share"))
        .env("PANGOCAIRO_BACKEND", "fontconfig")
        .env(
            "GSETTINGS_SCHEMA_DIR",
            runtime.join("share/glib-2.0/schemas"),
        )
        .env(
            "LIQUID_CHROMIUM",
            root.join("browser/chrome-headless-shell-win64/chrome-headless-shell.exe"),
        )
        .env(
            "LIQUID_SLICER_STATE_DIR",
            user_folder(0x1c)?.join("Liquid Slicer/state"),
        )
        .env(
            "LIQUID_SLICER_OUTPUT_DIR",
            user_folder(5)?.join("Liquid Slicer"),
        )
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .creation_flags(0x08000000) // CREATE_NO_WINDOW
        .spawn()?;
    let mut tail = VecDeque::new();
    for line in BufReader::new(child.stderr.take().unwrap())
        .split(b'\n')
        .map_while(Result::ok)
    {
        if tail.len() == 15 {
            tail.pop_front();
        }
        tail.push_back(String::from_utf8_lossy(&line).into_owned());
    }
    let status = child.wait()?;
    if !status.success() {
        let details = Vec::from(tail).join("\n");
        return Err(io::Error::other(format!(
            "Редактор завершился с ошибкой ({status}).\n{details}"
        )));
    }
    Ok(())
}

fn wide(value: &str) -> Vec<u16> {
    OsStr::new(value).encode_wide().chain([0]).collect()
}

fn main() {
    if let Err(error) = run() {
        unsafe {
            MessageBoxW(
                0,
                wide(&error.to_string()).as_ptr(),
                wide("Liquid Slicer").as_ptr(),
                0x10,
            );
        }
        std::process::exit(1);
    }
}
