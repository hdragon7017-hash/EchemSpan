//! Standalone entry point and compatibility routing for the installed workbench.
use std::{ffi::OsString, io::Write, path::Path, process};
fn fail(e: impl std::fmt::Display) -> ! {
    let _ = writeln!(std::io::stderr(), "{}", crate::offline::diagnostic(e));
    process::exit(1)
}
pub fn dispatch(args: &[OsString]) -> bool {
    let flag = args.first().and_then(|s| s.to_str()).unwrap_or("");
    let installed = std::env::current_exe()
        .ok()
        .and_then(|p| p.file_stem().map(|s| s.eq_ignore_ascii_case("EchemSpan")))
        .unwrap_or(false);
    if matches!(
        flag,
        "--native-home"
            | "--restart-after-update"
            | "--classic"
            | "--classic-probe"
            | "--native-home-probe"
            | "--self-test"
            | "--check-desktop"
            | "--import-probe"
    ) || (args.is_empty() && installed)
        || (installed && !flag.is_empty() && !flag.starts_with('-'))
    {
        let probe = matches!(
            flag,
            "--native-home-probe"
                | "--classic-probe"
                | "--self-test"
                | "--check-desktop"
                | "--import-probe"
        );
        let paths: Vec<String> = args
            .iter()
            .skip(usize::from(flag.starts_with('-')))
            .map(|s| s.to_string_lossy().into_owned())
            .collect();
        let info = serde_json::to_vec(
            &serde_json::json!({"native":true,"records":[],"count":0,"title":"EchemSpan",
            "paths":paths,"intakeProbe":flag=="--import-probe",
            "classicLayout":if matches!(flag, "--classic" | "--classic-probe") {Some(true)} else {None}}),
        )
        .unwrap();
        let mut data = (info.len() as u64).to_le_bytes().to_vec();
        data.extend(info);
        data.resize(data.len().next_multiple_of(8), 0);
        crate::desktop::start(probe, data, true, paths);
        return true;
    }
    if flag == "--inspect-import" && args.len() > 1 {
        let inputs: Vec<_> = args[1..]
            .iter()
            .map(|s| s.to_string_lossy().into_owned())
            .collect();
        let result = crate::intake::collect(&inputs, true).unwrap_or_else(|e| fail(e));
        serde_json::to_writer(std::io::stdout().lock(), &result).unwrap_or_else(|e| fail(e));
        return true;
    }
    if matches!(flag, "--check-ndax" | "--check-symmetric") {
        if args.len() != 2 {
            fail("Expected one input file");
        }
        let source = Path::new(&args[1]);
        let result = if flag == "--check-ndax" {
            let (records, programs) = crate::ndax::decode(source).unwrap_or_else(|e| fail(e));
            let steps = crate::ndax::summarize(&records, &programs).unwrap_or_else(|e| fail(e));
            serde_json::json!({"engine":"Rust","points":records.len(),"steps":steps.len()})
        } else {
            let doc = crate::workspaces::analyze(
                "symmetric_cycle",
                source,
                &serde_json::json!({}),
                false,
            )
            .unwrap_or_else(|e| fail(e));
            serde_json::json!({"engine":"Rust","points":doc["plots"][0]["series"][0]["x"].as_array().map(Vec::len),"metrics":doc["metrics"]})
        };
        serde_json::to_writer(std::io::stdout().lock(), &result).unwrap_or_else(|e| fail(e));
        return true;
    }
    if flag == "--legacy-save" && args.len() == 2 {
        let payload: serde_json::Value =
            serde_json::from_reader(std::io::stdin().lock()).unwrap_or_else(|e| fail(e));
        let bytes = crate::legacy_save::encode(&payload).unwrap_or_else(|e| fail(e));
        crate::desktop::create_output(Path::new(&args[1]), |file| {
            file.write_all(&bytes).map_err(|e| e.to_string())
        })
        .unwrap_or_else(|e| fail(e));
        return true;
    }
    if flag == "--publication-origin" && args.len() == 2 {
        let payload = std::io::read_to_string(std::io::stdin()).unwrap_or_else(|e| fail(e));
        crate::publication_origin::export(Path::new(&args[1]), payload.as_bytes())
            .unwrap_or_else(|e| fail(e));
        return true;
    }
    if flag == "--tafel-origin" && args.len() == 2 {
        let payload = std::io::read_to_string(std::io::stdin()).unwrap_or_else(|e| fail(e));
        crate::tafel_origin::export(Path::new(&args[1]), payload.as_bytes())
            .unwrap_or_else(|e| fail(e));
        return true;
    }
    if flag == "--origin-scene" && args.len() == 2 {
        let payload = std::io::read_to_string(std::io::stdin()).unwrap_or_else(|e| fail(e));
        crate::origin::direct(Path::new(&args[1]), payload.as_bytes()).unwrap_or_else(|e| fail(e));
        return true;
    }
    if flag == "--origin-direct" && args.len() == 2 {
        let payload = std::io::read_to_string(std::io::stdin()).unwrap_or_else(|e| fail(e));
        crate::origin::direct(Path::new(&args[1]), payload.as_bytes()).unwrap_or_else(|e| fail(e));
        return true;
    }
    if flag == "--legacy-check" && args.len() == 2 {
        match crate::legacy::open(Path::new(&args[1])) {
            Ok((doc, _guard)) => {
                if let Err(e) = serde_json::to_writer(std::io::stdout().lock(), &doc) {
                    fail(e)
                }
            }
            Err(e) => fail(e),
        }
        return true;
    }
    false
}
