//! Locked, application-owned temporary directories.
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    path::{Path, PathBuf},
    sync::Mutex,
    time::{SystemTime, UNIX_EPOCH},
};
use tauri::Manager;
const MARK: &str = ".echemspan-owner-v1";
fn root() -> PathBuf {
    std::env::temp_dir().join("EchemSpan-private-v1")
}
fn invalid() -> io::Error {
    io::ErrorKind::InvalidData.into()
}
fn ordinary(m: &fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if m.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    !m.is_symlink()
}
// Hold directories without sharing deletion. Never traverse junctions.
fn pin(path: &Path) -> io::Result<File> {
    let mut opt = OpenOptions::new();
    opt.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        opt.share_mode(3).custom_flags(0x02000000 | 0x00200000);
    }
    if !ordinary(&fs::symlink_metadata(path)?) {
        return Err(invalid());
    }
    let f = opt.open(path)?;
    let m = f.metadata()?;
    if !ordinary(&m) || !m.is_dir() {
        return Err(invalid());
    }
    Ok(f)
}
fn marker(dir: &Path, create: bool) -> io::Result<File> {
    let path = dir.join(MARK);
    let mut opt = OpenOptions::new();
    opt.read(true).write(create).create_new(create);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        opt.share_mode(0).custom_flags(0x00200000);
    }
    if !create {
        let m = fs::symlink_metadata(&path)?;
        if !ordinary(&m) || !m.is_file() || m.len() > 100 {
            return Err(invalid());
        }
    }
    let mut f = opt.open(path)?;
    #[cfg(not(windows))]
    f.try_lock()?;
    let expected = format!(
        "EchemSpan/scratch/1/{}",
        dir.file_name()
            .and_then(|s| s.to_str())
            .ok_or_else(invalid)?
    );
    if create {
        f.write_all(expected.as_bytes())?
    } else {
        let mut actual = String::new();
        (&mut f).take(101).read_to_string(&mut actual)?;
        if actual != expected {
            return Err(invalid());
        }
    }
    Ok(f)
}
pub struct Inputs(pub PathBuf, Option<(File, File)>, #[allow(dead_code)] File);
impl Drop for Inputs {
    fn drop(&mut self) {
        if let Some((lock, top)) = self.1.take() {
            let _ = dispose(&self.0, lock, top, false);
        }
    }
}
fn create(base: &Path) -> io::Result<Inputs> {
    fs::create_dir_all(base)?;
    let _root = pin(base)?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(io::Error::other)?
        .as_nanos();
    for i in 0..32 {
        let dir = base.join(format!("{}-{}", std::process::id(), now + i));
        match fs::create_dir(&dir) {
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            result => result?,
        }
        let _pin = pin(&dir)?;
        let lock = marker(&dir, true)?;
        return Ok(Inputs(dir, Some((lock, _pin)), _root));
    }
    Err(io::ErrorKind::AlreadyExists.into())
}
pub fn temporary() -> Result<Inputs, String> {
    create(&root()).map_err(|e| e.to_string())
}
// Bind each extracted file to its expected basename without storing a path list.
pub fn sample_dir(base: &Path, index: usize, name: &str) -> PathBuf {
    use sha2::{Digest, Sha256};
    let digest = Sha256::digest(name.as_bytes());
    base.join(format!(
        "{}-{:016x}",
        index,
        u64::from_le_bytes(digest[..8].try_into().unwrap())
    ))
}
fn digits(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit())
}
fn artifact(name: &str) -> bool {
    if matches!(
        name,
        "chart.html"
            | "synthetic_chi_case1.txt"
            | "original.tafelproj"
            | "Graph.otpu"
            | "Template.opju"
            | "Graph.opju"
            | "Graph.svg"
            | "Graph.png"
            | "Clean.png"
            | "measured.svg"
            | "fitted.svg"
            | "measured.png"
            | "fitted.png"
            | "results.bin"
    ) {
        return true;
    }
    let Some(s) = name.strip_suffix(".bin") else {
        return false;
    };
    ["xy", "c", "o"]
        .iter()
        .any(|p| s.strip_prefix(p).is_some_and(digits))
        || s.strip_prefix("audit")
            .and_then(|s| s.split_once('_'))
            .is_some_and(|(a, b)| digits(a) && digits(b))
}
// Preflight before deleting. Extracted inputs have one file per sample index.
fn dispose(dir: &Path, lock: File, top: File, stale: bool) -> io::Result<()> {
    let mut files = Vec::new();
    let mut folders = Vec::new();
    for entry in fs::read_dir(dir)? {
        let path = entry?.path();
        let name = path
            .file_name()
            .and_then(|s| s.to_str())
            .ok_or_else(invalid)?;
        if name == MARK {
            continue;
        }
        let m = fs::symlink_metadata(&path)?;
        if !ordinary(&m) {
            return Err(invalid());
        }
        let probe_file = !stale
            && (cfg!(test)
                || matches!(
                    name,
                    "EchemSpan.esproj"
                        | "EchemSpan.xlsx"
                        | "EchemSpan.opju"
                        | "EchemSpan.png"
                        | "EchemSpan.tafelproj"
                        | "Preview.png"
                        | "Preview.csv"
                        | "Preview.pdf"
                        | "Preview.tiff"
                        | "Preview.svg"
                        | "updates-v1.json"
                        | "updates-settings.lock"
                ));
        if m.is_file() && (probe_file || artifact(name)) {
            files.push(path);
            continue;
        }
        let index = name
            .split_once('-')
            .and_then(|(i, _)| i.parse::<usize>().ok());
        let sample = index.is_some();
        if !m.is_dir() || (!sample && !name.strip_prefix("plot").is_some_and(digits)) {
            return Err(invalid());
        }
        let handle = pin(&path)?;
        for (i, item) in fs::read_dir(&path)?.enumerate() {
            let item = item?;
            let meta = item.metadata()?;
            let known = if let Some(index) = index {
                i == 0
                    && sample_dir(dir, index, item.file_name().to_str().ok_or_else(invalid)?)
                        == path
            } else {
                artifact(item.file_name().to_str().ok_or_else(invalid)?)
            };
            if !ordinary(&meta) || !meta.is_file() || !known {
                return Err(invalid());
            }
            files.push(item.path());
        }
        folders.push((path, handle));
    }
    for p in files {
        fs::remove_file(p)?
    }
    for (p, h) in folders {
        drop(h);
        fs::remove_dir(p)?
    }
    drop(lock);
    fs::remove_file(dir.join(MARK))?;
    drop(top);
    fs::remove_dir(dir)
}
#[derive(Default, Clone, Copy, serde::Serialize)]
pub struct Status {
    enabled: bool,
    removed: usize,
    skipped: usize,
}
fn sweep(base: &Path, enabled: bool) -> Status {
    let mut status = Status {
        enabled,
        ..Default::default()
    };
    let mut scan = || -> io::Result<()> {
        let _root = pin(base)?;
        for entry in fs::read_dir(base)? {
            let entry = entry?;
            let name = entry.file_name();
            if !name
                .to_str()
                .and_then(|s| s.split_once('-'))
                .is_some_and(|(a, b)| digits(a) && digits(b))
            {
                continue;
            }
            let dir = entry.path();
            let attempt = || -> io::Result<()> {
                let h = pin(&dir)?;
                let lock = marker(&dir, false)?;
                dispose(&dir, lock, h, true)
            };
            if attempt().is_ok() {
                status.removed += 1
            } else {
                status.skipped += 1
            }
        }
        Ok(())
    };

    if let Err(e) = scan() {
        if e.kind() != io::ErrorKind::NotFound {
            status.skipped += 1
        }
    }
    status
}
pub struct Privacy {
    flag: Option<PathBuf>,
    base: PathBuf,
    status: Mutex<Status>,
}
fn disabled(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| ordinary(&m) && m.is_file() && m.len() == 3)
        && fs::read(path).is_ok_and(|b| b == b"off")
}
fn startup(flag: Option<&Path>, base: &Path, probe: bool) -> Status {
    let enabled = !flag.is_some_and(disabled);
    if enabled && !probe {
        sweep(base, true)
    } else {
        Status {
            enabled,
            ..Default::default()
        }
    }
}
pub fn setup(app: &tauri::App, probe: bool, scratch: Option<&Path>) -> io::Result<()> {
    // Exercise real IPC during self-test without reading or changing user settings.
    let (base, flag) = if probe {
        let scratch = scratch.ok_or_else(invalid)?;
        let base = scratch.join("probe-cache");
        let flag = scratch.join("probe-flag");
        (base, Some(flag))
    } else {
        (
            root(),
            app.path()
                .app_local_data_dir()
                .ok()
                .map(|p| p.join("privacy-startup-v1")),
        )
    };
    let status = startup(flag.as_deref(), &base, probe);
    app.manage(Privacy {
        flag,
        base,
        status: Mutex::new(status),
    });
    Ok(())
}
#[tauri::command]
pub fn privacy_status(state: tauri::State<Privacy>) -> Result<Status, ()> {
    let mut status = state.status.lock().map_err(|_| ())?;
    status.enabled = !state.flag.as_deref().is_some_and(disabled);
    Ok(*status)
}
fn preference(path: &Path, enabled: bool) -> io::Result<()> {
    let parent = path.parent().ok_or_else(invalid)?;
    fs::create_dir_all(parent)?;
    let _pin = pin(parent)?;
    if enabled {
        if disabled(path) {
            fs::remove_file(path)?
        }
    } else if !disabled(path) {
        File::create_new(path)?.write_all(b"off")?;
    }
    Ok(())
}
#[tauri::command]
pub fn privacy_set(state: tauri::State<Privacy>, enabled: bool) -> Result<Status, ()> {
    let mut status = state.status.lock().map_err(|_| ())?;
    preference(state.flag.as_deref().ok_or(())?, enabled).map_err(|_| ())?;
    status.enabled = enabled;
    Ok(*status)
}
#[tauri::command]
pub async fn privacy_clear(state: tauri::State<'_, Privacy>) -> Result<Status, ()> {
    let base = state.base.clone();
    let mut result = tauri::async_runtime::spawn_blocking(move || sweep(&base, true))
        .await
        .map_err(|_| ())?;
    let mut status = state.status.lock().map_err(|_| ())?;
    result.enabled = !state.flag.as_deref().is_some_and(disabled);
    *status = result;
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Sandbox(PathBuf);
    impl Sandbox {
        fn new() -> Self {
            let p = std::env::temp_dir().join(format!(
                "privacy-test-{}-{}",
                std::process::id(),
                SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .unwrap()
                    .as_nanos()
            ));
            fs::create_dir(&p).unwrap();
            Self(p)
        }
    }
    impl Drop for Sandbox {
        fn drop(&mut self) {
            fs::remove_dir_all(&self.0).unwrap();
        }
    }
    fn abandon(mut g: Inputs) -> PathBuf {
        drop(g.1.take());
        g.0.clone()
    }
    #[test]
    fn startup_manual_and_live_projects() {
        let t = Sandbox::new();
        let base = t.0.join("managed");
        let flag = t.0.join("prefs/switch");
        let active = create(&base).unwrap();
        let active_dir = active.0.clone();
        let path = active.0.join("chart.html");
        fs::write(&path, b"synthetic").unwrap();
        let old = abandon(create(&base).unwrap());
        let sample = sample_dir(&old, 0, "demo.txt");
        fs::create_dir(&sample).unwrap();
        fs::write(sample.join("demo.txt"), b"example").unwrap();
        fs::create_dir(old.join("plot0")).unwrap();
        fs::write(old.join("plot0/xy1.bin"), b"example").unwrap();
        let legacy = t.0.join("EchemSpan-1-2");
        fs::create_dir(&legacy).unwrap();
        let original = t.0.join("original.txt");
        fs::write(&original, b"keep").unwrap();
        assert_eq!(startup(Some(&flag), &base, true).removed, 0);
        let status = startup(Some(&flag), &base, false);
        assert!(status.enabled);
        assert_eq!((status.removed, status.skipped), (1, 1));
        assert!(!old.exists());
        assert!(path.is_file() && legacy.is_dir() && original.is_file());
        preference(&flag, false).unwrap();
        let orphan = abandon(create(&base).unwrap());
        assert!(!startup(Some(&flag), &base, false).enabled);
        assert!(orphan.is_dir());
        assert_eq!(sweep(&base, false).removed, 1);
        preference(&flag, true).unwrap();
        assert!(startup(Some(&flag), &base, false).enabled);
        drop(active);
        assert!(!active_dir.exists());
    }
    #[test]
    fn reject_unmarked_wrong_marker_and_unexpected_files() {
        let t = Sandbox::new();
        let base = &t.0;
        let other = base.join("12-34");
        fs::create_dir(&other).unwrap();
        let malformed = abandon(create(base).unwrap());
        fs::write(malformed.join(MARK), b"wrong").unwrap();
        let mixed = abandon(create(base).unwrap());
        fs::write(mixed.join("chart.html"), b"test").unwrap();
        fs::write(mixed.join("saved.esproj"), b"preserve").unwrap();
        let replaced = abandon(create(base).unwrap());
        let sample = sample_dir(&replaced, 0, "input.txt");
        fs::create_dir(&sample).unwrap();
        fs::write(sample.join("other.txt"), b"preserve").unwrap();
        let status = sweep(base, true);
        assert_eq!((status.removed, status.skipped), (0, 4));
        assert!(
            other.is_dir()
                && malformed.is_dir()
                && mixed.join("chart.html").is_file()
                && sample.join("other.txt").is_file()
        );
    }
}
