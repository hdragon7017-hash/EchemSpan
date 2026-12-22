"""Audit the two native Windows product files against their build inputs."""
import argparse
from pathlib import Path

import hashlib


def audit(path: Path) -> None:
    # Native distribution has no Python archive. Audit the two PE files
    # against build inputs and reject accidental adjacent runtimes.
    native = Path(__file__).resolve().parents[1] / "prototype/bin"
    files = [(path, native / "EchemSpan-Symmetric.exe"),
             (path.with_name("WebView2Loader.dll"), native / "WebView2Loader.dll")]
    total = 0
    for actual, source in files:
        data = actual.read_bytes()
        if not data.startswith(b"MZ") or hashlib.sha256(data).digest() != hashlib.sha256(source.read_bytes()).digest():
            raise SystemExit(f"Unexpected native component: {actual}")
        total += len(data)
    if total > 16 * 2**20:
        raise SystemExit("Native application exceeds 16 MiB")
    for extra in path.parent.rglob("*"):
        if extra.is_file() and extra not in {p for p,_ in files} and extra.suffix.lower() in {".exe",".dll",".py",".pyd",".pyc",".pyz"}:
            raise SystemExit(f"Unexpected runtime component: {extra}")
    print(f"Native pair: {total:,} bytes ({total/2**20:.2f} MiB), no separate runtime")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=Path("dist/EchemSpan.exe"))
    audit(parser.parse_args().path)
