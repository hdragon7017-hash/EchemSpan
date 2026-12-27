//! Local-only desktop policy. The GNU loader is an import: startup checks
//! complement, and cannot replace, verification before starting Windows code.
use sha2::{Digest, Sha256};
use std::{fs::File, io::Read, path::Path};

const LOADER_HASH: &str = "86545b66cdb0603bc26b626fb9ad610cb6e71f28d468f5ea66df23b03dda96d5";

pub(crate) fn matches_loader(data: &[u8]) -> bool {
    Sha256::digest(data)
        .iter()
        .map(|v| format!("{v:02x}"))
        .collect::<String>()
        == LOADER_HASH
}

#[cfg(windows)]
pub fn initialize() -> bool {
    use std::os::windows::ffi::OsStringExt;
    #[link(name = "kernel32")]
    extern "system" {
        fn SetDefaultDllDirectories(flags: u32) -> i32;
        fn GetModuleHandleW(name: *const u16) -> isize;
        fn GetModuleFileNameW(module: isize, dest: *mut u16, count: u32) -> u32;
    }
    // Subsequent unqualified DLL searches exclude the working directory and PATH.
    // System32 and the application directory retain support for the adjacent loader.
    if unsafe { SetDefaultDllDirectories(0x800 | 0x200) } == 0 {
        return false;
    }
    let Ok(exe) = std::env::current_exe() else {
        return false;
    };
    let expected = exe.with_file_name("WebView2Loader.dll");
    let name: Vec<u16> = "WebView2Loader.dll\0".encode_utf16().collect();
    let module = unsafe { GetModuleHandleW(name.as_ptr()) };
    if module != 0 {
        let mut buf = vec![0u16; 32768];
        let len =
            unsafe { GetModuleFileNameW(module, buf.as_mut_ptr(), buf.len() as u32) } as usize;
        if len == 0 || len >= buf.len() {
            return false;
        }
        let path = std::path::PathBuf::from(std::ffi::OsString::from_wide(&buf[..len]));
        let (Ok(actual), Ok(local)) = (path.canonicalize(), expected.canonicalize()) else {
            return false;
        };
        if actual != local {
            return false;
        }
    }
    let Ok(file) = File::open(expected) else {
        return false;
    };
    let mut data = Vec::new();
    file.take(1024 * 1024).read_to_end(&mut data).is_ok() && matches_loader(&data)
}

fn local(label: &str, url: &tauri::Url) -> bool {
    if url.as_str() == "about:blank" {
        return true;
    }
    if label.starts_with("vector-pdf-") {
        // The PDF builder additionally checks the exact temporary URL.
        return url.scheme() == "file" && url.host().is_none();
    }
    url.username().is_empty()
        && url.password().is_none()
        && url.port().is_none()
        && matches!(
            (url.scheme(), url.host_str()),
            ("http" | "https", Some("tauri.localhost")) | ("tauri", Some("localhost"))
        )
}

pub fn navigation() -> tauri::plugin::TauriPlugin<tauri::Wry> {
    tauri::plugin::Builder::new("offline")
        .on_navigation(|view, url| local(view.label(), url))
        .build()
}

// Keep code and user-facing numeric errors, but not raw paths, file contents or multiline details.
pub fn diagnostic(error: impl std::fmt::Display) -> String {
    let s = error.to_string();
    if s.len() > 512
        || s.contains(['\\', '\n', '\r', '@'])
        || s.contains(":/")
        || s.contains("/Users/")
        || s.contains("/home/")
        || [
            ".ndax",
            ".cex",
            ".xlsx",
            ".csv",
            ".txt",
            ".esproj",
            ".tafelproj",
            ".opju",
        ]
        .iter()
        .any(|ext| s.to_ascii_lowercase().contains(ext))
    {
        return "Operation failed. File details omitted / 操作失败，已省略文件详情".into();
    }
    s
}

pub fn read_file(path: &Path, limit: u64) -> Result<Vec<u8>, String> {
    let file = File::open(path).map_err(|e| e.to_string())?;
    let meta = file.metadata().map_err(|e| e.to_string())?;
    let size = meta.len();
    if !meta.is_file() || size > limit {
        return Err(
            "Input exceeds size limit or is not a file / 文件超出大小限制或类型无效".into(),
        );
    }
    let mut bytes = Vec::new();
    bytes
        .try_reserve_exact(size as usize + 1)
        .map_err(|_| "Insufficient memory / 可用内存不足")?;
    file.take(size + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| e.to_string())?;
    if bytes.len() as u64 != size {
        return Err("File changed while reading / 文件在读取时发生变化".into());
    }
    Ok(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn offline_windows() {
        for (url, allowed) in [
            ("http://tauri.localhost/workbench.html", true),
            ("https://example.org/", false),
            ("https://tauri.localhost.example.org/", false),
            ("file:///sample.html", false),
            ("about:blank", true),
        ] {
            assert_eq!(local("main", &url.parse().unwrap()), allowed);
        }
        assert!(local(
            "vector-pdf-1",
            &"file:///chart.html".parse().unwrap()
        ));
        assert!(!local(
            "vector-pdf-1",
            &"https://example.org/".parse().unwrap()
        ));
    }
    #[test]
    fn private_diagnostics() {
        for value in [
            "synthetic/group-a/sample.ndax",
            "input\nrecord",
            "name@example.org",
        ] {
            assert!(!diagnostic(value).contains(value));
        }
        assert_eq!(diagnostic("Invalid fit"), "Invalid fit");
        assert!(!matches_loader(b"synthetic"));
    }
    #[test]
    fn size_boundary() {
        let dir = crate::project::temporary().unwrap();
        let path = dir.0.join("synthetic.txt");
        std::fs::write(&path, b"sample").unwrap();
        assert_eq!(read_file(&path, 6).unwrap(), b"sample");
        assert!(read_file(&path, 5).is_err());
    }
}
