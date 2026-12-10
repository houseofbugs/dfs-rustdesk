#!/usr/bin/env python3
"""
Extract exact pinned toolchain versions and dependency hashes from an upstream
rustdesk/rustdesk checkout so future upstream releases automatically use
upstream's tested Rust, Flutter, LLVM, vcpkg, and bridge versions.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path


def extract_regex(text: str, pattern: str, name: str, default: str | None = None) -> str:
    m = re.search(pattern, text, re.MULTILINE)
    if m:
        return m.group(1).strip()
    if default is not None:
        print(f"[warn] Could not find {name} in upstream workflow; using fallback {default}", file=sys.stderr)
        return default
    print(f"::error::Could not extract {name} from upstream workflow", file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream-dir", required=True)
    parser.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    args = parser.parse_args()

    wf_dir = Path(args.upstream_dir) / ".github" / "workflows"
    fb = (wf_dir / "flutter-build.yml").read_text(encoding="utf-8")
    br = (wf_dir / "bridge.yml").read_text(encoding="utf-8")
    tm = (wf_dir / "third-party-RustDeskTempTopMostWindow.yml").read_text(encoding="utf-8")

    # Determine the Windows x64 Rust version (upstream uses SCITER_RUST_VERSION or RUST_VERSION)
    rust_ver = extract_regex(
        fb,
        r'^\s*SCITER_RUST_VERSION:\s*"([^"]+)"',
        "SCITER_RUST_VERSION",
        default=extract_regex(fb, r'^\s*RUST_VERSION:\s*"([^"]+)"', "RUST_VERSION", default="1.75"),
    )
    bridge_rust_ver = extract_regex(br, r'^\s*RUST_VERSION:\s*"([^"]+)"', "bridge RUST_VERSION", default=rust_ver)
    flutter_ver = extract_regex(fb, r'^\s*FLUTTER_VERSION:\s*"([^"]+)"', "FLUTTER_VERSION", default="3.24.5")
    llvm_ver = extract_regex(fb, r'^\s*LLVM_VERSION:\s*"([^"]+)"', "LLVM_VERSION", default="15.0.6")
    vcpkg_commit = extract_regex(fb, r'^\s*VCPKG_COMMIT_ID:\s*"([^"]+)"', "VCPKG_COMMIT_ID")
    cargo_expand_ver = extract_regex(br, r'^\s*CARGO_EXPAND_VERSION:\s*"([^"]+)"', "CARGO_EXPAND_VERSION", default="1.0.95")
    frb_ver = extract_regex(br, r'^\s*FLUTTER_RUST_BRIDGE_VERSION:\s*"([^"]+)"', "FLUTTER_RUST_BRIDGE_VERSION", default="1.80.1")
    bridge_flutter_ver = extract_regex(
        br,
        r'flutter-version:\s*"([^"]+)"[\s\S]*?artifact-name:\s*"bridge-artifact"',
        "bridge flutter-version",
        default="3.22.3",
    )
    topmost_commit = extract_regex(
        tm,
        r'git checkout ([0-9a-f]{7,40})',
        "RustDeskTempTopMostWindow commit",
        default="ecd8d6a139eee76845ea66423fb739af450fda90",
    )
    engine_sha = extract_regex(
        fb,
        r"windows-x64-release\.zip[^\n]*-ne\s*'([0-9a-fA-F]{64})'",
        "windows-x64-release.zip SHA256",
        default="ec8cabf36ee4ff24c8d98de25b00e70781eb03876265aee84d0fe554a110036e",
    )
    usbmmidd_sha = extract_regex(
        fb,
        r"usbmmidd_v2\.zip[^\n]*-ne\s*'([0-9a-fA-F]{64})'",
        "usbmmidd_v2.zip SHA256",
        default="629b51e9944762bae73948171c65d09a79595cf4c771a82ebc003fbba5b24f51",
    )
    printer_driver_sha = extract_regex(
        fb,
        r"\$checksum_driver\s*=\s*'([0-9a-fA-F]{64})'",
        "rustdesk_printer_driver SHA256",
        default="c4cf4d3b48c4d9079b243edc43bb1db03b076282bc259c9f49883e9db20fa8b5",
    )
    printer_adapter_sha = extract_regex(
        fb,
        r"\$checksum_adapter\s*=\s*'([0-9a-fA-F]{64})'",
        "printer_driver_adapter SHA256",
        default="e90e5d52c8807b4c6293c78a52479338715e0bf396b1b34802777b8c452e6781",
    )

    outputs = {
        "rust_version": rust_ver,
        "bridge_rust_version": bridge_rust_ver,
        "flutter_version": flutter_ver,
        "bridge_flutter_version": bridge_flutter_ver,
        "llvm_version": llvm_ver,
        "vcpkg_commit_id": vcpkg_commit,
        "cargo_expand_version": cargo_expand_ver,
        "flutter_rust_bridge_version": frb_ver,
        "topmost_commit": topmost_commit,
        "engine_sha256": engine_sha,
        "usbmmidd_sha256": usbmmidd_sha,
        "printer_driver_sha256": printer_driver_sha,
        "printer_adapter_sha256": printer_adapter_sha,
    }

    for k, v in outputs.items():
        print(f"{k}={v}")

    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as fh:
            for k, v in outputs.items():
                fh.write(f"{k}={v}\n")


if __name__ == "__main__":
    main()
