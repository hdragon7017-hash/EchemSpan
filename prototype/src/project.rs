//! Portable workspaces contain the original input bytes, never trusted result arrays.
use serde_json::Value;
use std::{
    fs::{self, File},
    io::{Read, Seek, SeekFrom, Write},
    path::Path,
};
use zip::{write::SimpleFileOptions, ZipArchive, ZipWriter};

const LIMIT: u64 = 2 * 1024 * 1024 * 1024;
const META: u64 = 4 * 1024 * 1024;
type Res<T> = Result<T, String>;
fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}
pub use crate::source::revision;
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

const INTEGRITY: &str = "integrity.json";
const CHECKSUM_ERROR: &str = "Project integrity check failed / 项目完整性校验失败";
#[derive(Clone, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    name: String,
    size: u64,
    sha256: String,
}
#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    format: String,
    version: u32,
    project_version: u32,
    software_version: String,
    sample_count: usize,
    source_bytes: u64,
    entries: Vec<Entry>,
}
fn recorded(name: &str, bytes: &[u8]) -> Res<Entry> {
    let (size, sha256) = crate::source::copy_hash(bytes, std::io::sink())?;
    Ok(Entry {
        name: name.into(),
        size,
        sha256,
    })
}
fn entry_matches(entry: &Entry, size: u64, digest: &str) -> bool {
    entry.size == size && entry.sha256 == digest
}
fn read_limited(archive: &mut ZipArchive<File>, name: &str, limit: u64) -> Res<Vec<u8>> {
    let source = archive.by_name(name).map_err(|_| CHECKSUM_ERROR)?;
    if source.size() > limit {
        return Err(CHECKSUM_ERROR.into());
    }
    let size = source.size();
    let mut data = Vec::new();
    source.take(limit + 1).read_to_end(&mut data).map_err(err)?;
    if data.len() as u64 != size {
        return Err(CHECKSUM_ERROR.into());
    }
    Ok(data)
}
// Match the ZIP reader’s visible members against unique manifest entries.
// Unmarked legacy archives remain readable.
fn header(archive: &mut ZipArchive<File>) -> Res<(Value, Option<Manifest>)> {
    if archive.len() > 10000 {
        return Err("Too many project entries / 项目条目过多".into());
    }
    // zip indexes members by name. Compare the visible inventory with the
    // manifest without opening every compressed stream twice.
    let has_manifest = archive.file_names().any(|name| name == INTEGRITY);
    let data = read_limited(archive, "workspace.json", META)?;
    let v: Value = serde_json::from_slice(&data).map_err(err)?;
    check(&v)?;
    let marked = match v.get("integrity") {
        None => false,
        Some(value) if value == &serde_json::json!({"version":1}) => true,
        _ => return Err(CHECKSUM_ERROR.into()),
    };
    if !marked {
        if has_manifest {
            return Err(CHECKSUM_ERROR.into());
        }
        return Ok((v, None));
    }
    let raw = read_limited(archive, INTEGRITY, META)?;
    let manifest: Manifest = serde_json::from_slice(&raw).map_err(|_| CHECKSUM_ERROR)?;
    if manifest.format != "EchemSpan-integrity"
        || manifest.version != 1
        || manifest.project_version != 1
        || manifest.software_version.is_empty()
        || manifest.software_version.len() > 64
    {
        return Err(CHECKSUM_ERROR.into());
    }
    let n = v["samples"].as_array().unwrap().len();
    let has_snapshot = v.get("legacyDigest").is_some();
    if manifest.sample_count != n || manifest.source_bytes > LIMIT {
        return Err(CHECKSUM_ERROR.into());
    }
    let expected_count = n + 1 + usize::from(has_snapshot);
    if manifest.entries.len() != expected_count || archive.len() != expected_count + 1 {
        return Err(CHECKSUM_ERROR.into());
    }
    let mut expected = std::collections::HashSet::new();
    expected.insert("workspace.json".to_string());
    for i in 0..n {
        expected.insert(format!("input/{i}"));
    }
    if has_snapshot {
        expected.insert("original.tafelproj".to_string());
    }
    let mut seen = std::collections::HashSet::new();
    let mut source_bytes = 0u64;
    for entry in &manifest.entries {
        if !expected.contains(&entry.name)
            || !seen.insert(entry.name.clone())
            || entry.sha256.len() != 71
            || !entry.sha256.starts_with("sha256:")
            || !entry.sha256[7..]
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
        {
            return Err(CHECKSUM_ERROR.into());
        }
        if entry.name.starts_with("input/") {
            source_bytes = source_bytes.checked_add(entry.size).ok_or(CHECKSUM_ERROR)?;
        }
        let file = archive.by_name(&entry.name).map_err(|_| CHECKSUM_ERROR)?;
        if file.size() != entry.size {
            return Err(CHECKSUM_ERROR.into());
        }
    }
    if source_bytes != manifest.source_bytes {
        return Err(CHECKSUM_ERROR.into());
    }
    let workspace = manifest
        .entries
        .iter()
        .find(|e| e.name == "workspace.json")
        .ok_or(CHECKSUM_ERROR)?;
    let calculated = recorded("workspace.json", &data)?;
    if !entry_matches(workspace, calculated.size, &calculated.sha256) {
        return Err(CHECKSUM_ERROR.into());
    }
    Ok((v, Some(manifest)))
}
fn find_entry<'a>(
    manifest: Option<&std::collections::HashMap<&str, &'a Entry>>,
    name: &str,
) -> Res<Option<&'a Entry>> {
    match manifest {
        None => Ok(None),
        Some(m) => m.get(name).copied().map(Some).ok_or(CHECKSUM_ERROR.into()),
    }
}
fn check_entry(entry: Option<&Entry>, size: u64, digest: &str) -> Res<()> {
    if entry.is_some_and(|e| !entry_matches(e, size, digest)) {
        return Err(CHECKSUM_ERROR.into());
    }
    Ok(())
}
// Used on the still-open staging handle. It validates directory, metadata and
// the bounded workspace and manifest without a second pass over sample data.
pub fn validate_saved(file: &mut File) -> Res<()> {
    file.seek(SeekFrom::Start(0)).map_err(err)?;
    let mut archive = ZipArchive::new(file.try_clone().map_err(err)?).map_err(err)?;
    let (_, manifest) = header(&mut archive)?;
    if manifest.is_none() {
        return Err(CHECKSUM_ERROR.into());
    }
    Ok(())
}

pub fn save(file: &mut File, mut v: Value, allowed: &[String]) -> Res<()> {
    check(&v)?;
    let mut zip = ZipWriter::new(file);
    let mut total = 0u64;
    let mut entries = Vec::new();
    for (i, sample) in v["samples"].as_array_mut().unwrap().iter_mut().enumerate() {
        let raw = sample["path"].as_str().ok_or("Missing input path")?;
        if !allowed.iter().any(|s| s == raw) {
            return Err("Select the source first".into());
        }
        let path = Path::new(raw);
        if path.file_name().and_then(|s| s.to_str()) != sample["name"].as_str() {
            return Err("Filename mismatch".into());
        }
        let input = crate::source::open_stable(path)?;
        let name = format!("input/{i}");
        zip.start_file(
            &name,
            SimpleFileOptions::default().compression_method(zip::CompressionMethod::Stored),
        )
        .map_err(err)?;
        let (size, sha256) = crate::source::copy_hash(input.take(LIMIT - total + 1), &mut zip)?;
        if size > LIMIT - total {
            return Err("Project exceeds 2 GiB".into());
        }
        if sample["revision"].as_str() != Some(sha256.as_str()) {
            return Err("Source changed. Reimport before saving / 源文件已变化，请重新导入".into());
        }
        total += size;
        entries.push(Entry { name, size, sha256 });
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
        entries.push(recorded("original.tafelproj", &raw)?);
        v["legacyDigest"] = snapshot["digest"].clone();
    }
    v["integrity"] = serde_json::json!({"version":1});
    let data = serde_json::to_vec(&v).map_err(err)?;
    if data.len() as u64 > META {
        return Err("Project metadata too large".into());
    }
    zip.start_file("workspace.json", SimpleFileOptions::default())
        .map_err(err)?;
    zip.write_all(&data).map_err(err)?;
    entries.push(recorded("workspace.json", &data)?);
    let manifest = Manifest {
        format: "EchemSpan-integrity".into(),
        version: 1,
        project_version: 1,
        software_version: env!("CARGO_PKG_VERSION").into(),
        sample_count: v["samples"].as_array().unwrap().len(),
        source_bytes: total,
        entries,
    };
    let data = serde_json::to_vec(&manifest).map_err(err)?;
    if data.len() as u64 > META {
        return Err(CHECKSUM_ERROR.into());
    }
    zip.start_file(INTEGRITY, SimpleFileOptions::default())
        .map_err(err)?;
    zip.write_all(&data).map_err(err)?;
    zip.finish().map_err(err)?;
    Ok(())
}

pub use crate::privacy::{temporary, Inputs};
pub fn open(path: &Path) -> Res<(Value, Inputs)> {
    let mut archive = ZipArchive::new(crate::source::open_stable(path)?).map_err(err)?;
    let (mut v, manifest) = header(&mut archive)?;
    let manifest_entries = manifest.as_ref().map(|m| {
        m.entries
            .iter()
            .map(|e| (e.name.as_str(), e))
            .collect::<std::collections::HashMap<_, _>>()
    });
    let guard = temporary()?;
    let mut total = 0u64;
    for (i, sample) in v["samples"].as_array_mut().unwrap().iter_mut().enumerate() {
        let name = format!("input/{i}");
        let expected = find_entry(manifest_entries.as_ref(), &name)?;
        let mut source = archive.by_name(&name).map_err(err)?;
        if source.size() > LIMIT - total {
            return Err("Project exceeds 2 GiB".into());
        }
        let folder = crate::privacy::sample_dir(&guard.0, i, sample["name"].as_str().unwrap());
        fs::create_dir(&folder).map_err(err)?;
        let target = folder.join(sample["name"].as_str().unwrap());
        let mut out = File::create_new(&target).map_err(err)?;
        let (len, digest) =
            crate::source::copy_hash((&mut source).take(LIMIT - total + 1), &mut out)?;
        if len != source.size() {
            return Err("Invalid input length".into());
        }
        check_entry(expected, len, &digest)?;
        total += len;
        drop(out);
        sample["revision"] = Value::String(digest);
        sample["path"] = Value::String(target.to_string_lossy().into_owned());
    }
    v.as_object_mut().unwrap().remove("snapshot");
    v.as_object_mut().unwrap().remove("legacyNotice");
    // This is archive metadata, not a workspace setting.
    v.as_object_mut().unwrap().remove("integrity");
    if let Some(hash) = v.as_object_mut().unwrap().remove("legacyDigest") {
        let max = (LIMIT - total).min(256 * 1024 * 1024);
        let raw = read_limited(&mut archive, "original.tafelproj", max)?;
        let calculated = recorded("original.tafelproj", &raw)?;
        check_entry(
            find_entry(manifest_entries.as_ref(), "original.tafelproj")?,
            calculated.size,
            &calculated.sha256,
        )?;
        if hash != crate::legacy::digest(&raw) {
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
        let guard = temporary().unwrap();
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
    fn synthetic_project(root: &Path) -> (std::path::PathBuf, std::path::PathBuf, Value) {
        let input = root.join("synthetic.txt");
        let project = root.join("synthetic.esproj");
        fs::write(&input, b"synthetic").unwrap();
        let v = serde_json::json!({"format":"EchemSpan","version":1,"active":0,"route":"tafel",
            "samples":[{"name":"synthetic.txt","options":{},"path":input,"revision":revision(&input).unwrap()}]});
        save(
            &mut File::create_new(&project).unwrap(),
            v.clone(),
            &[input.to_string_lossy().into_owned()],
        )
        .unwrap();
        (input, project, v)
    }
    fn entries(path: &Path) -> Vec<(String, Vec<u8>)> {
        let mut a = ZipArchive::new(File::open(path).unwrap()).unwrap();
        let mut entries = Vec::new();
        for i in 0..a.len() {
            let mut f = a.by_index(i).unwrap();
            let name = f.name().to_string();
            let mut bytes = Vec::new();
            f.read_to_end(&mut bytes).unwrap();
            entries.push((name, bytes));
        }
        entries
    }
    fn write_entries(path: &Path, entries: &[(String, Vec<u8>)]) {
        let mut z = ZipWriter::new(File::create_new(path).unwrap());
        for (name, data) in entries {
            z.start_file(name, SimpleFileOptions::default()).unwrap();
            z.write_all(data).unwrap();
        }
        z.finish().unwrap();
    }
    #[test]
    fn integrity_and_old_projects() {
        let g = temporary().unwrap();
        let (_input, path, _v) = synthetic_project(&g.0);
        let original = entries(&path);
        let mut read_write = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .open(&path)
            .unwrap();
        validate_saved(&mut read_write).unwrap();
        drop(read_write);
        let bad_sample = g.0.join("bad-sample.esproj");
        let mut modified = original.clone();
        modified.iter_mut().find(|e| e.0 == "input/0").unwrap().1 = b"altered!!".to_vec();
        write_entries(&bad_sample, &modified);
        assert!(matches!(open(&bad_sample), Err(e) if e.contains("完整性")));
        let bad_meta = g.0.join("bad-meta.esproj");
        modified = original.clone();
        let m = modified
            .iter_mut()
            .find(|e| e.0 == "workspace.json")
            .unwrap();
        let mut v: Value = serde_json::from_slice(&m.1).unwrap();
        v["samples"][0]["name"] = "synthetiX.txt".into();
        m.1 = serde_json::to_vec(&v).unwrap();
        write_entries(&bad_meta, &modified);
        assert!(open(&bad_meta).is_err());
        // Remove the marker while retaining the manifest and confirm rejection.
        let unmarked = g.0.join("unmarked.esproj");
        modified = original.clone();
        let m = modified
            .iter_mut()
            .find(|e| e.0 == "workspace.json")
            .unwrap();
        let mut v: Value = serde_json::from_slice(&m.1).unwrap();
        v.as_object_mut().unwrap().remove("integrity");
        m.1 = serde_json::to_vec(&v).unwrap();
        write_entries(&unmarked, &modified);
        assert!(open(&unmarked).is_err());
        let missing = g.0.join("missing.esproj");
        modified = original.clone();
        modified.retain(|e| e.0 != INTEGRITY);
        write_entries(&missing, &modified);
        assert!(open(&missing).is_err());
        let extra = g.0.join("extra.esproj");
        modified = original.clone();
        modified.push(("secret.txt".into(), b"secret".to_vec()));
        write_entries(&extra, &modified);
        assert!(open(&extra).is_err());
        let dupe = g.0.join("duplicate.esproj");
        modified = original.clone();
        let m = modified.iter_mut().find(|e| e.0 == INTEGRITY).unwrap();
        let mut value: Value = serde_json::from_slice(&m.1).unwrap();
        value["entries"][1] = value["entries"][0].clone();
        m.1 = serde_json::to_vec(&value).unwrap();
        write_entries(&dupe, &modified);
        assert!(open(&dupe).is_err());
        // Prior releases have neither an integrity marker nor a manifest.
        let old = g.0.join("old.esproj");
        modified = original.clone();
        modified.retain(|e| e.0 != INTEGRITY);
        let m = modified
            .iter_mut()
            .find(|e| e.0 == "workspace.json")
            .unwrap();
        let mut v: Value = serde_json::from_slice(&m.1).unwrap();
        v.as_object_mut().unwrap().remove("integrity");
        v["samples"][0]["revision"] = "legacy-metadata".into();
        m.1 = serde_json::to_vec(&v).unwrap();
        write_entries(&old, &modified);
        let (restored, _guard) = open(&old).unwrap();
        assert!(restored["samples"][0]["revision"]
            .as_str()
            .unwrap()
            .starts_with("sha256:"));
    }
    #[test]
    fn same_length_source_change_is_rejected() {
        let g = temporary().unwrap();
        let (input, _project, v) = synthetic_project(&g.0);
        fs::write(&input, b"different").unwrap();
        let path = g.0.join("new.esproj");
        let error = save(
            &mut File::create_new(&path).unwrap(),
            v,
            &[input.to_string_lossy().into_owned()],
        )
        .unwrap_err();
        assert!(error.contains("Source changed") && error.contains("重新导入"));
    }
}
