//! Portable workspaces contain the original input bytes, never trusted result arrays.
use serde_json::Value;
use std::{
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};
use zip::{write::SimpleFileOptions, ZipArchive, ZipWriter};

const LIMIT: u64 = 2 * 1024 * 1024 * 1024;
const META: u64 = 4 * 1024 * 1024;
type Res<T> = Result<T, String>;
fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}
pub fn revision(path: &Path) -> Res<String> {
    let m = path.metadata().map_err(err)?;
    Ok(format!(
        "{}-{}",
        m.len(),
        m.modified()
            .map_err(err)?
            .duration_since(UNIX_EPOCH)
            .map_err(err)?
            .as_nanos()
    ))
}
fn check(v: &Value) -> Res<()> {
    let samples = v["samples"].as_array().ok_or("Invalid project samples")?;
    if v["format"] != "EchemSpan"
        || v["version"] != 1
        || samples.is_empty()
        || samples.len() > 4096
        || v["active"].as_u64().unwrap_or(u64::MAX) >= samples.len() as u64
    {
        return Err("Invalid project / 项目格式无效".into());
    }
    let route = v["route"].as_str().ok_or("No method")?;
    if !matches!(
        route,
        "tafel"
            | "long_ce"
            | "aurbach"
            | "cycle_profiles"
            | "symmetric_cycle"
            | "symmetric_rate"
            | "full_cycling"
            | "full_rate"
    ) {
        return Err("Unknown method".into());
    }
    for item in samples {
        if let Some(pending) = item.get("pending") {
            let status = pending["status"].as_str().ok_or("Missing sample status")?;
            if route != "tafel"
                || !matches!(
                    (status, pending["hasData"].as_bool()),
                    ("拟合失败" | "待计算", Some(true)) | ("导入失败", Some(false))
                )
                || !pending["error"]
                    .as_str()
                    .is_some_and(|e| e.chars().count() <= 10000)
            {
                return Err("Invalid pending sample / 待处理状态无效".into());
            }
        }
        let name = item["name"].as_str().ok_or("Missing filename")?;
        let stem = name
            .split('.')
            .next()
            .unwrap_or_default()
            .trim()
            .to_uppercase();
        let suffix = name.rsplit('.').next().unwrap_or_default().to_lowercase();
        if name.contains(['/', '\\', ':', '\0'])
            || stem.is_empty()
            || matches!(stem.as_str(), "CON" | "NUL" | "PRN" | "AUX")
            || ((stem.starts_with("COM") || stem.starts_with("LPT"))
                && stem.chars().count() == 4
                && stem.ends_with(|c: char| c.is_ascii_digit() || matches!(c, '¹' | '²' | '³')))
            || !item["options"].is_object()
            || (if route == "tafel" {
                !matches!(suffix.as_str(), "txt" | "csv")
            } else {
                suffix != "ndax"
                    && !(route == "long_ce" && matches!(suffix.as_str(), "csv" | "xlsx"))
                    && !(suffix == "cex"
                        && matches!(
                            route,
                            "long_ce"
                                | "cycle_profiles"
                                | "full_rate"
                                | "full_cycling"
                                | "symmetric_cycle"
                                | "symmetric_rate"
                        ))
            })
        {
            return Err("Invalid project input / 项目文件名或参数无效".into());
        }
    }
    Ok(())
}
pub fn save(file: &mut File, mut v: Value, allowed: &[String]) -> Res<()> {
    check(&v)?;
    let mut zip = ZipWriter::new(file);
    let mut total = 0;
    for (i, sample) in v["samples"].as_array_mut().unwrap().iter_mut().enumerate() {
        let raw = sample["path"].as_str().ok_or("Missing input path")?;
        if !allowed.iter().any(|s| s == raw) {
            return Err("Select the source first".into());
        }
        let path = Path::new(raw);
        if path.file_name().and_then(|s| s.to_str()) != sample["name"].as_str() {
            return Err("Filename mismatch".into());
        }
        let verify = || -> Res<()> {
            if revision(path)? != sample["revision"] {
                return Err(
                    "Source changed. Reimport before saving / 源文件已变化，请重新导入".into(),
                );
            }
            Ok(())
        };
        verify()?;
        let input = File::open(path).map_err(err)?;
        zip.start_file(
            format!("input/{i}"),
            SimpleFileOptions::default().compression_method(zip::CompressionMethod::Stored),
        )
        .map_err(err)?;
        total += std::io::copy(&mut input.take(LIMIT - total + 1), &mut zip).map_err(err)?;
        if total > LIMIT {
            return Err("Project exceeds 2 GiB".into());
        }
        verify()?;
        sample.as_object_mut().unwrap().remove("path");
    }
    if let Some(snapshot) = v.as_object_mut().unwrap().remove("snapshot") {
        let raw = crate::legacy::bytes(&snapshot, allowed)?;
        if raw.len() as u64 > LIMIT - total {
            return Err("Project exceeds 2 GiB".into());
        }
        zip.start_file(
            "original.tafelproj",
            SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated),
        )
        .map_err(err)?;
        zip.write_all(&raw).map_err(err)?;
        v["legacyDigest"] = snapshot["digest"].clone();
    }
    let data = serde_json::to_vec(&v).map_err(err)?;
    if data.len() as u64 > META {
        return Err("Project metadata too large".into());
    }
    zip.start_file("workspace.json", SimpleFileOptions::default())
        .map_err(err)?;
    zip.write_all(&data).map_err(err)?;
    zip.finish().map_err(err)?;
    Ok(())
}

pub struct Inputs(pub PathBuf);
impl Drop for Inputs {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}
pub fn temporary() -> Res<Inputs> {
    let dir = std::env::temp_dir().join(format!(
        "EchemSpan-{}-{}",
        std::process::id(),
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(err)?
            .as_nanos()
    ));
    fs::create_dir(&dir).map_err(err)?;
    Ok(Inputs(dir))
}
pub fn open(path: &Path) -> Res<(Value, Inputs)> {
    let mut archive = ZipArchive::new(File::open(path).map_err(err)?).map_err(err)?;
    if archive.len() > 10000 { return Err("Too many project entries / 项目条目过多".into()); }
    let mut data = Vec::new();
    archive
        .by_name("workspace.json")
        .map_err(err)?
        .take(META + 1)
        .read_to_end(&mut data)
        .map_err(err)?;
    if data.len() as u64 > META {
        return Err("Project metadata too large".into());
    }
    let mut v: Value = serde_json::from_slice(&data).map_err(err)?;
    check(&v)?;
    let guard = temporary()?;
    let mut total = 0;
    for (i, sample) in v["samples"].as_array_mut().unwrap().iter_mut().enumerate() {
        let mut source = archive.by_name(&format!("input/{i}")).map_err(err)?;
        if source.size() > LIMIT - total {
            return Err("Project exceeds 2 GiB".into());
        }
        let folder = guard.0.join(i.to_string());
        fs::create_dir(&folder).map_err(err)?;
        let target = folder.join(sample["name"].as_str().unwrap());
        let mut out = File::create_new(&target).map_err(err)?;
        let len =
            std::io::copy(&mut (&mut source).take(LIMIT - total + 1), &mut out).map_err(err)?;
        if len != source.size() {
            return Err("Invalid input length".into());
        }
        total += len;
        drop(out);
        sample["revision"] = Value::String(revision(&target)?);
        sample["path"] = Value::String(target.to_string_lossy().into_owned());
    }
    v.as_object_mut().unwrap().remove("snapshot");
    v.as_object_mut().unwrap().remove("legacyNotice");
    if let Some(hash) = v.as_object_mut().unwrap().remove("legacyDigest") {
        let mut raw = Vec::new();
        let max = (LIMIT - total).min(256 * 1024 * 1024);
        archive
            .by_name("original.tafelproj")
            .map_err(err)?
            .take(max + 1)
            .read_to_end(&mut raw)
            .map_err(err)?;
        if raw.len() as u64 > max || hash != crate::legacy::digest(&raw) {
            return Err("Original project checksum mismatch / 原项目校验失败".into());
        }
        let doc: Value = serde_json::from_slice(&raw).map_err(err)?;
        if doc["format"] != "tafel-analyzer-project" || doc["version"] != 1 || v["route"] != "tafel"
        {
            return Err("Invalid legacy project".into());
        }
        v["snapshot"] = crate::legacy::attach(&guard, &doc, &raw)?;
    }
    Ok((v, guard))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reject_unsafe_name_and_unknown_version() {
        let mut v = serde_json::json!({"format":"EchemSpan","version":1,"active":0,"route":"tafel","samples":[{"name":"../secret.txt","options":{}}]});
        assert!(check(&v).is_err());
        v["samples"][0]["name"] = "test.txt".into();
        assert!(check(&v).is_ok());
        v["samples"][0]["name"] = "COM1.txt".into();
        assert!(check(&v).is_err());
        v["samples"][0]["name"] = "comp.txt".into();
        assert!(check(&v).is_ok());
        v["version"] = 2.into();
        assert!(check(&v).is_err());
    }
    #[test]
    fn portable_roundtrip() {
        let f = std::env::temp_dir().join(format!(
            "EchemSpan-test-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&f).unwrap();
        let guard = Inputs(f);
        let path = guard.0.join("样品.txt");
        fs::write(&path, "source").unwrap();
        let v = serde_json::json!({"format":"EchemSpan","version":1,"active":0,"route":"tafel","samples":[{"name":"样品.txt","options":{"area":1.13},"path":path,"revision":revision(&path).unwrap()}]});
        let project = guard.0.join("test.esproj");
        save(
            &mut File::create_new(&project).unwrap(),
            v.clone(),
            &[path.to_string_lossy().into_owned()],
        )
        .unwrap();
        fs::remove_file(&path).unwrap();
        let (other, _temp) = open(&project).unwrap();
        assert_eq!(other["samples"][0]["options"], v["samples"][0]["options"]);
        assert_eq!(
            fs::read(other["samples"][0]["path"].as_str().unwrap()).unwrap(),
            b"source"
        );
    }
}
