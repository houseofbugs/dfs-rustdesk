#!/usr/bin/env python3
"""
Apply Digital Forge Systems (DFS RustDesk) branding, self-hosted server defaults,
and Ed25519-verified GitHub Releases auto-update patches onto an upstream
rustdesk/rustdesk source checkout.

Required environment variables (passed via GitHub Actions Secrets):
  RENDEZVOUS_SERVER  - Self-hosted ID/Relay server hostname or IP
  RS_PUB_KEY         - Self-hosted RustDesk server Ed25519 public key (base64)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path


def fail(msg: str) -> None:
    print(f"::error::{msg}", file=sys.stderr)
    raise SystemExit(1)


def replace_exact(path: Path, old: str, new: str, *, count: int = 1, label: str = "") -> None:
    text = path.read_text(encoding="utf-8")
    occurrences = text.count(old)
    if occurrences != count:
        desc = f" ({label})" if label else ""
        fail(
            f"{path}{desc}: expected {count} occurrence(s) of target snippet, found {occurrences}.\n"
            f"Target snippet:\n{old[:400]}"
        )
    path.write_text(text.replace(old, new, count), encoding="utf-8", newline="")


def replace_regex(
    path: Path,
    pattern: str,
    repl,
    *,
    count: int = 1,
    flags: int = 0,
    label: str = "",
) -> None:
    text = path.read_text(encoding="utf-8")
    matches = list(re.finditer(pattern, text, flags=flags))
    if len(matches) != count:
        desc = f" ({label})" if label else ""
        fail(
            f"{path}{desc}: expected {count} regex match(es), found {len(matches)} for pattern:\n{pattern}"
        )
    repl_fn = repl if callable(repl) else (lambda _m, r=repl: r)
    updated = re.sub(pattern, repl_fn, text, count=count, flags=flags)
    path.write_text(updated, encoding="utf-8", newline="")


def rust_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def patch_hbb_common_config(
    upstream: Path,
    app_name: str,
    rendezvous_server: str,
    rs_pub_key: str,
    default_auto_update: bool,
) -> None:
    cfg = upstream / "libs" / "hbb_common" / "src" / "config.rs"
    if not cfg.is_file():
        fail(f"Missing submodule file: {cfg} (ensure submodules were checked out recursively)")

    srv_esc = rust_escape(rendezvous_server)
    key_esc = rust_escape(rs_pub_key)
    app_esc = rust_escape(app_name)

    replace_exact(
        cfg,
        'pub static ref PROD_RENDEZVOUS_SERVER: RwLock<String> = RwLock::new("".to_owned());',
        f'pub static ref PROD_RENDEZVOUS_SERVER: RwLock<String> = RwLock::new("{srv_esc}".to_owned());',
        label="PROD_RENDEZVOUS_SERVER",
    )
    replace_exact(
        cfg,
        'pub static ref APP_NAME: RwLock<String> = RwLock::new("RustDesk".to_owned());',
        f'pub static ref APP_NAME: RwLock<String> = RwLock::new("{app_esc}".to_owned());',
        label="APP_NAME",
    )
    if default_auto_update:
        replace_exact(
            cfg,
            "pub static ref DEFAULT_SETTINGS: RwLock<HashMap<String, String>> = Default::default();",
            'pub static ref DEFAULT_SETTINGS: RwLock<HashMap<String, String>> = RwLock::new(HashMap::from([\n        ("allow-auto-update".to_owned(), "Y".to_owned()),\n    ]));',
            label="DEFAULT_SETTINGS allow-auto-update",
        )

    replace_regex(
        cfg,
        r'pub const RENDEZVOUS_SERVERS: &\[&str\] = &\[[^\]]*\];',
        f'pub const RENDEZVOUS_SERVERS: &[&str] = &["{srv_esc}"];',
        label="RENDEZVOUS_SERVERS",
    )
    replace_regex(
        cfg,
        r'pub const RS_PUB_KEY: &str = "[^"]*";',
        f'pub const RS_PUB_KEY: &str = "{key_esc}";',
        label="RS_PUB_KEY",
    )
    print(f"[ok] Patched {cfg}")


def patch_common_rs(upstream: Path, owner: str, repo: str) -> None:
    common = upstream / "src" / "common.rs"

    # 1. Allow GUI update check on startup even for custom-branded app name
    replace_exact(
        common,
        """pub fn check_software_update() {
    if is_custom_client() {
        return;
    }""",
        """pub fn check_software_update() {""",
        label="check_software_update custom client gate",
    )

    # 2. Point trusted GitHub release tag URL validator at our repo
    replace_exact(
        common,
        """        ["rustdesk", "rustdesk", "releases", "tag", release_id] => *release_id,
        ["rustdesk", "rustdesk", "releases", "tag", release_id, ""] => *release_id,""",
        f"""        ["{owner}", "{repo}", "releases", "tag", release_id] => *release_id,
        ["{owner}", "{repo}", "releases", "tag", release_id, ""] => *release_id,""",
        label="release_id_from_update_url owner/repo",
    )

    # 3. Replace do_check_software_update() to resolve GitHub /releases/latest redirect (no API rate limit)
    releases_latest = f"https://github.com/{owner}/{repo}/releases/latest"
    releases_root = f"https://github.com/{owner}/{repo}/releases"
    old_fn_pattern = (
        r"#\[tokio::main\(flavor = \"current_thread\"\)\]\s*"
        r"pub async fn do_check_software_update\(\) -> hbb_common::ResultType<\(\)> \{[\s\S]*?"
        r"    let result = response_bytes\.and_then\(process_software_update_check_response\);\s*"
        r"    if result\.is_err\(\) \{\s*"
        r"        clear_software_update_url\(\);\s*"
        r"    \}\s*"
        r"    result\s*"
        r"\}"
    )
    new_fn = f"""#[tokio::main(flavor = "current_thread")]
pub async fn do_check_software_update() -> hbb_common::ResultType<()> {{
    let url = "{releases_latest}".to_owned();
    let proxy_conf = Config::get_socks();
    let tls_url = get_url_for_tls(&url, &proxy_conf);
    let tls_type = get_cached_tls_type(tls_url);
    let is_tls_not_cached = tls_type.is_none();
    let tls_type = tls_type.unwrap_or(TlsType::Rustls);
    let client = create_http_client_async(tls_type, false);
    let latest_release_response: ResultType<_> = match client.head(&url).send().await {{
        Ok(resp) => Ok((tls_type, resp)),
        Err(err) => {{
            if is_tls_not_cached && err.is_request() {{
                let tls_type = TlsType::NativeTls;
                let client = create_http_client_async(tls_type, false);
                match client.head(&url).send().await {{
                    Ok(resp) => Ok((tls_type, resp)),
                    Err(err) => Err(err.into()),
                }}
            }} else {{
                Err(err.into())
            }}
        }}
    }};
    let response_bytes = match latest_release_response {{
        Ok((used_tls_type, response)) => {{
            upsert_tls_cache(tls_url, used_tls_type, false);
            let status = response.status();
            if !status.is_success() {{
                Err(anyhow!(
                    "Software update check failed with HTTP status: {{status}}"
                ))
            }} else {{
                let final_url = response.url().as_str().to_owned();
                if final_url.trim_end_matches('/') == "{releases_root}" {{
                    clear_software_update_url();
                    return Ok(());
                }}
                serde_json::to_vec(&serde_json::json!({{ "url": final_url }}))
                    .map(Bytes::from)
                    .map_err(|err| err.into())
            }}
        }}
        Err(err) => Err(err),
    }};
    let result = response_bytes.and_then(process_software_update_check_response);
    if result.is_err() {{
        clear_software_update_url();
    }}
    result
}}"""
    replace_regex(common, old_fn_pattern, lambda _: new_fn, label="do_check_software_update")

    # 4. Keep unit tests in src/common.rs consistent with our repo owner/name
    text = common.read_text(encoding="utf-8")
    test_marker = "fn parses_stable_rustdesk_release_url()"
    idx = text.find(test_marker)
    if idx != -1:
        before = text[:idx]
        after = text[idx:].replace(
            "github.com/rustdesk/rustdesk/releases/",
            f"github.com/{owner}/{repo}/releases/",
        ).replace(
            "github.com:8443/rustdesk/rustdesk/releases/",
            f"github.com:8443/{owner}/{repo}/releases/",
        ).replace(
            "github.com:443/rustdesk/rustdesk/releases/",
            f"github.com:443/{owner}/{repo}/releases/",
        ).replace(
            "example.com/rustdesk/rustdesk/releases/",
            f"example.com/{owner}/{repo}/releases/",
        )
        common.write_text(before + after, encoding="utf-8", newline="")

    print(f"[ok] Patched {common}")


def patch_updater(upstream: Path, owner: str, repo: str, package_id: str, pubkey: dict) -> None:
    # 1. src/updater.rs — allow MSI auto-update even when APP_NAME != "RustDesk"
    updater_rs = upstream / "src" / "updater.rs"
    replace_exact(
        updater_rs,
        "let update_msi = crate::platform::is_msi_installed()? && !crate::is_custom_client();",
        "let update_msi = crate::platform::is_msi_installed()?;",
        label="updater.rs update_msi",
    )

    # 2. src/flutter_ffi.rs — same MSI check for manual GUI update trigger
    ffi_rs = upstream / "src" / "flutter_ffi.rs"
    replace_exact(
        ffi_rs,
        "let update_msi = crate::platform::windows::is_msi_installed()? && !crate::is_custom_client();",
        "let update_msi = crate::platform::windows::is_msi_installed()?;",
        label="flutter_ffi.rs update_msi",
    )

    # 3. src/updater/artifact.rs — point release download prefix & URL allowlist at our repo
    artifact_rs = upstream / "src" / "updater" / "artifact.rs"
    replace_exact(
        artifact_rs,
        'format!("https://github.com/rustdesk/rustdesk/releases/download/{release_id}/");',
        f'format!("https://github.com/{owner}/{repo}/releases/download/{{release_id}}/");',
        label="artifact.rs expected_artifact_url_prefix",
    )
    replace_exact(
        artifact_rs,
        '''    if owner != "rustdesk"
        || repo != "rustdesk"''',
        f'''    if owner != "{owner}"
        || repo != "{repo}"''',
        label="artifact.rs get_update_download_file_from_url owner/repo",
    )
    # Keep artifact.rs unit tests passing
    text = artifact_rs.read_text(encoding="utf-8")
    test_idx = text.find("#[cfg(test)]")
    if test_idx != -1:
        before = text[:test_idx]
        after = text[test_idx:].replace(
            "github.com/rustdesk/rustdesk/releases/download/",
            f"github.com/{owner}/{repo}/releases/download/",
        ).replace(
            "github.com:443/rustdesk/rustdesk/releases/download/",
            f"github.com:443/{owner}/{repo}/releases/download/",
        )
        artifact_rs.write_text(before + after, encoding="utf-8", newline="")

    # 4. src/update_metadata.rs — embed DFS Ed25519 public key and package_id
    metadata_rs = upstream / "src" / "update_metadata.rs"
    key_id = pubkey["key_id"]
    key_bytes = pubkey["public_key_bytes"]
    if len(key_bytes) != 32:
        fail(f"Expected 32-byte Ed25519 public key, got {len(key_bytes)}")
    formatted_bytes = ", ".join(str(int(b)) for b in key_bytes)

    replace_exact(
        metadata_rs,
        'pub(crate) const PUBLIC_UPDATE_PACKAGE_ID: &str = "rustdesk";',
        f'pub(crate) const PUBLIC_UPDATE_PACKAGE_ID: &str = "{package_id}";',
        label="PUBLIC_UPDATE_PACKAGE_ID",
    )
    replace_regex(
        metadata_rs,
        r"const TRUSTED_UPDATE_KEYS: &\[TrustedUpdateKey\] = &\[TrustedUpdateKey \{[\s\S]*?\}\];",
        (
            "const TRUSTED_UPDATE_KEYS: &[TrustedUpdateKey] = &[TrustedUpdateKey {\n"
            f'    key_id: "{key_id}",\n'
            "    algorithm: SIGNATURE_ALGORITHM,\n"
            f"    public_key: [{formatted_bytes}],\n"
            "}];"
        ),
        label="TRUSTED_UPDATE_KEYS",
    )

    # 5. res/update/generate_update_metadata.py — align KEY_ID so upstream signer/verifier works natively
    gen_py = upstream / "res" / "update" / "generate_update_metadata.py"
    replace_regex(
        gen_py,
        r'^KEY_ID = "[^"]+"$',
        f'KEY_ID = "{key_id}"',
        flags=re.MULTILINE,
        label="generate_update_metadata.py KEY_ID",
    )

    print(f"[ok] Patched updater pipeline for {owner}/{repo} (key_id={key_id})")


def patch_flutter_ui(upstream: Path, owner: str, repo: str) -> None:
    releases_latest = f"https://github.com/{owner}/{repo}/releases/latest"

    # 1. Desktop home page: enable update card & point download link to our GitHub releases
    home = upstream / "flutter" / "lib" / "desktop" / "pages" / "desktop_home_page.dart"
    replace_exact(
        home,
        """    if (!bind.isCustomClient() &&
        updateUrl.isNotEmpty &&
        !isCardClosed &&
        bind.mainUriPrefixSync().contains('rustdesk')) {""",
        """    if (updateUrl.isNotEmpty &&
        !isCardClosed &&
        bind.mainUriPrefixSync().contains('rustdesk')) {""",
        label="desktop_home_page.dart update card visibility",
    )
    replace_exact(
        home,
        "final Uri url = Uri.parse('https://rustdesk.com/download');",
        f"final Uri url = Uri.parse('{releases_latest}');",
        label="desktop_home_page.dart download URL",
    )

    # 2. Desktop settings page: show "Check for software update on startup" checkbox
    settings = upstream / "flutter" / "lib" / "desktop" / "pages" / "desktop_setting_page.dart"
    replace_exact(
        settings,
        """      if (!isWeb && !bind.isCustomClient())
        _OptionCheckBox(
          context,
          'Check for software update on startup',""",
        """      if (!isWeb)
        _OptionCheckBox(
          context,
          'Check for software update on startup',""",
        label="desktop_setting_page.dart check update checkbox",
    )

    # 3. flutter/lib/common.dart: enable startup checkUpdate() for custom-branded client
    common_dart = upstream / "flutter" / "lib" / "common.dart"
    replace_exact(
        common_dart,
        """void checkUpdate() {
  if (!isWeb) {
    if (!bind.isCustomClient()) {""",
        """void checkUpdate() {
  if (!isWeb) {
    if (true) {""",
        label="flutter/lib/common.dart checkUpdate()",
    )

    print("[ok] Patched Flutter desktop UI update hooks")


def patch_windows_branding_and_icons(
    upstream: Path,
    assets_dir: Path,
    branding: dict,
) -> None:
    app_name = branding["app_name"]
    display_name = branding["display_name"]
    company_name = branding["company_name"]
    file_desc = branding["file_description"]
    copyright_str = branding["copyright"]

    # 1. CMakeLists.txt — set output binary name to DFSRustDesk.exe
    cmake = upstream / "flutter" / "windows" / "CMakeLists.txt"
    replace_exact(
        cmake,
        'set(BINARY_NAME "rustdesk")',
        f'set(BINARY_NAME "{app_name}")',
        label="CMakeLists.txt BINARY_NAME",
    )

    # 2. Runner.rc — Windows file properties & version info
    rc = upstream / "flutter" / "windows" / "runner" / "Runner.rc"
    replace_exact(
        rc,
        'VALUE "CompanyName", "Purslane Tech Pte. Ltd." "\\0"',
        f'VALUE "CompanyName", "{company_name}" "\\0"',
        label="Runner.rc CompanyName",
    )
    replace_exact(
        rc,
        'VALUE "FileDescription", "RustDesk Remote Desktop" "\\0"',
        f'VALUE "FileDescription", "{file_desc}" "\\0"',
        label="Runner.rc FileDescription",
    )
    replace_exact(
        rc,
        'VALUE "InternalName", "rustdesk" "\\0"',
        f'VALUE "InternalName", "{app_name}" "\\0"',
        label="Runner.rc InternalName",
    )
    replace_regex(
        rc,
        r'VALUE "LegalCopyright", "Copyright[^"]*" "\\0"',
        f'VALUE "LegalCopyright", "{copyright_str}" "\\0"',
        label="Runner.rc LegalCopyright",
    )
    replace_exact(
        rc,
        'VALUE "OriginalFilename", "rustdesk.exe" "\\0"',
        f'VALUE "OriginalFilename", "{app_name}.exe" "\\0"',
        label="Runner.rc OriginalFilename",
    )
    replace_exact(
        rc,
        'VALUE "ProductName", "RustDesk" "\\0"',
        f'VALUE "ProductName", "{display_name}" "\\0"',
        label="Runner.rc ProductName",
    )

    # 3. MSI preprocess.py — point Add/Remove Programs links at our GitHub repository
    msi_py = upstream / "res" / "msi" / "preprocess.py"
    repo_url = f'https://github.com/{branding["github_owner"]}/{branding["github_repo"]}'
    replace_exact(
        msi_py,
        '"v": "https://github.com/rustdesk/rustdesk",',
        f'"v": "{repo_url}",',
        count=2,
        label="preprocess.py ARP repo links",
    )
    replace_exact(
        msi_py,
        '"v": "https://github.com/rustdesk/rustdesk/issues/",',
        f'"v": "{repo_url}/issues/",',
        label="preprocess.py ARP HelpLink",
    )

    # 4. Copy DFS icon assets everywhere Windows/Flutter/MSI reads icons
    icon_copies = [
        ("icon.ico", upstream / "res" / "icon.ico"),
        ("tray-icon.ico", upstream / "res" / "tray-icon.ico"),
        ("icon.ico", upstream / "flutter" / "windows" / "runner" / "resources" / "app_icon.ico"),
        ("icon.ico", upstream / "res" / "msi" / "Package" / "Resources" / "icon.ico"),
        ("icon.png", upstream / "res" / "icon.png"),
        ("icon.png", upstream / "flutter" / "assets" / "icon.png"),
        ("logo.png", upstream / "flutter" / "assets" / "logo.png"),
        ("32x32.png", upstream / "res" / "32x32.png"),
        ("64x64.png", upstream / "res" / "64x64.png"),
        ("128x128.png", upstream / "res" / "128x128.png"),
        ("128x128@2x.png", upstream / "res" / "128x128@2x.png"),
    ]
    for src_name, dst in icon_copies:
        src = assets_dir / src_name
        if not src.is_file():
            fail(f"Missing DFS asset file: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    print(f"[ok] Applied Windows branding ({display_name} / {app_name}.exe) and copied {len(icon_copies)} icon assets")


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply DFS RustDesk patches to upstream source tree.")
    parser.add_argument("--upstream-dir", required=True, help="Path to checked-out upstream rustdesk/rustdesk repo")
    parser.add_argument(
        "--overlay-dir",
        default=str(Path(__file__).resolve().parent.parent),
        help="Path to dfs-rustdesk builder repository root",
    )
    args = parser.parse_args()

    upstream = Path(args.upstream_dir).resolve()
    overlay = Path(args.overlay_dir).resolve()

    rendezvous_server = os.environ.get("RENDEZVOUS_SERVER", "").strip()
    rs_pub_key = os.environ.get("RS_PUB_KEY", "").strip()
    if not rendezvous_server:
        fail("RENDEZVOUS_SERVER environment variable is required")
    if not rs_pub_key:
        fail("RS_PUB_KEY environment variable is required")

    branding = json.loads((overlay / "config" / "dfs-branding.json").read_text(encoding="utf-8"))
    pubkey = json.loads((overlay / "config" / "update-public-key.json").read_text(encoding="utf-8"))

    patch_hbb_common_config(
        upstream=upstream,
        app_name=branding["app_name"],
        rendezvous_server=rendezvous_server,
        rs_pub_key=rs_pub_key,
        default_auto_update=bool(branding.get("default_auto_update", True)),
    )
    patch_common_rs(
        upstream=upstream,
        owner=branding["github_owner"],
        repo=branding["github_repo"],
    )
    patch_updater(
        upstream=upstream,
        owner=branding["github_owner"],
        repo=branding["github_repo"],
        package_id=branding["package_id"],
        pubkey=pubkey,
    )
    patch_flutter_ui(
        upstream=upstream,
        owner=branding["github_owner"],
        repo=branding["github_repo"],
    )
    patch_windows_branding_and_icons(
        upstream=upstream,
        assets_dir=overlay / "assets",
        branding=branding,
    )
    print("[ok] All DFS RustDesk patches applied successfully.")


if __name__ == "__main__":
    main()
