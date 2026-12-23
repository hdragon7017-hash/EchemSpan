//! Verified, no-clobber publication of user-selected files.
//!
//! Data is written to an exclusively held file in the destination directory.
//! Windows marks the temporary handle for deletion until publication. A
//! handle-based rename publishes without replacing an existing destination.
use std::{
    ffi::c_void,
    fs::{self, File, OpenOptions},
    io::{BufReader, Read, Seek, SeekFrom},
    os::windows::{ffi::OsStrExt, fs::OpenOptionsExt, io::AsRawHandle},
    path::{Path, PathBuf},
    sync::atomic::{AtomicU64, Ordering},
    time::{SystemTime, UNIX_EPOCH},
};

static NEXT: AtomicU64 = AtomicU64::new(0);

#[link(name = "kernel32")]
extern "system" {
    fn SetFileInformationByHandle(
        handle: *mut c_void,
        class: i32,
        info: *const c_void,
        size: u32,
    ) -> i32;
}

fn os_error() -> String {
    std::io::Error::last_os_error().to_string()
}

fn disposition(file: &File, delete: bool) -> Result<(), String> {
    let info: i32 = i32::from(delete);
    let ok = unsafe {
        SetFileInformationByHandle(
            file.as_raw_handle(),
            4,
            &info as *const _ as *const c_void,
            4,
        )
    };
    if ok == 0 {
        Err(os_error())
    } else {
        Ok(())
    }
}

#[repr(C)]
struct RenameInfo {
    replace: u8,
    directory: *mut c_void,
    name_bytes: u32,
    name: [u16; 1],
}

fn rename(file: &File, dest: &Path) -> Result<(), String> {
    let name: Vec<u16> = dest.as_os_str().encode_wide().collect();
    let size = std::mem::offset_of!(RenameInfo, name)
        .checked_add((name.len() + 1).checked_mul(2).ok_or("Invalid target")?)
        .ok_or("Invalid target")?;
    if size > u32::MAX as usize {
        return Err("Invalid target".into());
    }
    // u64 ensures the required alignment of the HANDLE field.
    let mut storage = vec![0u64; size.div_ceil(8)];
    let info = storage.as_mut_ptr().cast::<RenameInfo>();
    unsafe {
        (*info).replace = 0;
        (*info).directory = std::ptr::null_mut();
        (*info).name_bytes = (name.len() * 2) as u32;
        std::ptr::copy_nonoverlapping(
            name.as_ptr(),
            std::ptr::addr_of_mut!((*info).name).cast::<u16>(),
            name.len(),
        );
        if SetFileInformationByHandle(file.as_raw_handle(), 3, info.cast(), size as u32) == 0 {
            return Err(format!(
                "Choose a new filename / 请使用新文件名：{}",
                os_error()
            ));
        }
    }
    Ok(())
}

struct Staged {
    file: File,
    target: PathBuf,
    _parent: File,
    published: bool,
    armed: bool,
}
impl Staged {
    fn new(target: &Path) -> Result<Self, String> {
        let name = target.file_name().ok_or("Invalid output filename")?;
        if name.to_string_lossy().contains(':') {
            return Err("Invalid output filename".into());
        }
        let dir = target
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let dir = fs::canonicalize(dir).map_err(|e| e.to_string())?;
        let parent = OpenOptions::new()
            .read(true)
            .share_mode(3)
            .custom_flags(0x02000000 | 0x00200000)
            .open(&dir)
            .map_err(|e| e.to_string())?;
        use std::os::windows::fs::MetadataExt;
        let meta = parent.metadata().map_err(|e| e.to_string())?;
        if !meta.is_dir() || meta.file_attributes() & 0x400 != 0 {
            return Err("Invalid output directory".into());
        }
        let target = dir.join(name);
        // Fail early for existing files, but still use no-replace on publication
        // in case a second writer creates this name while we are staging.
        if target.try_exists().map_err(|e| e.to_string())? {
            return Err(
                "Output already exists. Choose a new filename / 目标已存在，请使用新文件名".into(),
            );
        }
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|e| e.to_string())?
            .as_nanos();
        for _ in 0..64 {
            let sequence = NEXT.fetch_add(1, Ordering::Relaxed);
            let tmp = dir.join(format!(
                ".echemspan-pending-{}-{nanos}-{sequence}",
                std::process::id()
            ));
            let file = match OpenOptions::new()
                .read(true)
                .write(true)
                .create_new(true)
                .access_mode(0x8000_0000 | 0x4000_0000 | 0x0001_0000)
                .share_mode(1)
                .open(&tmp)
            {
                Ok(f) => f,
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e.to_string()),
            };
            let stage = Self {
                file,
                target,
                _parent: parent,
                published: false,
                armed: false,
            };
            let mut stage = stage;
            disposition(&stage.file, true).map_err(|e| {
                format!("Cannot secure temporary output; an empty temporary file may remain / 无法保护临时输出，可能残留空文件: {e}")
            })?;
            stage.armed = true;
            return Ok(stage);
        }
        Err("Cannot create temporary output / 无法创建临时输出文件".into())
    }
    fn write(&mut self, write: impl FnOnce(&mut File) -> Result<(), String>) -> Result<(), String> {
        write(&mut self.file)?;
        self.file.sync_all().map_err(|e| e.to_string())?;
        validate(&mut self.file, &self.target)?;
        Ok(())
    }
    fn publish(&mut self) -> Result<(), String> {
        disposition(&self.file, false)?;
        self.armed = false;
        if let Err(error) = rename(&self.file, &self.target) {
            return match disposition(&self.file, true) {
                Ok(()) => {
                    self.armed = true;
                    Err(error)
                }
                Err(cleanup) => Err(format!(
                    "{error}; temporary cleanup failed / 临时文件清理失败: {cleanup}"
                )),
            };
        }
        self.published = true;
        Ok(())
    }
    fn rollback(&mut self) -> Result<(), String> {
        disposition(&self.file, true)?;
        self.published = false;
        self.armed = true;
        Ok(())
    }
}
impl Drop for Staged {
    fn drop(&mut self) {
        if !self.published && !self.armed {
            let _ = disposition(&self.file, true);
        }
    }
}

fn validate(file: &mut File, path: &Path) -> Result<(), String> {
    let size = file.metadata().map_err(|e| e.to_string())?.len();
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if ext == "esproj" {
        return crate::project::validate_saved(file);
    }
    if size == 0 {
        return Err("Empty output / 输出文件为空".into());
    }
    file.seek(SeekFrom::Start(0)).map_err(|e| e.to_string())?;
    match ext.as_str() {
        "xlsx" => {
            let mut zip = zip::ZipArchive::new(file.try_clone().map_err(|e| e.to_string())?)
                .map_err(|e| e.to_string())?;
            for key in ["[Content_Types].xml", "_rels/.rels", "xl/workbook.xml"] {
                if zip.by_name(key).is_err() {
                    return Err("Invalid Excel output / Excel 输出无效".into());
                }
            }
        }
        "tafelproj" => {
            #[derive(serde::Deserialize)]
            struct LegacyHeader {
                format: String,
                version: u64,
            }
            let value: LegacyHeader =
                serde_json::from_reader(BufReader::new(&mut *file)).map_err(|e| e.to_string())?;
            if value.format != "tafel-analyzer-project" || value.version != 1 {
                return Err("Invalid project output / 项目输出无效".into());
            }
        }
        "opju" if size < 1024 => return Err("Invalid Origin output / Origin 输出无效".into()),
        "png" => {
            let mut header = [0; 24];
            file.read_exact(&mut header).map_err(|e| e.to_string())?;
            if &header[..8] != b"\x89PNG\r\n\x1a\n"
                || &header[12..16] != b"IHDR"
                || header[16..20] == [0; 4]
                || header[20..24] == [0; 4]
            {
                return Err("Invalid PNG output".into());
            }
            let mut tail = [0; 12];
            file.seek(SeekFrom::End(-12))
                .and_then(|_| file.read_exact(&mut tail))
                .map_err(|e| e.to_string())?;
            if &tail[..8] != b"\0\0\0\0IEND" {
                return Err("Invalid PNG output".into());
            }
        }
        "tiff" | "tif" => {
            let mut header = [0; 8];
            file.read_exact(&mut header).map_err(|e| e.to_string())?;
            if &header[..4] != b"II*\0" && &header[..4] != b"MM\0*" {
                return Err("Invalid TIFF output".into());
            }
            let little = &header[..2] == b"II";
            let read_u16 = |b: [u8; 2]| {
                if little {
                    u16::from_le_bytes(b)
                } else {
                    u16::from_be_bytes(b)
                }
            };
            let read_u32 = |b: [u8; 4]| {
                if little {
                    u32::from_le_bytes(b)
                } else {
                    u32::from_be_bytes(b)
                }
            };
            let offset = read_u32(header[4..8].try_into().unwrap()) as u64;
            if offset < 8 || offset.checked_add(2).is_none_or(|n| n > size) {
                return Err("Invalid TIFF output".into());
            }
            file.seek(SeekFrom::Start(offset))
                .map_err(|e| e.to_string())?;
            let mut count = [0; 2];
            file.read_exact(&mut count).map_err(|e| e.to_string())?;
            let count = read_u16(count) as u64;
            if count > 1024
                || offset
                    .checked_add(2 + count * 12 + 4)
                    .is_none_or(|n| n > size)
            {
                return Err("Invalid TIFF output".into());
            }
            let (mut width, mut height) = (false, false);
            for _ in 0..count {
                let mut entry = [0; 12];
                file.read_exact(&mut entry).map_err(|e| e.to_string())?;
                let tag = read_u16(entry[..2].try_into().unwrap());
                if tag == 256 || tag == 257 {
                    let ty = read_u16(entry[2..4].try_into().unwrap());
                    let n = read_u32(entry[4..8].try_into().unwrap());
                    let val = if ty == 3 {
                        read_u16(entry[8..10].try_into().unwrap()) as u32
                    } else if ty == 4 {
                        read_u32(entry[8..12].try_into().unwrap())
                    } else {
                        0
                    };
                    if n != 1 || val == 0 {
                        return Err("Invalid TIFF output".into());
                    }
                    if tag == 256 {
                        width = true
                    } else {
                        height = true
                    }
                }
            }
            if !width || !height {
                return Err("Invalid TIFF output".into());
            }
        }
        "csv" => {
            // Tables can legitimately have one column, so no delimiter is required.
            let n = size.min(4096) as usize;
            let mut head = vec![0; n];
            file.read_exact(&mut head).map_err(|e| e.to_string())?;
            let head = head.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&head);
            let first = head
                .split(|b| *b == b'\r' || *b == b'\n')
                .next()
                .unwrap_or_default();
            if first.iter().all(|b| b.is_ascii_whitespace()) {
                return Err("Invalid CSV header".into());
            }
        }
        "pdf" => {
            let mut header = [0; 5];
            file.read_exact(&mut header).map_err(|e| e.to_string())?;
            let n = size.min(1024) as usize;
            let mut tail = vec![0; n];
            file.seek(SeekFrom::End(-(n as i64)))
                .and_then(|_| file.read_exact(&mut tail))
                .map_err(|e| e.to_string())?;
            if &header != b"%PDF-" || !tail.windows(5).any(|w| w == b"%%EOF") {
                return Err("Invalid PDF output".into());
            }
        }
        "svg" => {
            let n = size.min(1024) as usize;
            let mut head = vec![0; n];
            file.read_exact(&mut head).map_err(|e| e.to_string())?;
            let mut tail = vec![0; n];
            file.seek(SeekFrom::End(-(n as i64)))
                .and_then(|_| file.read_exact(&mut tail))
                .map_err(|e| e.to_string())?;
            if !head.windows(4).any(|w| w == b"<svg") || !tail.windows(6).any(|w| w == b"</svg>") {
                return Err("Invalid SVG output".into());
            }
        }
        _ => {}
    }
    Ok(())
}

pub(crate) fn create(
    path: &Path,
    write: impl FnOnce(&mut File) -> Result<(), String>,
) -> Result<(), String> {
    let mut stage = Staged::new(path)?;
    stage.write(write)?;
    stage.publish()
}

/// Publish a project and its preview, retaining both handles for rollback.
pub(crate) fn create_pair(
    project: &Path,
    write_project: impl FnOnce(&mut File) -> Result<(), String>,
    preview: &Path,
    write_preview: impl FnOnce(&mut File) -> Result<(), String>,
) -> Result<(), String> {
    let mut first = Staged::new(preview)?;
    let mut second = Staged::new(project)?;
    first.write(write_preview)?;
    second.write(write_project)?;
    first.publish()?;
    if let Err(error) = second.publish() {
        return match first.rollback() {
            Ok(()) => Err(error),
            Err(cleanup) => Err(format!(
                "{error}; preview cleanup failed / 预览清理失败: {cleanup}"
            )),
        };
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use base64::{engine::general_purpose::STANDARD, Engine};
    use std::io::Write;

    fn fixture() -> crate::project::Inputs {
        crate::project::temporary().unwrap()
    }

    #[test]
    fn no_replace_and_clean_up_after_failures() {
        let dir = fixture();
        let target = dir.0.join("sample.bin");
        let result = create(&target, |f| {
            f.write_all(b"partial").unwrap();
            Err("test error".into())
        });
        assert!(result.is_err());
        assert!(!target.exists());
        assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 1);
        create(&target, |f| {
            f.write_all(b"complete").map_err(|e| e.to_string())
        })
        .unwrap();
        assert_eq!(fs::read(&target).unwrap(), b"complete");
        assert!(create(&target, |f| f
            .write_all(b"replacement")
            .map_err(|e| e.to_string()))
        .is_err());
        assert_eq!(fs::read(&target).unwrap(), b"complete");
        let race = dir.0.join("race.bin");
        assert!(create(&race, |f| {
            f.write_all(b"candidate").unwrap();
            fs::write(&race, b"concurrent data").unwrap();
            Ok(())
        })
        .is_err());
        assert_eq!(fs::read(&race).unwrap(), b"concurrent data");
        fs::remove_file(target).unwrap();
        fs::remove_file(race).unwrap();
    }

    #[test]
    fn reject_bad_format_and_rollback_preview_on_collision() {
        let dir = fixture();
        let bad = dir.0.join("bad.xlsx");
        assert!(create(&bad, |f| f
            .write_all(b"not a zip")
            .map_err(|e| e.to_string()))
        .is_err());
        assert!(!bad.exists());
        let png = STANDARD.decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=").unwrap();
        let preview = dir.0.join("paired.png");
        let project = dir.0.join("paired.opju");
        let result = create_pair(
            &project,
            |f| {
                f.write_all(&[42; 1024]).unwrap();
                fs::write(&project, b"other writer").unwrap();
                Ok(())
            },
            &preview,
            |f| f.write_all(&png).map_err(|e| e.to_string()),
        );
        assert!(result.is_err());
        assert!(!preview.exists());
        assert_eq!(fs::read(&project).unwrap(), b"other writer");
        fs::remove_file(project).unwrap();
    }

    #[test]
    fn interrupted_process_removes_temporary_file() {
        const ENV: &str = "ECHEMSPAN_SAFE_OUTPUT_TEST_TARGET";
        if let Some(target) = std::env::var_os(ENV) {
            let _ = create(Path::new(&target), |f| {
                f.write_all(b"incomplete synthetic output").unwrap();
                f.sync_all().unwrap();
                std::process::exit(0)
            });
            panic!("child did not exit");
        }
        let dir = fixture();
        let target = dir.0.join("child.bin");
        let status = std::process::Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "safe_output::tests::interrupted_process_removes_temporary_file",
                "--nocapture",
            ])
            .env(ENV, &target)
            .status()
            .unwrap();
        assert!(status.success());
        assert!(!target.exists());
        assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 1);
    }

    #[test]
    fn valid_legacy_csv_and_tiff_are_published() {
        let dir = fixture();
        let legacy = dir.0.join("legacy.tafelproj");
        create(&legacy, |f| {
            f.write_all(
                br#"{"format":"tafel-analyzer-project","version":1,"batch":{"rows":[1,2,3]}}"#,
            )
            .map_err(|e| e.to_string())
        })
        .unwrap();
        let csv = dir.0.join("single.csv");
        create(&csv, |f| {
            f.write_all(b"\xef\xbb\xbf\"single column\"\r\n1\r\n")
                .map_err(|e| e.to_string())
        })
        .unwrap();
        let tiff = dir.0.join("small.tiff");
        let mut image = Vec::from(&b"II*\0\x08\0\0\0\x02\0"[..]);
        for tag in [256u16, 257] {
            image.extend(tag.to_le_bytes());
            image.extend(4u16.to_le_bytes());
            image.extend(1u32.to_le_bytes());
            image.extend(2u32.to_le_bytes())
        }
        image.extend(0u32.to_le_bytes());
        create(&tiff, |f| f.write_all(&image).map_err(|e| e.to_string())).unwrap();
        let bad = dir.0.join("bad.tiff");
        assert!(create(&bad, |f| f
            .write_all(b"II*\0\xff\xff\xff\xff")
            .map_err(|e| e.to_string()))
        .is_err());
        for path in [legacy, csv, tiff] {
            fs::remove_file(path).unwrap()
        }
    }
}
