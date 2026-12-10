# DFS RustDesk (Custom Windows Build & Auto-Update Pipeline)

Automated builder repository for **Digital Forge Systems (DFS RustDesk)** — a custom-branded Windows `x86_64` build of [RustDesk](https://github.com/rustdesk/rustdesk) pre-configured for our self-hosted ID/Relay server with cryptographic auto-updates directly from this repository's GitHub Releases.

## What This Pipeline Does

- **Tracks Upstream Automatically**: Every 6 hours, `.github/workflows/check-upstream.yml` checks [`rustdesk/rustdesk`](https://github.com/rustdesk/rustdesk/releases/latest) for a new stable release.
- **Applies DFS Patches & Branding**:
  - Injects our self-hosted ID/Relay server (`RENDEZVOUS_SERVER`) and server public key (`RS_PUB_KEY`) from GitHub Actions Secrets (kept out of git source).
  - Brands the Windows executable, Windows Service, MSI installer, and icons as **DFS RustDesk** (`DFSRustDesk.exe`, service `DFSRustDesk`, manufacturer `Digital Forge Systems`).
  - Enables `allow-auto-update` by default while keeping Settings accessible for admins.
  - Retargets RustDesk's native updater to `https://github.com/houseofbugs/dfs-rustdesk/releases/latest` (zero GitHub API rate-limit issues) and pins our dedicated Ed25519 update-verification public key (`config/update-public-key.json`).
- **Builds Windows `x86_64` EXE + MSI**:
  - `dfs-rustdesk-<version>-x86_64.exe` (self-extracting portable runner & installer)
  - `dfs-rustdesk-<version>-x86_64.msi` (Windows Installer for GPO / Intune deployment)
- **Cryptographically Signs Update Metadata**:
  - Generates and signs `rustdesk-update.json` + `rustdesk-update.json.sig` using our Ed25519 private seed (`DFS_UPDATE_ED25519_SEED`) and verifies both binaries' SHA-256 digests before publishing as the new Latest Release.
  - Installed DFS RustDesk clients (both EXE and MSI) automatically detect, verify, and silently install updates when idle.

## Repository Secrets & Variables

Configure under **Settings → Secrets and variables → Actions**:

| Type | Name | Required | Purpose |
| --- | --- | --- | --- |
| Secret | `RENDEZVOUS_SERVER` | Yes | Self-hosted ID/Relay server hostname (`rustdesk.digitalforgesystems.com`) |
| Secret | `RS_PUB_KEY` | Yes | Self-hosted RustDesk server Ed25519 public key |
| Secret | `DFS_UPDATE_ED25519_SEED` | Yes | Base64 32-byte Ed25519 private seed matching `config/update-public-key.json` |
| Secret | `WINDOWS_CERT_PFX_BASE64` | Optional | Base64-encoded `.pfx` Windows Authenticode code-signing certificate |
| Secret | `WINDOWS_CERT_PASSWORD` | Optional | Password for `WINDOWS_CERT_PFX_BASE64` |
| Variable | `WINDOWS_TIMESTAMP_URL` | Optional | RFC 3161 timestamp server (defaults to `http://timestamp.digicert.com`) |

## Manual Builds / Rebuilds

Trigger **Actions → Build and Publish DFS RustDesk Release → Run workflow**:
- Leave `upstream_tag` blank to build the latest stable upstream RustDesk release, or enter a specific tag (e.g. `1.5.5`).
- Check `force_rebuild` if you updated branding/icons and want to republish the same version tag.

## Evergreen Direct Download Links (Always Latest)

Use these permanent URLs on your ticket portal or scripts — they automatically redirect to the latest published release:

- **Standalone EXE (Remote Support / Interactive Installer)**:
  `https://github.com/houseofbugs/dfs-rustdesk/releases/latest/download/dfs-rustdesk-x86_64.exe`
- **Windows MSI (GPO / Intune)**:
  `https://github.com/houseofbugs/dfs-rustdesk/releases/latest/download/dfs-rustdesk-x86_64.msi`

## Deployment Commands

- **Interactive EXE install**: Double-click `dfs-rustdesk-<version>-x86_64.exe` and click **Install**.
- **Silent EXE install**:
  ```powershell
  .\dfs-rustdesk-<version>-x86_64.exe --silent-install
  ```
- **Silent MSI install (GPO / Intune)**:
  ```powershell
  msiexec /i dfs-rustdesk-<version>-x86_64.msi /qn
  ```
