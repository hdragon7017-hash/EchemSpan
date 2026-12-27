//! Bounded HTTPS transport for the one published release feed and its ZIP.
//! WinHTTP owns certificate and hostname verification. No credentials, cookies,
//! redirects, or HTTP compression are enabled in the client.
use std::{
    ffi::c_void,
    ptr,
    time::{Duration, Instant},
};

type Internet = *mut c_void;
type Bool = i32;

#[link(name = "winhttp")]
extern "system" {
    fn WinHttpOpen(
        agent: *const u16,
        access: u32,
        proxy: *const u16,
        bypass: *const u16,
        flags: u32,
    ) -> Internet;
    fn WinHttpConnect(session: Internet, server: *const u16, port: u16, reserved: u32) -> Internet;
    fn WinHttpOpenRequest(
        connection: Internet,
        verb: *const u16,
        object: *const u16,
        version: *const u16,
        referer: *const u16,
        accept: *const *const u16,
        flags: u32,
    ) -> Internet;
    fn WinHttpSetTimeouts(
        handle: Internet,
        resolve: i32,
        connect: i32,
        send: i32,
        receive: i32,
    ) -> Bool;
    fn WinHttpSetOption(handle: Internet, option: u32, buffer: *mut c_void, length: u32) -> Bool;
    fn WinHttpSendRequest(
        request: Internet,
        headers: *const u16,
        headers_len: u32,
        optional: *mut c_void,
        optional_len: u32,
        total_len: u32,
        context: usize,
    ) -> Bool;
    fn WinHttpReceiveResponse(request: Internet, reserved: *mut c_void) -> Bool;
    fn WinHttpQueryHeaders(
        request: Internet,
        level: u32,
        name: *const u16,
        buffer: *mut c_void,
        length: *mut u32,
        index: *mut u32,
    ) -> Bool;
    fn WinHttpReadData(request: Internet, buffer: *mut c_void, count: u32, read: *mut u32) -> Bool;
    fn WinHttpCloseHandle(handle: Internet) -> Bool;
}

const MAX_METADATA: usize = 1024 * 1024;
const MAX_ARCHIVE: usize = 16 * 1024 * 1024;
const MAX_REDIRECTS: usize = 4;
const TOTAL_TIMEOUT: Duration = Duration::from_secs(90);
// WinHTTP's default (0) only uses the machine-level static configuration.
// Automatic mode includes the user's Windows proxy settings and PAC rules.
const AUTOMATIC_PROXY: u32 = 4;
const DISABLE_FEATURE: u32 = 63;
const DISABLE_COOKIES_REDIRECTS_AUTHENTICATION: u32 = 1 | 2 | 4;
const AUTOLOGON_POLICY: u32 = 77;
const AUTOLOGON_HIGH: u32 = 2;
const SECURE: u32 = 0x0080_0000;
const STATUS_CODE: u32 = 19;
const LOCATION: u32 = 33;
const CONTENT_LENGTH: u32 = 5;

struct Handle(Internet);
impl Handle {
    fn new(handle: Internet) -> Result<Self, &'static str> {
        if handle.is_null() {
            Err("offline")
        } else {
            Ok(Self(handle))
        }
    }
}
impl Drop for Handle {
    fn drop(&mut self) {
        unsafe {
            WinHttpCloseHandle(self.0);
        }
    }
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}

// No URL decoding or canonicalisation is performed. In particular, accepting
// only exact hostnames prevents userinfo, numeric IPs, ports and suffix tricks.
fn redirect(url: &str) -> Option<(&str, &str)> {
    if url.len() > 8192
        || !url.is_ascii()
        || url
            .bytes()
            .any(|c| c <= 0x20 || c == 0x7f || c == b'\\' || c == b'#')
    {
        return None;
    }
    let rest = url.strip_prefix("https://")?;
    let (host, path) = rest.split_once('/')?;
    if !matches!(
        host,
        "release-assets.githubusercontent.com"
            | "objects.githubusercontent.com"
            | "github-releases.githubusercontent.com"
    ) {
        return None;
    }
    Some((host, &url[url.len() - path.len() - 1..]))
}

fn option(handle: &Handle, key: u32, value: u32) -> Result<(), &'static str> {
    let mut value = value;
    if unsafe { WinHttpSetOption(handle.0, key, (&mut value as *mut u32).cast(), 4) } == 0 {
        Err("offline")
    } else {
        Ok(())
    }
}

fn numeric_header(request: &Handle, header: u32) -> Result<u32, &'static str> {
    let mut value = 0u32;
    let mut length = 4u32;
    if unsafe {
        WinHttpQueryHeaders(
            request.0,
            header | 0x2000_0000,
            ptr::null(),
            (&mut value as *mut u32).cast(),
            &mut length,
            ptr::null_mut(),
        )
    } == 0
        || length != 4
    {
        return Err("metadata");
    }
    Ok(value)
}

fn text_header(request: &Handle, header: u32) -> Option<String> {
    let mut buf = vec![0u16; 8193];
    let mut len = (buf.len() * 2) as u32;
    let ok = unsafe {
        WinHttpQueryHeaders(
            request.0,
            header,
            ptr::null(),
            buf.as_mut_ptr().cast(),
            &mut len,
            ptr::null_mut(),
        )
    };
    if ok == 0 || len % 2 != 0 || len as usize > (buf.len() - 1) * 2 {
        return None;
    }
    String::from_utf16(&buf[..len as usize / 2]).ok()
}

fn response_error(status: u32) -> &'static str {
    match status {
        407 => "proxy_auth",
        429 => "rate_limit",
        408 | 500 | 502 | 503 | 504 => "offline",
        _ => "http_error",
    }
}

fn request_with_retry(
    download: bool,
    started: Instant,
    mut request: impl FnMut() -> Result<Vec<u8>, &'static str>,
) -> Result<Vec<u8>, &'static str> {
    let first = request();
    // Start over at GitHub to obtain a fresh redirect. Never retry invalid
    // metadata, a rejected redirect, a digest mismatch or a permanent HTTP error.
    let result = if matches!(first, Err("offline"))
        && started.elapsed() + Duration::from_secs(1) < TOTAL_TIMEOUT
    {
        std::thread::sleep(Duration::from_millis(400));
        request()
    } else {
        first
    };
    result.map_err(|error| match error {
        "offline" | "http_error" if download => "download_offline",
        "offline" | "http_error" => "check_offline",
        other => other,
    })
}

fn get(
    host: &str,
    path: &str,
    limit: usize,
    expected: Option<usize>,
    allow_redirect: bool,
) -> Result<Vec<u8>, &'static str> {
    let started = Instant::now();
    request_with_retry(expected.is_some(), started, || {
        get_once(host, path, limit, expected, allow_redirect, started)
    })
}

fn get_once(
    host: &str,
    path: &str,
    limit: usize,
    expected: Option<usize>,
    allow_redirect: bool,
    started: Instant,
) -> Result<Vec<u8>, &'static str> {
    let session = Handle::new(unsafe {
        WinHttpOpen(
            wide("EchemSpan").as_ptr(),
            AUTOMATIC_PROXY,
            ptr::null(),
            ptr::null(),
            0,
        )
    })?;
    if unsafe { WinHttpSetTimeouts(session.0, 7000, 10000, 10000, 15000) } == 0 {
        return Err("offline");
    }
    let mut host = host.to_owned();
    let mut path = path.to_owned();
    for hop in 0..=MAX_REDIRECTS {
        if started.elapsed() > TOTAL_TIMEOUT {
            return Err("offline");
        }
        let connection =
            Handle::new(unsafe { WinHttpConnect(session.0, wide(&host).as_ptr(), 443, 0) })?;
        let request = Handle::new(unsafe {
            WinHttpOpenRequest(
                connection.0,
                wide("GET").as_ptr(),
                wide(&path).as_ptr(),
                ptr::null(),
                ptr::null(),
                ptr::null(),
                SECURE,
            )
        })?;
        option(
            &request,
            DISABLE_FEATURE,
            DISABLE_COOKIES_REDIRECTS_AUTHENTICATION,
        )?;
        option(&request, AUTOLOGON_POLICY, AUTOLOGON_HIGH)?;
        let headers = wide("Accept: application/vnd.github+json, application/octet-stream\r\nAccept-Encoding: identity\r\n");
        if unsafe {
            WinHttpSendRequest(
                request.0,
                headers.as_ptr(),
                u32::MAX,
                ptr::null_mut(),
                0,
                0,
                0,
            )
        } == 0
            || unsafe { WinHttpReceiveResponse(request.0, ptr::null_mut()) } == 0
        {
            return Err("offline");
        }
        let status = numeric_header(&request, STATUS_CODE)?;
        if matches!(status, 301 | 302 | 303 | 307 | 308) {
            if !allow_redirect || hop == MAX_REDIRECTS {
                return Err("metadata");
            }
            let location = text_header(&request, LOCATION).ok_or("metadata")?;
            let (next_host, next_path) = redirect(&location).ok_or("metadata")?;
            host = next_host.to_owned();
            path = next_path.to_owned();
            continue;
        }
        if status != 200 {
            return Err(response_error(status));
        }
        if let Some(length) = text_header(&request, CONTENT_LENGTH) {
            let length: usize = length.parse().map_err(|_| "metadata")?;
            if length > limit || expected.is_some_and(|size| size != length) {
                return Err("integrity");
            }
        }
        let mut out = Vec::new();
        let mut buffer = [0u8; 16384];
        loop {
            if started.elapsed() > TOTAL_TIMEOUT {
                return Err("offline");
            }
            let mut read = 0u32;
            if unsafe {
                WinHttpReadData(
                    request.0,
                    buffer.as_mut_ptr().cast(),
                    buffer.len() as u32,
                    &mut read,
                )
            } == 0
            {
                return Err("offline");
            }
            if read == 0 {
                break;
            }
            let count = read as usize;
            if count > buffer.len() || count > limit.saturating_sub(out.len()) {
                return Err("integrity");
            }
            out.extend_from_slice(&buffer[..count]);
        }
        if expected.is_some_and(|size| out.len() != size) {
            return Err("integrity");
        }
        return Ok(out);
    }
    Err("metadata")
}

pub(super) fn latest() -> Result<Vec<u8>, &'static str> {
    get(
        "api.github.com",
        "/repos/hdragon7017-hash/EchemSpan/releases/latest",
        MAX_METADATA,
        None,
        false,
    )
}

pub(super) fn archive(version: &str, size: usize) -> Result<Vec<u8>, &'static str> {
    if version.len() > 32 {
        return Err("metadata");
    }
    let parts: Vec<_> = version.split('.').collect();
    if parts.len() != 3
        || parts
            .iter()
            .any(|part| part.is_empty() || !part.bytes().all(|b| b.is_ascii_digit()))
        || super::version(version).is_none()
        || !(1..=MAX_ARCHIVE).contains(&size)
    {
        return Err("metadata");
    }
    let path = format!("/hdragon7017-hash/EchemSpan/releases/download/v{version}/EchemSpan-v{version}-Windows-x64.zip");
    get("github.com", &path, size, Some(size), true)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn transient_failure_retries_once_and_distinguishes_the_download() {
        let mut calls = 0;
        let result = request_with_retry(true, Instant::now(), || {
            calls += 1;
            if calls == 1 {
                Err(response_error(503))
            } else {
                Ok(vec![1])
            }
        });
        assert_eq!(result, Ok(vec![1]));
        assert_eq!(calls, 2);
        calls = 0;
        assert_eq!(
            request_with_retry(true, Instant::now(), || {
                calls += 1;
                Err("offline")
            }),
            Err("download_offline")
        );
        assert_eq!(calls, 2);
    }

    #[test]
    fn permanent_failures_and_exhausted_deadlines_are_not_retried() {
        for (error, expected) in [
            (response_error(403), "check_offline"),
            (response_error(407), "proxy_auth"),
            (response_error(429), "rate_limit"),
            ("integrity", "integrity"),
            ("metadata", "metadata"),
        ] {
            let mut calls = 0;
            assert_eq!(
                request_with_retry(false, Instant::now(), || {
                    calls += 1;
                    Err(error)
                }),
                Err(expected)
            );
            assert_eq!(calls, 1);
        }
        let mut calls = 0;
        let result = request_with_retry(false, Instant::now() - TOTAL_TIMEOUT, || {
            calls += 1;
            Err("offline")
        });
        assert_eq!(result, Err("check_offline"));
        assert_eq!(calls, 1);
        assert_eq!(
            request_with_retry(true, Instant::now(), || Err(response_error(404))),
            Err("download_offline")
        );
    }

    #[test]
    fn redirect_requires_exact_official_https_host_and_safe_path() {
        assert_eq!(redirect("https://release-assets.githubusercontent.com/github-production-release-asset/x?sig=a%2Bb"), Some(("release-assets.githubusercontent.com", "/github-production-release-asset/x?sig=a%2Bb")));
        for bad in [
            "http://release-assets.githubusercontent.com/a",
            "https://release-assets.githubusercontent.com.evil.invalid/a",
            concat!(
                "https://release-assets.githubusercontent.com",
                "@evil.invalid/a"
            ),
            "https://release-assets.githubusercontent.com:443/a",
            "https://github.com/a",
            "https://release-assets.githubusercontent.com/a#b",
            "https://release-assets.githubusercontent.com/a\r\nCookie:x",
            "https://release-assets.githubusercontent.com\\@evil.invalid/a",
        ] {
            assert!(redirect(bad).is_none(), "{bad:?}");
        }
        assert!(redirect(&format!(
            "https://release-assets.githubusercontent.com/{}",
            "a".repeat(8192)
        ))
        .is_none());
    }
    #[test]
    fn rejects_invalid_version_and_size_without_network() {
        assert_eq!(archive("../a", 100), Err("metadata"));
        assert_eq!(archive("1.2.+3", 100), Err("metadata"));
        assert_eq!(archive("1.2.3/4", 100), Err("metadata"));
        assert_eq!(archive("1.2.3%2f4", 100), Err("metadata"));
        assert_eq!(archive(&"1".repeat(33), 100), Err("metadata"));
        assert_eq!(archive("1.2.3", 0), Err("metadata"));
        assert_eq!(archive("1.2.3", MAX_ARCHIVE + 1), Err("metadata"));
    }
}
