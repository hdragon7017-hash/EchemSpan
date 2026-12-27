use super::*;
use serde_json::json;

fn listing(tag: &str) -> serde_json::Value {
    json!({"tag_name":format!("v{tag}"),"draft":false,"prerelease":false,
        "body":"New\nrelease\r\n<script>","assets":[{
        "name":format!("EchemSpan-v{tag}-Windows-x64.zip"),"size":100,"state":"uploaded",
        "digest":format!("sha256:{}","ab".repeat(32))}]})
}
fn newer() -> String {
    format!("{}.0.0", version(CURRENT).unwrap()[0] + 1)
}
fn bytes(v: &serde_json::Value) -> Vec<u8> {
    serde_json::to_vec(v).unwrap()
}

#[test]
fn exact_stable_version_and_architecture() {
    assert!(version("0.10.0") > version("0.9.99"));
    for s in [
        "0.1",
        "1.2.3.4",
        "1.00.2",
        "1.2.3-rc1",
        "+1.2.3",
        "1.2.",
        "1.2.4294967296",
        "1.2.3/",
    ] {
        assert!(version(s).is_none(), "{s}");
    }
    let meta = listing("0.2.0");
    for s in ["0.2.0", "0.2.1", "1.0.0"] {
        assert_eq!(release(&bytes(&meta), s), Ok(None));
    }
    let data = release(&bytes(&meta), "0.1.9").unwrap().unwrap();
    assert_eq!(data.version, "0.2.0");
    assert!(!data.notes.contains('\r'));
    for key in ["draft", "prerelease"] {
        let mut v = meta.clone();
        v[key] = json!(true);
        assert_eq!(release(&bytes(&v), "0.0.0"), Err("metadata"));
    }
    for (k, v) in [
        ("state", json!("new")),
        ("digest", json!(null)),
        ("digest", json!("sha256:00")),
        ("size", json!(0)),
        ("size", json!(MAX_ZIP + 1)),
        ("name", json!("other.zip")),
    ] {
        let mut m = meta.clone();
        m["assets"][0][k] = v;
        assert_eq!(release(&bytes(&m), "0.0.0"), Err("metadata"));
    }
    let mut dup = meta.clone();
    dup["assets"]
        .as_array_mut()
        .unwrap()
        .push(meta["assets"][0].clone());
    assert_eq!(release(&bytes(&dup), "0.0.0"), Err("metadata"));
}

#[test]
fn later_skip_reset_and_disable() {
    let mut p = Preferences {
        release: release(&bytes(&listing(&newer())), CURRENT).unwrap(),
        ..Default::default()
    };
    assert_eq!(p.view(0)["notify"], true);
    p.change("later", 10).unwrap();
    assert_eq!(p.view(10 + DAY - 1)["notify"], false);
    assert_eq!(p.view(10 + DAY)["notify"], true);
    p.change("skip", 12).unwrap();
    assert_eq!(p.view(12 + DAY)["notify"], false);
    assert_eq!(p.view(12 + DAY)["release"]["version"], newer());
    p.change("reset", 13).unwrap();
    assert_eq!(p.view(13)["notify"], true);
    p.change("disable", 14).unwrap();
    assert_eq!(p.view(14)["notify"], false);
    assert!(!p.due(14));
    p.change("enable", 20).unwrap();
    p.last_check = Some(20);
    assert!(!p.due(20 + DAY - 1));
    assert!(p.due(20 + DAY));
    assert!(p.due(19));
}

#[test]
fn checks_persist_throttle_and_manual_retry_even_offline() {
    let tmp = crate::project::temporary().unwrap();
    let folder = tmp.0.join("settings");
    let make = |network| Updater {
        folder: Some(folder.clone()),
        network,
        installing: false.into(),
        checking: false.into(),
    };
    let first = make(true);
    assert_eq!(first.check(false, || Err("offline")), Err("offline"));
    let next = make(true);
    let unavailable = || panic!("unexpected network call");
    assert!(next.check(false, unavailable).unwrap()["release"].is_null());
    let mut prefs = next.read().unwrap();
    prefs.enabled = false;
    next.write(&prefs).unwrap();
    assert!(!next.check(false, unavailable).unwrap()["enabled"]
        .as_bool()
        .unwrap());
    let manual = next.check(true, || Ok(bytes(&listing(&newer())))).unwrap();
    assert_eq!(manual["release"]["version"], newer());
    assert_eq!(manual["notify"], false);
    assert!(manual["release"].get("digest").is_none());
    assert_eq!(make(false).check(true, unavailable), Err("disabled"));
    assert_eq!(next.install("0.0.0"), Err("stale"));
    assert!(!next.installing());
    let _busy = first.lock("updates-check.lock").unwrap();
    assert_eq!(next.check(true, unavailable), Err("busy"));
    assert_eq!(next.install(&newer()), Err("busy"));
    assert!(!next.installing());
    drop(_busy);
    fs::write(folder.join("updates-v1.json"), b"broken").unwrap();
    assert_eq!(next.check(false, unavailable), Err("storage"));
    for name in [
        "updates-check.lock",
        "updates-settings.lock",
        "updates-v1.json",
    ] {
        fs::remove_file(folder.join(name)).unwrap();
    }
    fs::remove_dir(folder).unwrap();
}

#[test]
fn changes_while_checking_do_not_reenable_automatic_checks() {
    let tmp = crate::project::temporary().unwrap();
    let state = Updater {
        folder: Some(tmp.0.clone()),
        network: true,
        checking: false.into(),
        installing: false.into(),
    };
    let result = state
        .check(false, || {
            let mut prefs = state.read()?;
            prefs.change("disable", now())?;
            state.write(&prefs)?;
            Ok(bytes(&listing(&newer())))
        })
        .unwrap();
    assert_eq!(result["enabled"], false);
    assert_eq!(result["notify"], false);
    assert!(!state.read().unwrap().enabled);
    for name in [
        "updates-check.lock",
        "updates-settings.lock",
        "updates-v1.json",
    ] {
        fs::remove_file(tmp.0.join(name)).unwrap();
    }
}
