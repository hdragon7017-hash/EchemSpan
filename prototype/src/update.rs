//! Desktop-only GitHub release checks. No URLs or executable paths come from IPC.
mod install;
#[cfg(test)]
mod tests;
mod transport;
pub(crate) use install::acknowledge_restart;

use serde::{Deserialize, Serialize};
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    os::windows::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    sync::atomic::{AtomicBool, Ordering},
    time::{SystemTime, UNIX_EPOCH},
};
use tauri::Manager;

const CURRENT: &str = env!("CARGO_PKG_VERSION");
const DAY: u64 = 24 * 60 * 60;
const MAX_ZIP: usize = 16 * 1024 * 1024;
type Outcome<T> = Result<T, &'static str>;

fn version(s: &str) -> Option<[u32; 3]> {
    let mut parts = s.split('.');
    let mut result = [0; 3];
    for n in &mut result {
        let p = parts.next()?;
        if p.is_empty()
            || (p.len() > 1 && p.starts_with('0'))
            || !p.bytes().all(|b| b.is_ascii_digit())
        {
            return None;
        }
        *n = p.parse().ok()?;
    }
    parts.next().is_none().then_some(result)
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
struct Release {
    version: String,
    notes: String,
    size: usize,
    digest: String,
}

fn release(bytes: &[u8], current: &str) -> Outcome<Option<Release>> {
    #[derive(Deserialize)]
    struct Listing {
        tag_name: String,
        draft: bool,
        prerelease: bool,
        body: Option<String>,
        assets: Vec<serde_json::Value>,
    }
    let listing: Listing = serde_json::from_slice(bytes).map_err(|_| "metadata")?;
    if listing.draft || listing.prerelease {
        return Err("metadata");
    }
    let tag = listing.tag_name.strip_prefix('v').ok_or("metadata")?;
    if version(tag).ok_or("metadata")? <= version(current).ok_or("metadata")? {
        return Ok(None);
    }
    let name = format!("EchemSpan-v{tag}-Windows-x64.zip");
    let mut matches = listing.assets.iter().filter(|a| a["name"] == name);
    let asset = matches.next().ok_or("metadata")?;
    if matches.next().is_some() || asset["state"] != "uploaded" {
        return Err("metadata");
    }
    let size = asset["size"]
        .as_u64()
        .filter(|&n| n > 0 && n <= MAX_ZIP as u64)
        .ok_or("metadata")? as usize;
    let digest = asset["digest"]
        .as_str()
        .and_then(|s| s.strip_prefix("sha256:"))
        .filter(|s| s.len() == 64 && s.bytes().all(|c| c.is_ascii_hexdigit()))
        .ok_or("metadata")?
        .to_ascii_lowercase();
    let notes = listing
        .body
        .unwrap_or_default()
        .chars()
        .filter(|&ch| !ch.is_control() || matches!(ch, '\n' | '\t'))
        .take(12000)
        .collect();
    Ok(Some(Release {
        version: tag.into(),
        notes,
        size,
        digest,
    }))
}

#[derive(Serialize, Deserialize)]
#[serde(default)]
struct Preferences {
    enabled: bool,
    skipped: Option<String>,
    later_until: u64,
    last_check: Option<u64>,
    // This cache is for display only. Installation always rechecks GitHub.
    release: Option<Release>,
}
impl Default for Preferences {
    fn default() -> Self {
        Self {
            enabled: true,
            skipped: None,
            later_until: 0,
            last_check: None,
            release: None,
        }
    }
}
fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
}

impl Preferences {
    fn due(&self, time: u64) -> bool {
        self.enabled
            && self
                .last_check
                .is_none_or(|last| last > time || time - last >= DAY)
    }
    fn view(&self, time: u64) -> serde_json::Value {
        let release = self
            .release
            .as_ref()
            .filter(|r| version(&r.version) > version(CURRENT));
        let notify = self.enabled
            && time >= self.later_until
            && release.is_some_and(|r| self.skipped.as_deref() != Some(&r.version));
        serde_json::json!({
            "current": CURRENT, "enabled": self.enabled, "lastCheck": self.last_check,
            "skipped": self.skipped, "notify": notify, "release": release.map(|r|
                serde_json::json!({"version":r.version,"notes":r.notes,"size":r.size}))
        })
    }
    fn change(&mut self, action: &str, time: u64) -> Outcome<()> {
        match action {
            "enable" => self.enabled = true,
            "disable" => self.enabled = false,
            "skip" => self.skipped = Some(self.release.as_ref().ok_or("stale")?.version.clone()),
            "later" => self.later_until = time.saturating_add(DAY),
            "reset" => {
                self.skipped = None;
                self.later_until = 0;
            }
            _ => return Err("unsupported"),
        }
        Ok(())
    }
}

pub(crate) struct Updater {
    folder: Option<PathBuf>,
    network: bool,
    installing: AtomicBool,
    checking: AtomicBool,
}
pub(crate) fn setup(app: &tauri::App, probe: bool, standalone: bool, scratch: Option<&Path>) {
    let folder = if probe {
        scratch.map(Path::to_owned)
    } else {
        app.path().app_local_data_dir().ok()
    };
    let mode = std::env::args_os().nth(1);
    let home = mode.as_deref().and_then(|s| s.to_str()).is_none_or(|s| {
        !s.starts_with('-') || matches!(s, "--native-home" | "--classic" | "--restart-after-update")
    });
    app.manage(Updater {
        folder,
        network: !probe && standalone && home,
        installing: AtomicBool::new(false),
        checking: AtomicBool::new(false),
    });
}
impl Updater {
    pub(crate) fn installing(&self) -> bool {
        self.installing.load(Ordering::Acquire)
    }
    fn root(&self) -> Outcome<&Path> {
        let folder = self.folder.as_deref().ok_or("storage")?;
        fs::create_dir_all(folder).map_err(|_| "storage")?;
        Ok(folder)
    }
    // Separate short-lived settings lock and long-lived installation lock.
    // A slow or offline network must never block access to preferences.
    fn lock(&self, name: &str) -> Outcome<File> {
        let lock = OpenOptions::new()
            .write(true)
            .read(true)
            .create(true)
            .truncate(false)
            .custom_flags(0x00200000)
            .open(self.root()?.join(name))
            .map_err(|_| "storage")?;
        lock.try_lock().map_err(|_| "busy")?;
        Ok(lock)
    }
    fn read(&self) -> Outcome<Preferences> {
        let path = self.root()?.join("updates-v1.json");
        match fs::symlink_metadata(&path) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Preferences::default()),
            Ok(m) if m.is_file() && m.file_attributes() & 0x400 == 0 && m.len() <= 128 * 1024 => (),
            _ => return Err("storage"),
        }
        let mut data = Vec::new();
        File::open(path)
            .and_then(|f| f.take(128 * 1024 + 1).read_to_end(&mut data))
            .map_err(|_| "storage")?;
        serde_json::from_slice(&data).map_err(|_| "storage")
    }
    fn write(&self, p: &Preferences) -> Outcome<()> {
        let root = self.root()?;
        let path = root.join("updates-v1.json");
        let tmp = root.join(format!(".updates-{}-{}.tmp", std::process::id(), now()));
        let mut file = File::create_new(&tmp).map_err(|_| "storage")?;
        let bytes = serde_json::to_vec(p).map_err(|_| "storage")?;
        let result = file.write_all(&bytes).and_then(|_| file.sync_all());
        drop(file);
        result.and_then(|_| fs::rename(&tmp, &path)).map_err(|_| {
            let _ = fs::remove_file(&tmp);
            "storage"
        })
    }
    fn check(
        &self,
        manual: bool,
        fetch: impl FnOnce() -> Outcome<Vec<u8>>,
    ) -> Outcome<serde_json::Value> {
        if !self.network {
            return Err("disabled");
        }
        if self.installing() || self.checking.swap(true, Ordering::AcqRel) {
            return Err("busy");
        }
        let _guard = Busy(&self.checking);
        let _check_lock = self.lock("updates-check.lock")?;
        {
            let _lock = self.lock("updates-settings.lock")?;
            let mut prefs = self.read()?;
            let time = now();
            if !manual && !prefs.due(time) {
                return Ok(prefs.view(time));
            }
            // Reserve the interval even on a timeout or an interrupted startup.
            prefs.last_check = Some(time);
            self.write(&prefs)?;
        }
        let latest = release(&fetch()?, CURRENT)?;
        let _lock = self.lock("updates-settings.lock")?;
        let mut prefs = self.read()?;
        if prefs.release.as_ref().map(|r| &r.version) != latest.as_ref().map(|r| &r.version) {
            prefs.later_until = 0;
        }
        prefs.release = latest;
        self.write(&prefs)?;
        Ok(prefs.view(now()))
    }
    fn install(&self, requested: &str) -> Outcome<()> {
        if !self.network {
            return Err("disabled");
        }
        if self.installing.swap(true, Ordering::AcqRel) {
            return Err("busy");
        }
        let guard = Busy(&self.installing);
        let _check_lock = self.lock("updates-check.lock")?;
        let cached = self.read()?.release.ok_or("stale")?;
        if cached.version != requested || version(requested) <= version(CURRENT) {
            return Err("stale");
        }
        let fresh = release(&transport::latest()?, CURRENT)?.ok_or("stale")?;
        if fresh != cached {
            return Err("stale");
        }
        let bytes = transport::archive(&fresh.version, fresh.size)?;
        install::run(&fresh, &bytes)?;
        // Keep close protection until the explicit application exit.
        std::mem::forget(guard);
        Ok(())
    }
}
struct Busy<'a>(&'a AtomicBool);
impl Drop for Busy<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::Release);
    }
}

fn main_only(window: &tauri::WebviewWindow) -> Outcome<()> {
    if window.label() == "main" {
        Ok(())
    } else {
        Err("disabled")
    }
}
#[tauri::command]
pub(crate) fn update_status(
    window: tauri::WebviewWindow,
    state: tauri::State<Updater>,
) -> Outcome<serde_json::Value> {
    main_only(&window)?;
    Ok(state.read()?.view(now()))
}
#[tauri::command]
pub(crate) fn update_preference(
    window: tauri::WebviewWindow,
    state: tauri::State<Updater>,
    action: String,
) -> Outcome<serde_json::Value> {
    main_only(&window)?;
    let _lock = state.lock("updates-settings.lock")?;
    let mut prefs = state.read()?;
    prefs.change(&action, now())?;
    state.write(&prefs)?;
    Ok(prefs.view(now()))
}
#[tauri::command]
pub(crate) async fn update_check(
    window: tauri::WebviewWindow,
    manual: bool,
) -> Outcome<serde_json::Value> {
    main_only(&window)?;
    let app = window.app_handle().clone();
    tauri::async_runtime::spawn_blocking(move || {
        app.state::<Updater>().check(manual, transport::latest)
    })
    .await
    .map_err(|_| "offline")?
}
#[tauri::command]
pub(crate) async fn update_install(window: tauri::WebviewWindow, version: String) -> Outcome<()> {
    main_only(&window)?;
    let app = window.app_handle().clone();
    tauri::async_runtime::spawn_blocking(move || {
        app.state::<Updater>().install(&version)?;
        app.exit(0);
        Ok(())
    })
    .await
    .map_err(|_| "install")?
}
