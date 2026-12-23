//! Enumerate explicitly selected inputs. Never traverse a directory junction or
//! derive file permissions from paths stored in a project.
use serde_json::{json, Value};
use std::{
    collections::HashSet,
    fs,
    path::{Path, PathBuf},
};

fn kind(path: &Path, classify: bool) -> Option<&'static str> {
    let extension = path.extension()?.to_str()?.to_ascii_lowercase();
    Some(match extension.as_str() {
        "txt" => "tafel",
        "xlsx" => "summary",
        "csv" if classify && crate::summary::recognizes(path) => "summary",
        "csv" => "csv",
        "ndax" => "ndax",
        "cex" => "cex",
        "tafelproj" | "esproj" => "project",
        _ => return None,
    })
}

pub fn collect(paths: &[String], classify: bool) -> Result<Value, String> {
    let mut files = Vec::new();
    let mut missed = Vec::new();
    let mut ignored = 0;
    let mut visited = 0usize;
    let mut seen = HashSet::new();
    let mut pending: Vec<_> = paths
        .iter()
        .rev()
        .map(|p| (PathBuf::from(p), true))
        .collect();
    while let Some((path, explicit)) = pending.pop() {
        if !seen.insert(path.clone()) {
            continue;
        }
        let Ok(metadata) = fs::symlink_metadata(&path) else {
            missed.push(path);
            continue;
        };
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if metadata.file_attributes() & 0x400 != 0 {
                if explicit {
                    missed.push(path);
                } else {
                    ignored += 1;
                }
                continue;
            }
        }
        if metadata.is_dir() {
            let Ok(entries) = fs::read_dir(&path) else {
                missed.push(path);
                continue;
            };
            let mut children = Vec::new();
            for entry in entries {
                visited += 1;
                if visited > 100_000 {
                    return Err("Folder too large / 文件夹包含超过十万项，请分批选择".into());
                }
                match entry {
                    Ok(e) => children.push(e.path()),
                    Err(_) => missed.push(path.clone()),
                }
            }
            children.sort();
            pending.extend(children.into_iter().rev().map(|p| (p, false)));
            continue;
        }
        let name = path
            .file_name()
            .and_then(|s| s.to_str())
            .unwrap_or_default();
        if !metadata.is_file() || name.starts_with("~$") || (!explicit && name.starts_with('.')) {
            ignored += 1;
            continue;
        }
        let label = kind(&path, classify);
        if label.is_none() || (!explicit && label == Some("project")) {
            if explicit {
                missed.push(path);
            } else {
                ignored += 1;
            }
            continue;
        }
        if files.len() >= 4096 {
            return Err("Too many inputs / 单次最多导入 4096 份文件，请分批选择".into());
        }
        files.push(json!({"path":path,"kind":label}));
    }
    Ok(json!({"files":files,"missed":missed,"ignored":ignored}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selection_is_recursive_deduplicated_and_skips_projects_and_lock_files() {
        let root = crate::project::temporary().unwrap();
        let selection = root.0.join("selection");
        fs::create_dir(&selection).unwrap();
        let dir = selection.join("二级");
        fs::create_dir(&dir).unwrap();
        for name in ["a.NDAX", "~$sheet.xlsx", "b.cex", "c.esproj", "pic.png"] {
            fs::write(dir.join(name), []).unwrap();
        }
        let out = collect(
            &[
                selection.to_string_lossy().into_owned(),
                dir.join("b.cex").to_string_lossy().into_owned(),
            ],
            false,
        )
        .unwrap();
        assert_eq!(out["files"].as_array().unwrap().len(), 2);
        assert_eq!(out["files"][0]["kind"], "ndax");
        assert_eq!(out["ignored"], 3);
        assert_eq!(
            collect(
                &[dir.join("c.esproj").to_string_lossy().into_owned()],
                false
            )
            .unwrap()["files"][0]["kind"],
            "project"
        );
        fs::remove_dir_all(&selection).unwrap();
    }
}
