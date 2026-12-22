"""Audit the two native Windows product files against the reviewed release digests."""
import argparse
from pathlib import Path

import hashlib
import json


def audit(path: Path) -> None:
    expected = json.loads(Path(__file__).with_name("distribution.json").read_bytes())
    if set(expected) != {"EchemSpan.exe", "WebView2Loader.dll"} or path.name != "EchemSpan.exe":
        raise SystemExit("Invalid native component list")
    files = {path.with_name(name) for name in expected}
    total = 0
    for actual in files:
        data = actual.read_bytes()
        if not data.startswith(b"MZ") or hashlib.sha256(data).hexdigest() != expected[actual.name]:
            raise SystemExit(f"Unexpected native component: {actual}")
        total += len(data)
    if total > 16 * 2**20:
        raise SystemExit("Native application exceeds 16 MiB")
    for extra in path.parent.rglob("*"):
        if extra.is_file() and extra not in files and extra.suffix.lower() in {".exe",".dll",".py",".pyd",".pyc",".pyz"}:
            raise SystemExit(f"Unexpected runtime component: {extra}")
    print(f"Native pair: {total:,} bytes ({total/2**20:.2f} MiB), no separate runtime")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=Path("dist/EchemSpan.exe"))
    audit(parser.parse_args().path)
