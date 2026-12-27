use super::*;
use zip::{write::SimpleFileOptions, ZipWriter};

fn fixture(extra: Option<&str>, loader: &[u8], exe: &[u8]) -> (Release, Vec<u8>) {
    let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
    for name in COMPONENTS.into_iter().chain(extra) {
        zip.start_file(format!("EchemSpan/{name}"), SimpleFileOptions::default())
            .unwrap();
        zip.write_all(match name {
            EXE => exe,
            LOADER => loader,
            _ => b"test",
        })
        .unwrap();
    }
    let bytes = zip.finish().unwrap().into_inner();
    (
        Release {
            version: CURRENT.into(),
            notes: String::new(),
            size: bytes.len(),
            digest: crate::legacy::digest(&bytes),
        },
        bytes,
    )
}

const DLL: &[u8] = include_bytes!("../../../../dist/WebView2Loader.dll");

#[test]
fn zip_integrity_and_allowlist() {
    let (mut r, mut bytes) = fixture(None, DLL, b"MZ_test");
    let (exe, dll) = unpack(&r, &bytes).unwrap();
    assert_eq!(exe, b"MZ_test");
    assert_eq!(dll, DLL);
    r.size += 1;
    assert_eq!(unpack(&r, &bytes), Err("integrity"));
    r.size -= 1;
    bytes[5] ^= 1;
    assert_eq!(unpack(&r, &bytes), Err("integrity"));
    let (r, bytes) = fixture(None, b"wrong loader", b"MZ_test");
    assert_eq!(unpack(&r, &bytes), Err("unsupported"));
    let (r, bytes) = fixture(Some("../other.exe"), DLL, b"MZ_test");
    assert_eq!(unpack(&r, &bytes), Err("integrity"));
    let (r, bytes) = fixture(None, DLL, b"wrong");
    assert_eq!(unpack(&r, &bytes), Err("integrity"));
}

#[test]
fn shared_directory_lock_is_exclusive_and_removed_on_close() {
    let temp = crate::project::temporary().unwrap();
    let lock = installation_lock(&temp.0).unwrap();
    assert!(installation_lock(&temp.0).is_err());
    drop(lock);
    drop(installation_lock(&temp.0).unwrap());
    assert!(!temp.0.join(".echemspan-update.lock").exists());
}

#[test]
fn switches_or_restores_and_preserves_unrelated_files() {
    let temp = crate::project::temporary().unwrap();
    let folder = &temp.0;
    let target = folder.join(EXE);
    write_new(&target, b"before").unwrap();
    let sentinel = folder.join("untouched.json");
    write_new(&sentinel, b"user preferences").unwrap();
    for mode in ["busy", "failed", "ok"] {
        let mut stage = Stage::create(folder).unwrap();
        write_new(&stage.dir.join(EXE), b"after").unwrap();
        let lock = (mode == "busy").then(|| pin(&target, false).unwrap());
        let result = switch(&mut stage, &target, |installed| {
            assert_ne!(mode, "busy");
            assert_eq!(fs::read(installed).unwrap(), b"after");
            if mode == "ok" {
                Ok(())
            } else {
                Err("install")
            }
        });
        drop(lock);
        assert_eq!(
            result,
            match mode {
                "ok" => Ok(()),
                "busy" => Err("locked"),
                _ => Err("install"),
            }
        );
        let dir = stage.dir.clone();
        drop(stage);
        assert!(!dir.exists());
        let expected: &[u8] = if mode == "ok" { b"after" } else { b"before" };
        assert_eq!(fs::read(&target).unwrap(), expected);
        assert_eq!(fs::read(&sentinel).unwrap(), b"user preferences");
    }
    fs::remove_file(target).unwrap();
    fs::remove_file(sentinel).unwrap();
}

#[test]
#[ignore = "requires the staged release executable, run after cargo build"]
fn native_candidate_and_restart_rollback() {
    let path = PathBuf::from(std::env::var_os("ECHEMSPAN_TEST_EXE").unwrap());
    let source = fs::read(path).unwrap();
    let (r, bytes) = fixture(None, DLL, &source);
    let (exe, loader) = unpack(&r, &bytes).unwrap();
    let temp = crate::project::temporary().unwrap();
    let folder = &temp.0;
    let target = folder.join(EXE);
    write_new(&target, &exe).unwrap();
    write_new(&folder.join(LOADER), &loader).unwrap();
    let mut old = Command::new(&target)
        .arg("--restart-after-update")
        .current_dir(folder)
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut ready = String::new();
    BufReader::new(old.stdout.take().unwrap())
        .read_line(&mut ready)
        .unwrap();
    assert_eq!(ready.trim_end(), format!("READY {CURRENT}"));
    let old_file = pin(&target, false).unwrap();
    let mut stage = Stage::create(folder).unwrap();
    let entry = stage.dir.join(EXE);
    write_new(&entry, &exe).unwrap();
    write_new(&stage.dir.join(LOADER), &loader).unwrap();
    let _pin = pin(&entry, false).unwrap();
    check_candidate(&stage.dir, CURRENT).unwrap();
    drop(_pin);
    drop(old_file);
    // The old Windows image is in use. The replacement must acknowledge
    // readiness and exit on rejection before opening a visible workspace.
    let mut reached = false;
    let result = switch(&mut stage, &target, |image| {
        assert_eq!(fs::read(image).unwrap(), exe);
        let mut child = Command::new(image)
            .arg("--restart-after-update")
            .current_dir(folder)
            .creation_flags(0x08000000)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        assert_eq!(handshake(&mut child, "0.0.0-rejected"), Err("install"));
        reached = true;
        assert!(!child.wait().unwrap().success());
        Err("install")
    });
    assert!(reached);
    assert_eq!(result, Err("install"));
    assert_eq!(fs::read(&target).unwrap(), exe);
    drop(old.stdin.take());
    assert!(!old.wait().unwrap().success());
    drop(stage);
    // A simulated window avoids showing the desktop in automated tests.
    // Require both messages before deleting the backup.
    for (reported, expected) in [("FAILED", Err("install")), ("SHOWN", Ok(()))] {
        let mut stage = Stage::create(folder).unwrap();
        write_new(&stage.dir.join(EXE), &exe).unwrap();
        let result = switch(&mut stage, &target, |_| {
            let mock = "import sys; print('READY '+sys.argv[1],flush=True); assert sys.stdin.buffer.read(1)==bytes([1]); print(sys.argv[2]+' '+sys.argv[1],flush=True)";
            let mut child = Command::new("python")
                .args(["-I", "-B", "-c", mock, CURRENT, reported])
                .creation_flags(0x08000000)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .spawn()
                .unwrap();
            let result = handshake(&mut child, CURRENT);
            assert!(child.wait().unwrap().success());
            result
        });
        assert_eq!(result, expected);
        let staging = stage.dir.clone();
        drop(stage);
        assert!(!staging.exists());
    }
    fs::remove_file(&target).unwrap();
    fs::remove_file(folder.join(LOADER)).unwrap();
}
