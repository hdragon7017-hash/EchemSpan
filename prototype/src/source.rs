//! Bind desktop results to the exact source bytes. No persistent path or digest cache.
use sha2::{Digest, Sha256};
use std::{
    cell::RefCell,
    fs::{File, OpenOptions},
    io::{self, Read, Write},
    path::{Path, PathBuf},
};

fn finish(h: Sha256) -> String {
    use std::fmt::Write;
    let mut s = String::with_capacity(71);
    s.push_str("sha256:");
    for b in h.finalize() {
        write!(&mut s, "{b:02x}").unwrap();
    }
    s
}

/// Hash exactly the bytes copied, without buffering the whole input.
pub fn copy_hash(mut reader: impl Read, mut writer: impl Write) -> Result<(u64, String), String> {
    let mut buf = vec![0; 128 * 1024];
    let mut h = Sha256::new();
    let mut total = 0u64;
    loop {
        let n = match reader.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e.to_string()),
        };
        writer.write_all(&buf[..n]).map_err(|e| e.to_string())?;
        h.update(&buf[..n]);
        total += n as u64;
    }
    Ok((total, finish(h)))
}
pub fn revision(path: &Path) -> Result<String, String> {
    let f = open_stable(path)?;
    copy_hash(f, io::sink()).map(|(_, hash)| hash)
}

// Desktop parses run synchronously on a Tauri blocking worker. Readers that already
// hold the full input can supply the bytes here, avoiding a second disk read.
// CLI calculations do not request fingerprints and pay no hashing cost.
struct Capture {
    path: PathBuf,
    hash: Option<String>,
}
thread_local! {static ACTIVE:RefCell<Option<Capture>>=const{RefCell::new(None)};}
struct Scope;
impl Drop for Scope {
    fn drop(&mut self) {
        ACTIVE.with(|slot| {
            slot.take();
        });
    }
}
pub fn observe(path: &Path, bytes: &[u8]) {
    ACTIVE.with(|slot| {
        let mut active = slot.borrow_mut();
        if let Some(c) = active
            .as_mut()
            .filter(|c| c.path == path && c.hash.is_none())
        {
            c.hash = Some(finish(Sha256::new_with_prefix(bytes)));
        }
    });
}

const CHANGED: &str =
    "Input changed during analysis. Reimport the file / 分析期间文件发生变化，请重新导入";
pub fn analyze<T>(
    path: &Path,
    parse: impl FnOnce() -> Result<T, String>,
) -> Result<(T, String), String> {
    let file = open_stable(path)?;
    let before = file.metadata().map_err(|e| e.to_string())?;

    if !before.is_file() {
        return Err("Expected a regular file / 请选择普通文件".into());
    }
    let modified = before.modified().map_err(|e| e.to_string())?;
    ACTIVE.with(|slot| {
        let mut active = slot.borrow_mut();
        if active.is_some() {
            return Err("Nested analysis".to_string());
        }
        *active = Some(Capture {
            path: path.into(),
            hash: None,
        });
        Ok(())
    })?;
    let _scope = Scope;
    let value = parse()?;
    let observed = ACTIVE.with(|slot| slot.borrow_mut().as_mut().and_then(|c| c.hash.take()));
    let hash = if let Some(hash) = observed {
        hash
    } else {
        // ZIP readers seek and decompress entries out of order. Hash the original
        // container once, under the same read lock, only after successful parsing.
        let (n, hash) = copy_hash(&file, io::sink())?;
        if n != before.len() {
            return Err(CHANGED.into());
        }
        hash
    };
    let after = path.metadata().map_err(|_| CHANGED)?;
    if after.len() != before.len() || after.modified().ok() != Some(modified) {
        return Err(CHANGED.into());
    }
    Ok((value, hash))
}
pub fn open_stable(path: &Path) -> Result<File, String> {
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        // Keep the selected file stable across all independent ZIP and parser reads.
        options.share_mode(1);
    }
    options.open(path).map_err(|e| {
        if e.raw_os_error() == Some(32) {
            "Source open for writing. Close the writer and retry / 源文件正在写入，请关闭写入程序后重试".to_string()
        } else if e.kind() == io::ErrorKind::NotFound {
            "Source file missing. Reimport the file / 找不到源文件，请重新导入".to_string()
        } else {
            e.to_string()
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reference_digest_and_short_writes() {
        let mut out = Vec::new();
        let (n, h) = copy_hash(&b"abc"[..], &mut out).unwrap();
        assert_eq!(n, 3);
        assert_eq!(out, b"abc");
        assert_eq!(
            h,
            "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        assert!(copy_hash(&b"abc"[..], &mut [0u8; 2][..]).is_err());
    }
    #[test]
    fn hash_follows_bytes_even_after_restoring_file_time() {
        let temp = crate::privacy::temporary().unwrap();
        let p = temp.0.join("data.csv");
        std::fs::write(&p, b"abc").unwrap();
        let modified = p.metadata().unwrap().modified().unwrap();
        let (_, first) = analyze(&p, || {
            observe(&p, b"abc");
            Ok(())
        })
        .unwrap();
        assert_eq!(first, revision(&p).unwrap());
        let mut f = File::create(&p).unwrap();
        f.write_all(b"abd").unwrap();
        f.set_modified(modified).unwrap();
        drop(f);
        assert_eq!(p.metadata().unwrap().modified().unwrap(), modified);
        assert!(analyze(&p, || {
            observe(&p, b"abc");
            Err::<(), _>("cancel".into())
        })
        .is_err());
        let (_, second) = analyze(&p, || Ok(())).unwrap();
        assert_ne!(first, second);
        assert_eq!(second, revision(&p).unwrap());
    }
    #[cfg(windows)]
    #[test]
    fn parser_blocks_replacement_until_it_finishes() {
        let temp = crate::privacy::temporary().unwrap();
        let p = temp.0.join("data.csv");
        std::fs::write(&p, b"abc").unwrap();
        analyze(&p, || {
            assert!(std::fs::write(&p, b"bad").is_err());
            assert!(std::fs::remove_file(&p).is_err());
            Ok(())
        })
        .unwrap();
        assert_eq!(std::fs::read(&p).unwrap(), b"abc");
        std::fs::write(&p, b"xyz").unwrap();
    }

    #[test]
    fn project_staging_never_publishes_inconsistent_data() {
        let tmp = crate::privacy::temporary().unwrap();
        let input = tmp.0.join("demo.txt");
        let output = tmp.0.join("demo.esproj");
        let bytes = b"Potential/V,Current/A\n-0.1,-0.003\n0.1,0.003\n";
        std::fs::write(&input, bytes).unwrap();
        let (_, digest) = analyze(&input, || {
            observe(&input, bytes);
            Ok(())
        })
        .unwrap();
        let doc = serde_json::json!({"format":"EchemSpan","version":1,"active":0,"route":"tafel","samples":[
            {"path":input,"name":"demo.txt","revision":digest,"options":{"area":1.13}}
        ]});
        let allowed = [input.to_string_lossy().into_owned()];
        let save = || {
            crate::desktop::create_output(&output, |f| {
                crate::project::save(f, doc.clone(), &allowed)
            })
        };
        let mut modified = *bytes;
        modified[0] = b'p';
        std::fs::write(&input, modified).unwrap();
        assert!(save().unwrap_err().contains("Source changed"));
        assert!(!output.exists());
        assert_eq!(std::fs::read_dir(&tmp.0).unwrap().count(), 2);
        std::fs::write(&input, bytes).unwrap();
        save().unwrap();
        let (loaded, _guard) = crate::project::open(&output).unwrap();
        assert_eq!(loaded["samples"][0]["revision"], digest);
        assert_eq!(std::fs::read(&input).unwrap(), bytes);
    }
}
