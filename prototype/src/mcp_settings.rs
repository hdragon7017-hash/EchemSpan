//! Per-user grants are changed only by the desktop settings dialog.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    fs::{self, File, OpenOptions},
    io::Write,
    os::windows::{
        ffi::OsStrExt,
        fs::{MetadataExt, OpenOptionsExt},
    },
    path::{Component, Path, PathBuf, Prefix},
};

#[derive(Serialize, Deserialize, Clone)]
#[serde(deny_unknown_fields)]
pub struct Settings {
    pub enabled: bool,
    // Existing grants must never broaden simply because the app was updated.
    #[serde(default)]
    pub direct_paths: bool,
    pub roots: Vec<PathBuf>,
    pub output: Option<PathBuf>,
    pub presets: Value,
}
impl Default for Settings {
    fn default() -> Self {
        Self {
            enabled: false,
            direct_paths: true,
            roots: vec![],
            output: None,
            presets: json!({}),
        }
    }
}
fn config_path() -> Result<PathBuf, String> {
    Ok(
        PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("Missing LocalAppData")?)
            .join("EchemSpan")
            .join("mcp-v1.json"),
    )
}
fn ioerr(e: std::io::Error) -> String {
    crate::offline::diagnostic(e)
}
pub fn read() -> Result<Settings, String> {
    let path = config_path()?;
    match fs::symlink_metadata(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Settings::default()),
        Ok(m) if m.is_file() && m.file_attributes() & 0x400 == 0 => {
            let bytes = crate::offline::read_file(&path, 65536)?;
            serde_json::from_slice(&bytes)
                .map_err(|_| "Invalid MCP settings / AI 接入配置无效".into())
        }
        _ => Err("Cannot read MCP settings / 无法读取 AI 接入配置".into()),
    }
}
pub fn enabled() -> Result<Settings, String> {
    let cfg = read()?;
    if !cfg.enabled || (!cfg.direct_paths && cfg.roots.is_empty()) {
        return Err("MCP disabled. Open Projects & batch → AI access (MCP) / 请先在「项目与批量 → AI 接入（MCP）」选择访问模式并启用服务".into());
    }
    check_options(&cfg.presets, true)?;
    Ok(cfg)
}
pub fn check_options(options: &Value, preset: bool) -> Result<(), String> {
    let map = options.as_object().ok_or("options must be an object")?;
    for (key, v) in map {
        let valid = match key.as_str() {
            "diameter" | "mass" | "area" | "loading" => v
                .as_f64()
                .is_some_and(|n| n.is_finite() && n > 0. && (key != "diameter" || n <= 1000.)),
            "formation" | "activation" => v.as_u64().is_some_and(|n| n <= i32::MAX as u64),
            "from" | "to" if !preset => v.as_u64().is_some_and(|n| n > 0 && n <= i32::MAX as u64),
            "cycles" if !preset => v.as_array().is_some_and(|a| {
                !a.is_empty()
                    && a.len() <= 1000
                    && a.iter()
                        .all(|n| n.as_u64().is_some_and(|n| n > 0 && n <= i32::MAX as u64))
            }),
            "auto" if !preset => v.is_boolean(),
            "bounds" if !preset => v
                .as_array()
                .is_some_and(|a| a.len() == 4 && a.iter().all(Value::is_number)),
            _ => false,
        };
        if !valid {
            return Err(format!(
                "Invalid option / 请核对参数 {}",
                key.chars().take(50).collect::<String>()
            ));
        }
    }
    if options["from"]
        .as_u64()
        .zip(options["to"].as_u64())
        .is_some_and(|(a, b)| a > b)
    {
        return Err("Invalid cycle range".into());
    }
    if options["auto"] == true && map.contains_key("bounds") {
        return Err("Use auto or bounds, not both".into());
    }
    Ok(())
}
pub const EXPORT_FOLDER: &str = "EchemSpan导出";
const DENIED: &str =
    "Access denied. Check the local path and access mode / 请核对本机路径、访问模式和目录链接";
#[link(name = "kernel32")]
extern "system" {
    fn GetDriveTypeW(root: *const u16) -> u32;
}

// Require a drive-letter path on a local drive. Reject streams, device paths,
// parent components and reparse points before inspecting any file contents.
fn local(path: &Path) -> Result<(), String> {
    let Some(Component::Prefix(p)) = path.components().next() else {
        return Err(DENIED.into());
    };
    let Prefix::Disk(letter) = p.kind() else {
        return Err(DENIED.into());
    };
    let root = [letter as u16, 58, 92, 0];
    if !path.is_absolute()
        || !matches!(unsafe { GetDriveTypeW(root.as_ptr()) }, 2 | 3 | 6)
        || path
            .as_os_str()
            .encode_wide()
            .skip(2)
            .any(|x| x == 58 || x < 32)
        || path.components().any(|c| {
            matches!(c, Component::ParentDir)
                || matches!(c,Component::Normal(n) if n.to_string_lossy().ends_with(['.',' ']))
        })
    {
        return Err(DENIED.into());
    }
    Ok(())
}
fn ordinary(path: &Path) -> Result<PathBuf, String> {
    local(path)?;
    for part in path.ancestors().collect::<Vec<_>>().into_iter().rev() {
        let m = fs::symlink_metadata(part).map_err(|_| DENIED)?;
        if m.file_attributes() & 0x400 != 0 {
            return Err(DENIED.into());
        }
    }
    fs::canonicalize(path).map_err(|_| DENIED.into())
}
fn folder(path: &Path) -> Result<PathBuf, String> {
    let p = ordinary(path)?;
    if p.parent().is_none() || !p.is_dir() {
        return Err("Select a local subfolder / 请选择本机磁盘内的子目录".into());
    }
    Ok(p)
}
impl Settings {
    pub fn authorize(&self, path: &Path) -> Result<(), String> {
        local(path)?;
        if self.direct_paths {
            // A file argument grants no sibling access. Only explicitly supplied
            // folders are traversed by the MCP input collector.
            if ordinary(path)?.parent().is_none() {
                return Err(DENIED.into());
            }
            return Ok(());
        }
        // Check lexical containment before probing existence. Then resolve the
        // actual directory to protect against alternate names and redirections.
        for root in &self.roots {
            if path.starts_with(root) {
                let allowed = folder(root)?;
                if ordinary(path)?.starts_with(allowed) {
                    return Ok(());
                }
            }
        }
        Err(DENIED.into())
    }
    // Compute the destination without creating anything during preflight.
    pub fn destination(&self, input: &Path) -> Result<PathBuf, String> {
        if self.direct_paths {
            return Ok(input.parent().ok_or(DENIED)?.join(EXPORT_FOLDER));
        }
        self.output
            .clone()
            .ok_or_else(|| "Choose an output folder / 请先指定导出目录".into())
    }

    pub fn prepare_destination(&self, input: &Path) -> Result<PathBuf, String> {
        self.authorize(input)?;
        let dir = self.destination(input)?;
        if self.direct_paths {
            // Never create missing source ancestors or follow a redirected output.
            match fs::symlink_metadata(&dir) {
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                    fs::create_dir(&dir)
                        .map_err(|_| "Cannot create EchemSpan导出 / 请检查源目录的写入权限")?;
                }
                Err(_) => return Err(DENIED.into()),
                Ok(_) => (),
            }
        }
        folder(&dir)?;
        Ok(dir)
    }
}
pub fn validate_render(path: &Path, target: &Path) -> Result<File, String> {
    let cfg = enabled()?;
    cfg.authorize(path)?;
    local(target)?;
    let dir = cfg.destination(path)?;
    if target.parent() != Some(dir.as_path()) || !path.is_file() {
        return Err(DENIED.into());
    }
    folder(&dir)?;
    // Hold the actual output directory against replacement for the whole export.
    let guard = OpenOptions::new()
        .read(true)
        .share_mode(3)
        .custom_flags(0x02000000 | 0x00200000)
        .open(&dir)
        .map_err(ioerr)?;
    let meta = guard.metadata().map_err(ioerr)?;
    if !meta.is_dir() || meta.file_attributes() & 0x400 != 0 {
        return Err(DENIED.into());
    }
    crate::origin::check_target(target)?;
    Ok(guard)
}

#[tauri::command]
pub fn mcp_get_settings() -> Result<Value, String> {
    let exe = std::env::current_exe().map_err(ioerr)?;
    Ok(json!({"config":read()?,"command":exe}))
}
#[tauri::command]
pub fn mcp_set_settings(
    config: Settings,
    grants: tauri::State<FolderGrants>,
) -> Result<(), String> {
    let old = read()?;
    let selected = grants
        .0
        .lock()
        .map_err(|_| "Folder selection unavailable")?;
    if config.roots.len() > 32 {
        return Err("Limit: 32 folders / 最多授权 32 个目录".into());
    }
    if config.enabled
        && !config.direct_paths
        && (config.roots.is_empty() || config.output.is_none())
    {
        return Err("Select data and output folders / 请选择数据及导出目录".into());
    }
    for path in config.roots.iter().chain(config.output.iter()) {
        if !old.roots.contains(path)
            && old.output.as_ref() != Some(path)
            && !selected.contains(path)
        {
            return Err(DENIED.into());
        }
        if config.enabled && !config.direct_paths {
            folder(path)?;
        }
    }
    check_options(&config.presets, true)?;
    let path = config_path()?;
    let parent = path.parent().ok_or(DENIED)?;
    fs::create_dir_all(parent).map_err(ioerr)?;
    let bytes = serde_json::to_vec_pretty(&config).map_err(|e| e.to_string())?;
    if bytes.len() > 65536 {
        return Err("Settings too long".into());
    }
    let tmp = path.with_extension(format!(
        "{}.{}.tmp",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos()
    ));
    let mut file = OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(&tmp)
        .map_err(ioerr)?;
    let result = file.write_all(&bytes).and_then(|_| file.sync_all());
    drop(file);
    if let Err(e) = result.and_then(|_| fs::rename(&tmp, &path)) {
        let _ = fs::remove_file(tmp);
        return Err(ioerr(e));
    }
    Ok(())
}
#[derive(Default)]
pub struct FolderGrants(std::sync::Mutex<Vec<PathBuf>>);
#[tauri::command]
pub async fn mcp_pick_folder(
    window: tauri::WebviewWindow,
    grants: tauri::State<'_, FolderGrants>,
) -> Result<Option<PathBuf>, String> {
    let picked = tauri::async_runtime::spawn_blocking(move || {
        rfd::FileDialog::new().set_parent(&window).pick_folder()
    })
    .await
    .map_err(|e| e.to_string())?;
    if let Some(p) = &picked {
        folder(p)?;
        grants
            .0
            .lock()
            .map_err(|_| "Folder selection unavailable")?
            .push(p.clone());
    }
    Ok(picked)
}

// File handle locks span all stdio servers for this Windows user, and disappear
// on exit. Do not allow concurrent Origin automation through separate agents.
pub fn export_lock() -> Result<File, String> {
    OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .share_mode(0)
        .custom_flags(0x00200000)
        .open(config_path()?.with_file_name("mcp-origin.lock"))
        .map_err(|_| "Origin export busy / 另一个导出任务正在运行或无法锁定导出".into())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restrictive_options() {
        for opt in [
            json!({"mass":0}),
            json!({"cycles":[0]}),
            json!({"_audit":true}),
            json!({"activation":1.2}),
            json!({"from":3,"to":2}),
            json!({"bounds":[1,2,3]}),
        ] {
            assert!(check_options(&opt, false).is_err())
        }
        assert!(check_options(&json!({"area":1.13,"activation":0}), true).is_ok());
    }
    #[test]
    fn path_mode_is_explicit_and_derives_only_local_destinations() {
        let old: Settings = serde_json::from_value(
            json!({"enabled":true, "roots":[], "output":null, "presets":{}}),
        )
        .unwrap();
        assert!(!old.direct_paths);
        let cfg = Settings::default();
        assert!(cfg.direct_paths && !cfg.enabled);
        let tmp = crate::project::temporary().unwrap();
        let file = tmp.0.join("sample.csv");
        fs::write(&file, b"test").unwrap();
        assert!(old.authorize(&file).is_err());
        cfg.authorize(&file).unwrap();
        let output = tmp.0.join(EXPORT_FOLDER);
        assert_eq!(cfg.destination(&file).unwrap(), output);
        assert!(!output.exists());
        assert_eq!(cfg.prepare_destination(&file).unwrap(), output);
        assert!(output.is_dir());
        assert!(cfg.authorize(tmp.0.ancestors().last().unwrap()).is_err());
        assert!(cfg.authorize(&tmp.0.join("..")).is_err());
    }
    #[test]
    fn granted_scope() {
        let tmp = crate::project::temporary().unwrap();
        let sub = tmp.0.join("data");
        fs::create_dir(&sub).unwrap();
        let cfg = Settings {
            roots: vec![sub.clone()],
            direct_paths: false,
            ..Default::default()
        };
        assert!(cfg.authorize(&sub).is_ok());
        for p in [
            tmp.0.clone(),
            sub.join(".."),
            sub.join("test:other"),
            PathBuf::from("relative"),
            PathBuf::from(r"\\server\share"),
        ] {
            assert!(cfg.authorize(&p).is_err())
        }
    }
}
