//! Install only the verified executable. The existing, pinned loader stays put.
//! The workbench and MCP may be using the old image: no process is terminated.
use super::{Outcome, Release, CURRENT, MAX_ZIP};
#[cfg(test)]
mod tests;
use std::{
    fs::{self, File, OpenOptions},
    io::{BufRead, BufReader, Cursor, Read, Write},
    os::windows::{
        ffi::OsStrExt,
        fs::{MetadataExt, OpenOptionsExt},
        process::CommandExt,
    },
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::mpsc,
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

const EXE: &str = "EchemSpan.exe";
const LOADER: &str = "WebView2Loader.dll";
const COMPONENTS: [&str; 6] = [
    EXE,
    LOADER,
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "DISCLAIMER.md",
    "CITATION.cff",
];
const LIMIT: u64 = 16 * 1024 * 1024;

fn unpack(release: &Release, bytes: &[u8]) -> Outcome<(Vec<u8>, Vec<u8>)> {
    if bytes.len() > MAX_ZIP
        || release.size != bytes.len()
        || crate::legacy::digest(bytes) != release.digest
    {
        return Err("integrity");
    }
    let mut zip = zip::ZipArchive::new(Cursor::new(bytes)).map_err(|_| "integrity")?;
    if zip.len() != COMPONENTS.len() {
        return Err("integrity");
    }
    let mut exe = Vec::new();
    let mut loader = Vec::new();
    // Never extract a path supplied by the archive. Reject new runtime
    // dependencies until the installer has been updated to support them.
    for name in COMPONENTS {
        let key = format!("EchemSpan/{name}");
        let mut entry = zip.by_name(&key).map_err(|_| "integrity")?;
        let size = entry.size();
        let limit = if name == EXE { LIMIT } else { 1024 * 1024 };
        if entry.name_raw() != key.as_bytes()
            || entry.is_symlink()
            || !entry.is_file()
            || entry.encrypted()
            || !(1..=limit).contains(&size)
        {
            return Err("integrity");
        }
        let mut buf = Vec::new();
        (&mut entry)
            .take(size + 1)
            .read_to_end(&mut buf)
            .map_err(|_| "integrity")?;
        if buf.len() as u64 != size {
            return Err("integrity");
        }
        match name {
            EXE => exe = buf,
            LOADER => loader = buf,
            _ => (),
        }
    }
    if !exe.starts_with(b"MZ") || (exe.len() + loader.len()) as u64 > LIMIT {
        return Err("integrity");
    }
    if !crate::offline::matches_loader(&loader) {
        return Err("unsupported");
    }
    Ok((exe, loader))
}

fn write_new(path: &Path, bytes: &[u8]) -> Outcome<()> {
    let mut file = File::create_new(path).map_err(|_| "storage")?;
    file.write_all(bytes)
        .and_then(|_| file.sync_all())
        .map_err(|_| "storage")
}

// This lock belongs to the portable installation, even when two Windows
// accounts share it. Windows removes the newly created lock on handle close.
fn installation_lock(folder: &Path) -> Outcome<File> {
    OpenOptions::new()
        .write(true)
        .create_new(true)
        .share_mode(0)
        .custom_flags(0x04000000 | 0x00200000)
        .open(folder.join(".echemspan-update.lock"))
        .map_err(|e| {
            if e.kind() == std::io::ErrorKind::AlreadyExists {
                "busy"
            } else {
                "storage"
            }
        })
}

fn pin(path: &Path, directory: bool) -> Outcome<File> {
    let file = OpenOptions::new()
        .read(true)
        .share_mode(if directory { 3 } else { 1 })
        .custom_flags(0x00200000 | if directory { 0x02000000 } else { 0 })
        .open(path)
        .map_err(|_| "locked")?;
    let info = file.metadata().map_err(|_| "locked")?;
    if info.file_attributes() & 0x400 != 0 || directory != info.is_dir() {
        return Err("unsupported");
    }
    Ok(file)
}

struct Stage {
    dir: PathBuf,
    handle: Option<File>,
    preserve: bool,
}
impl Stage {
    fn create(folder: &Path) -> Outcome<Self> {
        let id = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|_| "storage")?
            .as_nanos();
        let dir = folder.join(format!(".echemspan-update-{}-{id}", std::process::id()));
        fs::create_dir(&dir).map_err(|_| "storage")?;
        let handle = Some(pin(&dir, true)?);
        Ok(Self {
            dir,
            handle,
            preserve: false,
        })
    }
}
impl Drop for Stage {
    fn drop(&mut self) {
        for file in [EXE, LOADER, "report.json", "previous.bin"] {
            if self.preserve && file == "previous.bin" {
                continue;
            }
            let _ = fs::remove_file(self.dir.join(file));
        }
        self.handle.take();
        let _ = fs::remove_dir(&self.dir);
    }
}

fn check_candidate(dir: &Path, expected: &str) -> Outcome<()> {
    let log = dir.join("report.json");
    let mut child = Command::new(dir.join(EXE))
        .arg("--self-test")
        .current_dir(dir)
        .creation_flags(0x08000000)
        .stdin(Stdio::null())
        .stdout(File::create_new(&log).map_err(|_| "storage")?)
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "install")?;
    let started = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(s)) if s.success() => break,
            Ok(Some(_)) => return Err("install"),
            Ok(None) if started.elapsed() < Duration::from_secs(90) => {
                thread::sleep(Duration::from_millis(100))
            }
            _ => {
                // Only the isolated, hidden self-test started immediately above.
                let _ = child.kill();
                let _ = child.wait();
                return Err("install");
            }
        }
    }
    let output = crate::offline::read_file(&log, 8 * 1024 * 1024).map_err(|_| "install")?;
    let report: serde_json::Value = serde_json::from_slice(&output).map_err(|_| "install")?;
    if report["appVersion"] != expected
        || report.get("error").is_some()
        || report["routes"].as_array().is_none_or(|a| a.len() < 8)
        || report["overflow"] != false
    {
        return Err("install");
    }
    Ok(())
}

fn replace(target: &Path, source: &Path) -> Outcome<()> {
    #[link(name = "kernel32")]
    extern "system" {
        fn ReplaceFileW(
            target: *const u16,
            replacement: *const u16,
            backup: *const u16,
            flags: u32,
            exclude: *mut std::ffi::c_void,
            reserved: *mut std::ffi::c_void,
        ) -> i32;
    }
    let wide = |p: &Path| p.as_os_str().encode_wide().chain([0]).collect::<Vec<u16>>();
    let target = wide(target);
    let source = wide(source);
    if unsafe {
        ReplaceFileW(
            target.as_ptr(),
            source.as_ptr(),
            std::ptr::null(),
            0,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
        )
    } == 0
    {
        Err("locked")
    } else {
        Ok(())
    }
}

// A successful CreateProcess alone is not enough. Wait for the replacement
// workbench to finish loading its frontend before allowing it to become visible.
pub(crate) fn acknowledge_restart(show: impl FnOnce() -> Outcome<()>) -> Outcome<()> {
    let mut out = std::io::stdout().lock();
    writeln!(out, "READY {CURRENT}")
        .and_then(|_| out.flush())
        .map_err(|_| "install")?;
    let mut go = [0u8; 1];
    std::io::stdin()
        .read_exact(&mut go)
        .map_err(|_| "install")?;
    if go != [1] {
        return Err("install");
    }
    show()?;
    writeln!(out, "SHOWN {CURRENT}")
        .and_then(|_| out.flush())
        .map_err(|_| "install")
}

fn restart(path: &Path, expected: &str) -> Outcome<()> {
    let mut child = Command::new(path)
        .arg("--restart-after-update")
        .current_dir(path.parent().ok_or("unsupported")?)
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "install")?;
    handshake(&mut child, expected)
}

fn handshake(child: &mut std::process::Child, expected: &str) -> Outcome<()> {
    let output = child.stdout.take().ok_or("install")?;
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        for line in BufReader::new(output.take(256)).lines().take(2) {
            if tx.send(line.unwrap_or_default()).is_err() {
                break;
            }
        }
    });
    if rx
        .recv_timeout(Duration::from_secs(45))
        .is_ok_and(|line| line == format!("READY {expected}"))
        && child
            .stdin
            .as_mut()
            .is_some_and(|input| input.write_all(&[1]).is_ok())
        && rx
            .recv_timeout(Duration::from_secs(15))
            .is_ok_and(|line| line == format!("SHOWN {expected}"))
    {
        return Ok(());
    }
    // Closing the pipe cancels a child still waiting for permission to show.
    drop(child.stdin.take());
    Err("install")
}

fn switch(
    stage: &mut Stage,
    target: &Path,
    launch: impl FnOnce(&Path) -> Outcome<()>,
) -> Outcome<()> {
    let backup = stage.dir.join("previous.bin");
    let source = stage.dir.join(EXE);
    let previous = crate::offline::read_file(target, LIMIT).map_err(|_| "locked")?;
    write_new(&backup, &previous)?;
    if let Err(e) = replace(target, &source) {
        if !target.exists() && fs::rename(&backup, target).is_err() {
            stage.preserve = true;
            return Err("recovery");
        }
        return Err(e);
    }
    if launch(target).is_err() {
        if replace(target, &backup).is_err() {
            stage.preserve = true;
            return Err("recovery");
        }
        return Err("install");
    }
    Ok(())
}

pub(super) fn run(release: &Release, bytes: &[u8]) -> Outcome<()> {
    let (exe, loader) = unpack(release, bytes)?;
    let target = std::env::current_exe().map_err(|_| "unsupported")?;
    if !target
        .file_name()
        .is_some_and(|s| s.eq_ignore_ascii_case(EXE))
    {
        return Err("unsupported");
    }
    let parent = target.parent().ok_or("unsupported")?;
    let _folder = pin(parent, true)?;
    let _installation = installation_lock(parent)?;
    let _loader = pin(&parent.join(LOADER), false)?;
    let current = pin(&target, false)?;
    let mut stage = Stage::create(parent)?;
    let entry = stage.dir.join(EXE);
    let dll = stage.dir.join(LOADER);
    write_new(&entry, &exe)?;
    write_new(&dll, &loader)?;
    let candidate = pin(&entry, false)?;
    let _library = pin(&dll, false)?;
    check_candidate(&stage.dir, &release.version)?;
    drop(candidate);
    drop(current);
    switch(&mut stage, &target, |path| {
        let _guard = pin(path, false)?;
        if crate::offline::read_file(path, LIMIT).map_err(|_| "integrity")? != exe {
            return Err("integrity");
        }
        restart(path, &release.version)
    })
}
