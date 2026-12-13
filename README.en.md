<p align="right">
  <a href="README.md">Русский</a> · <strong>English</strong>
</p>

<div align="center">
  <img src="docs/assets/hero-en.svg" width="100%" alt="Shlyuz — Desktop tunnel controller and IP rotator for OpenCode" />
</div>

<p align="center">
  <strong>Controlled egress routing for OpenCode — over Cloudflare WARP (IPv6 /64) or VLESS/Reality.</strong><br/>
  Native desktop console and CLI rotator with real quota verification before tunnel handover.<br/>
  Scoped strictly to OpenCode — other system applications and existing VPNs remain untouched.
</p>

<p align="center">
  <a href="#installation"><img src="https://img.shields.io/badge/Linux-Arch%20%7C%20Debian%20%7C%20Fedora%20%7C%20Any-1C1F23?style=for-the-badge&logo=linux&logoColor=E0A458&labelColor=0E0F11" alt="Linux All Distros" /></a>
  <a href="#installation"><img src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-1C1F23?style=for-the-badge&logo=windows&logoColor=E0A458&labelColor=0E0F11" alt="Windows x64" /></a>
  <a href="https://github.com/qubertuwu/shlyuz/releases"><img src="https://img.shields.io/github/v/release/qubertuwu/shlyuz?style=for-the-badge&color=E0A458&labelColor=0E0F11&label=Release" alt="Latest Release" /></a>
  <a href="https://github.com/qubertuwu/shlyuz/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/qubertuwu/shlyuz/release.yml?style=for-the-badge&labelColor=0E0F11&label=CI%20Build" alt="CI Status" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-1C1F23?style=for-the-badge&labelColor=0E0F11" alt="MIT License" /></a>
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#features">Features</a> ·
  <a href="#how-it-works">Architecture</a> ·
  <a href="#network-modes">Network Modes</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#local-api">API</a> ·
  <a href="#troubleshooting--faq">FAQ</a>
</p>

---

## Overview

**Shlyuz** is a cross-platform desktop control console and CLI tunnel rotator for **OpenCode** (Desktop and CLI). It establishes an isolated local tunnel over **Cloudflare WARP (`usque`)** and/or **VLESS / Reality (`sing-box`)**, filters out dead endpoints and excluded regions, probes real API quota through `opencode-cli`, and clears cached free-limit flags in OpenCode's local SQLite state when needed.

Instead of bundling Electron or rerouting your entire machine, Shlyuz runs in a lightweight native **GTK3 + WebKit2 4.1** window on Linux and **WebView2** on Windows, works without root privileges by default, and tracks strictly its own child PIDs.

---

## Screenshots

<p align="center">
  <img src="docs/assets/screenshots/desk.png" width="100%" alt="Main Console — Active egress IP, route topology, controls, and live event stream" />
</p>

<details>
<summary><strong>Show remaining views: VLESS Nodes, WARP Hops, Logs, Settings</strong></summary>

<br/>

| View | Description |
|---|---|
| **VLESS Nodes** | Dense read-only profile table imported from a local SQLite profile store, ISO country & protocol filters, and parallel Clash API latency sweep. |
| **WARP Hops** | Foreign transport hops (`hops.txt`) used to establish WARP tunnels reliably, plus one-click scanner refresh (`refresh_hops.py`). |
| **Logs** | Four live log streams (`rotator`, `sing-box`, `usque`, `warp-relay`) with substring search and pauseable auto-scroll. |
| **Settings** | Real-time environment path validation, `--max-tries` configuration, OpenCode Desktop auto-launch, and excluded country ISO chips. |

<p align="center">
  <img src="docs/assets/screenshots/nodes.png" width="49%" alt="VLESS Nodes View" />
  <img src="docs/assets/screenshots/hops.png" width="49%" alt="WARP Hops View" />
</p>
<p align="center">
  <img src="docs/assets/screenshots/logs.png" width="49%" alt="Logs View" />
  <img src="docs/assets/screenshots/settings.png" width="49%" alt="Settings View" />
</p>

</details>

---

## Features

| Category | Capability | Details |
|---|---|---|
| **Transport** | **Dual Backends (`Auto / WARP / VLESS`)** | Cloudflare WARP via `usque` v4.2 (MASQUE + foreign hops + IPv6 `/64`) and `sing-box` for VLESS / Reality / TLS / WS / gRPC / HTTPUpgrade. `Auto` mode automatically falls back between backends on failure. |
| **Node Sweep** | **Parallel Clash API Probing** | Up to 120 profiles from a local SQLite profile store are probed concurrently against `opencode.ai/zen/v1/models`, sorting live nodes by measured latency before rotation begins. |
| **Quota Guard** | **Live Probe & Flag Reset** | Runs `opencode-cli --standalone` through the tunnel before marking an exit connected; safely clears `state.free-limit` in `drafts.sqlite` on demand. |
| **Isolation** | **Zero-Root Proxy & Optional TUN** | Defaults to a local mixed proxy (`127.0.0.1:10808`) scoped only to OpenCode. Optional `sb-ocwarp` TUN mode filters traffic by process name. |
| **Coexistence** | **Safe Alongside Existing VPNs** | `ProcessManager` tracks only its own spawned PIDs (`warp/logs/pids.json`) so existing system VPNs and proxies are never interrupted. |
| **Interface** | **Native Window + Physical Hotkeys** | Dark engineering console built on `React 19 + Tailwind v4 + Geist`, layout-independent hotkeys (`KeyboardEvent.code`), and full `prefers-reduced-motion` support. |
| **Packaging** | **All Linux Distros + Windows x64** | Prebuilt `.pkg.tar.zst`, `.deb`, `.rpm`, universal `.tar.gz` + `install.sh`, standalone `shlyuz-windows-x64.exe`, and portable `.zip`. |

---

## How It Works

<p align="center">
  <img src="docs/assets/architecture-en.svg" width="100%" alt="Shlyuz 4-layer system architecture" />
</p>

Shlyuz is structured into four decoupled layers:

1. **Desktop Shell & UI (`app/window.py`, `app/ui/dist/`)** — opens a native `Gtk 3 + WebKit2 4.1` window (`1120×720`, browser fallback) on Linux, or `WebView2` / `Edge --app` on Windows. The built React bundle and `Geist` fonts are served locally with zero external CDN dependencies.
2. **Local HTTP/SSE Bridge (`app/server.py`)** — Python standard-library `ThreadingHTTPServer` bound strictly to `127.0.0.1` on an ephemeral port. Each launch creates a fresh cryptographic Bearer token injected into `index.html` and enforced on all `/api/*` requests.
3. **Rotation Controller (`warp/run.py`, `warp/scripts/`)** — orchestrates tunnel lifecycles, reads local VLESS profiles in strict `read-only` mode, refreshes foreign WARP hops (`refresh_hops.py`), runs real quota checks, and tracks child PIDs.
4. **Tunnel Engines (`sing-box`, `usque`, `warp_relay.py`)** — provide the local mixed proxy `127.0.0.1:10808`, Clash API `127.0.0.1:9091`, WARP MASQUE transport, and optional `sb-ocwarp` TUN device.

For state-machine details, SSE protocol specs, and threat model, see [docs/ARCHITECTURE.en.md](docs/ARCHITECTURE.en.md).

---

## Traffic Path

<p align="center">
  <img src="docs/assets/traffic-flow-en.svg" width="100%" alt="Network traffic path from OpenCode to opencode.ai" />
</p>

1. **OpenCode Desktop / CLI** receives `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, and `--proxy-server=http://127.0.0.1:10808` (or is matched by process name in TUN mode).
2. **`sing-box`** accepts local connections and forwards them to the active outbound (`WARP` via local `usque:40000` SOCKS5 or the active VLESS/Reality profile).
3. **In WARP mode**, when direct Cloudflare endpoints are blocked or rate-limited, `warp_relay.py` tunnels transport through a verified foreign hop from `warp/configs/hops.txt`.
4. **Quota Verification** executes an isolated `opencode-cli --standalone` probe over the active tunnel; the exit is marked ready only on `200 OK`.

---

## Network Modes

<p align="center">
  <img src="docs/assets/modes-en.svg" width="100%" alt="Comparison of Proxy Mode and TUN Mode" />
</p>

| Aspect | Proxy Mode (`--no-tun`, default) | TUN Mode (`--tun`) |
|---|---|---|
| **Privileges** | Standard user (no root/admin) | Elevated via `pkexec` or `sudo -E` |
| **Entry Point** | `http://127.0.0.1:10808` (HTTP + SOCKS5) | Virtual `sb-ocwarp` interface |
| **Process Scope** | OpenCode launched by Shlyuz | `ai.opencode`, `opencode-cli`, `opencode` |
| **QUIC / DNS Leak Control** | Tunneled via local proxy | Explicit `UDP/443` reject + DoH `1.1.1.1:443` |
| **GUI Environment Under `sudo`** | Not applicable | Preserves `WAYLAND_DISPLAY`, `DISPLAY`, `XDG_RUNTIME_DIR`, and user file ownership |
| **OS Support** | Linux & Windows | Linux (`/dev/net/tun`) |

---

## Rotation Lifecycle

<p align="center">
  <img src="docs/assets/rotation-cycle-en.svg" width="100%" alt="Automatic exit rotation lifecycle" />
</p>

1. **Candidate Selection**: in `VLESS` mode, compatible profiles (`raw`/`tcp`/`ws`/`grpc`/`httpupgrade`, TLS/Reality, excluding unsupported `xhttp`) are deduplicated by latency tier and swept concurrently through the Clash API. In `WARP` mode, the next foreign hop from `hops.txt` is selected.
2. **Exit & Region Verification**: probes external IP, ISO country, and Cloudflare `colo`; skips excluded regions (`RU`, `BY`, `CN`, `IR`, `SY` by default) and previously exhausted IPv6 `/64` blocks.
3. **Real Quota Probe**: invokes `opencode-cli --standalone`; finishes on `200 OK`, or clears the limit flag and advances to the next candidate on `429 / free-limit` or timeout (up to `--max-tries`, default `15`).
4. **Auto Fallback**: in `--mode auto`, exhausting attempts on one backend seamlessly fails over to the other (`WARP ↔ VLESS`).

---

## Installation

<p align="center">
  <img src="docs/assets/platforms-en.svg" width="100%" alt="Packages for Linux distributions and Windows x64" />
</p>

Prebuilt packages are published on **[GitHub Releases](https://github.com/qubertuwu/shlyuz/releases)**. External `sing-box` and `usque` binaries are fetched automatically by `./install.sh` or via `scripts/fetch-binaries.sh`.

<details open>
<summary><strong>Arch Linux / CachyOS / Manjaro / EndeavourOS (.pkg.tar.zst)</strong></summary>

```bash
# Install prebuilt package from Releases
sudo pacman -U shlyuz-1.0.0-1-x86_64.pkg.tar.zst

# Fetch native sing-box & usque binaries (once)
sudo /usr/lib/shlyuz/scripts/fetch-binaries.sh /usr/lib/shlyuz/warp/bin
```

Or build locally with `makepkg`:

```bash
git clone https://github.com/qubertuwu/shlyuz.git
cd shlyuz/packaging/arch
makepkg -si
```

</details>

<details>
<summary><strong>Debian / Ubuntu / Linux Mint / Pop!_OS (.deb)</strong></summary>

```bash
sudo apt update
sudo apt install ./shlyuz_1.0.0_amd64.deb
sudo /usr/lib/shlyuz/scripts/fetch-binaries.sh /usr/lib/shlyuz/warp/bin
```

</details>

<details>
<summary><strong>Fedora / RHEL / openSUSE (.rpm)</strong></summary>

```bash
# Fedora / RHEL / AlmaLinux
sudo dnf install ./shlyuz-1.0.0-1.*.rpm

# openSUSE
sudo zypper install ./shlyuz-1.0.0-1.*.rpm

sudo /usr/lib/shlyuz/scripts/fetch-binaries.sh /usr/lib/shlyuz/warp/bin
```

</details>

<details>
<summary><strong>Any Linux Distribution — Universal Tarball (.tar.gz + install.sh)</strong></summary>

Works on NixOS, Void, Gentoo, Alpine, or any user-space install without `sudo`:

```bash
git clone https://github.com/qubertuwu/shlyuz.git
cd shlyuz
./install.sh
```

Or from the release tarball:

```bash
tar -xzf shlyuz-1.0.0-linux-x86_64.tar.gz
cd shlyuz-1.0.0
./install.sh
```

Installs into `~/.local/share/shlyuz`, symlinks `shlyuz`, `opencode-warp`, and `stop-opencode-warp` into `~/.local/bin/`, creates a desktop entry, and downloads `sing-box` and `usque`.

</details>

<details>
<summary><strong>Windows 10 / 11 x64 (.exe & portable .zip)</strong></summary>

- **Standalone Executable**: download `shlyuz-windows-x64.exe` from [Releases](https://github.com/qubertuwu/shlyuz/releases) — bundles Python and a native WebView2 window with no external setup.
- **Portable Archive**: extract `shlyuz-1.0.0-windows-x64-portable.zip` and run `shlyuz.exe` (requires Python 3.10+ on `PATH`).
- Place `sing-box.exe` and `usque.exe` in `warp\bin\` next to the executable.

</details>

<details>
<summary><strong>Build From Source (Development)</strong></summary>

```bash
git clone https://github.com/qubertuwu/shlyuz.git
cd shlyuz

# Build React frontend
cd app/ui && npm ci && npm run build && cd ../..

# Fetch sing-box & usque binaries
./scripts/fetch-binaries.sh

# Launch GUI (or --demo for network-free UI preview)
./shlyuz.sh
./shlyuz.sh --demo
```

</details>

---

## Usage

### Desktop Console (`shlyuz`)

```bash
shlyuz                  # launch native desktop window
shlyuz --demo           # safe preview mode with sample telemetry (no network changes)
shlyuz --browser        # open UI in default web browser
shlyuz --port 18080     # bind fixed local port on 127.0.0.1
sudo -E shlyuz --tun    # launch with kernel TUN isolation (Linux)
```

### CLI Controller (`opencode-warp`)

```bash
opencode-warp                            # auto mode (WARP -> VLESS), zero-root
opencode-warp --mode vless               # use VLESS/Reality profiles directly
opencode-warp --mode warp                # Cloudflare WARP only
opencode-warp --mode vless --check-only  # verify tunnel + quota once and exit
opencode-warp --skip-quota --no-app      # bring up tunnel and verify exit IP only
sudo -E ~/.local/bin/opencode-warp --tun # kernel TUN process isolation
stop-opencode-warp                       # cleanly terminate all Shlyuz child processes
```

#### CLI Flags (`opencode-warp`)

| Flag | Default | Description |
|---|---|---|
| `--mode {auto,warp,vless}` | `auto` | Select routing backend |
| `--tun` / `--no-tun` | `--no-tun` | Enable `sb-ocwarp` TUN (`root`) or local `:10808` proxy |
| `--no-app` | off | Do not launch OpenCode Desktop after connecting |
| `--check-only` | off | Verify tunnel and quota once, then clean up and exit |
| `--skip-quota` | off | Skip `opencode-cli` quota probe (verify exit IP only) |
| `--max-tries N` | `15` | Maximum rotation attempts per pass |

### Keyboard Shortcuts (EN & RU Layouts)

The GUI binds physical keys via `KeyboardEvent.code`, and the CLI maps both English and Russian keystrokes identically:

| Key (EN / RU) | Action |
|---|---|
| `R` / `К` | Start tunnel or rotate exit IP / VLESS node |
| `C` / `С` | Probe `opencode-cli` quota on current exit |
| `X` / `Ч` | Rotate IP, clear `free-limit` flag, and restart OpenCode |
| `I` / `Ш` | Print active exit IP, country, `colo`, and backend mode (CLI) |
| `M` / `Ь` | Cycle backend mode (`Auto → WARP → VLESS`) |
| `U` / `Г` | Refresh foreign WARP hops (`hops.txt`) or sweep VLESS nodes |
| `Q` / `Й` | Stop Shlyuz components and quit |

---

## Configuration

| File / Setting | Location | Purpose |
|---|---|---|
| **WARP Hops** | `warp/configs/hops.txt` | Foreign HTTP/SOCKS5 hops (`http://ip:port`, `socks5://ip:port`). Refreshed via `warp/scripts/refresh_hops.py`. |
| **Console Settings** | `warp/configs/shlyuz-settings.json` | Persists `max_tries`, `auto_launch_app`, and `excluded_countries`. |
| **TUN Template** | `warp/sing-box.json` | Reference Linux `sing-box` TUN routing configuration. |
| **Local Proxy** | `127.0.0.1:10808` | Mixed HTTP/SOCKS5 inbound for OpenCode. |
| **Clash API** | `127.0.0.1:9091` | Internal `sing-box` controller for instant outbound switching and delay probes. |
| **PID Registry** | `warp/logs/pids.json` | Tracks child process IDs (`sing-box`, `usque`, `warp_relay`). |
| **Logs** | `warp/logs/{rotator,sing-box,usque,warp-relay}.log` | Per-component log streams. |
| **Excluded Regions** | `RU, BY, CN, IR, SY` | Automatic filtering by ISO country code and profile label. |
| **VLESS Profile Store** | Local client SQLite profile DB (`read-only`) | Extracts compatible VLESS / Reality / TLS / WS / gRPC profiles without writing to the database. |

---

## Local API

`app/server.py` binds exclusively to `127.0.0.1` and requires `Authorization: Bearer <token>` (or `?token=<token>` for `EventSource` SSE):

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/state` | Active mode, state machine status, `ExitInfo`, quota status, paths, and settings |
| `GET` | `/api/nodes` | Sanitized VLESS node list, latencies, and live status |
| `GET` | `/api/hops` | Parsed WARP hops from `hops.txt` with active marker |
| `GET` | `/api/logs?stream=...` | Tail of selected log stream (`rotator`, `sing-box`, `usque`, `warp-relay`) |
| `GET` | `/api/events` | **Server-Sent Events** stream (`state`, `log`, 15s keepalive ping) |
| `POST` | `/api/rotate` | Start tunnel, rotate exit, or switch to a specific node (`{"nodeTag": "..."}`) |
| `POST` | `/api/check` | Run live quota probe via `opencode-cli` |
| `POST` | `/api/restart` | Rotate exit, clear `free-limit`, and restart OpenCode Desktop |
| `POST` | `/api/mode` | Switch mode (`{"mode": "auto|warp|vless"}`) or TUN (`{"tun": true|false}`) |
| `POST` | `/api/refresh` | Refresh `hops.txt` or sweep VLESS nodes (`{"target": "auto|hops|nodes"}`) |
| `POST` | `/api/clear-limit` | Remove `state.free-limit` from `drafts.sqlite` |
| `POST` | `/api/settings` | Update `max_tries`, `auto_launch_app`, and `excluded_countries` |
| `POST` | `/api/stop` | Stop Shlyuz child processes without touching external VPNs |

---

## Repository Structure

```text
shlyuz/
├── shlyuz.sh                      # GUI launcher (Linux)
├── opencode-warp.sh               # CLI rotator launcher
├── stop-warp.sh                   # Safe PID-based shutdown script
├── install.sh                     # Universal installer for all Linux distros
├── app/
│   ├── server.py                  # Local HTTP + SSE bridge (Python stdlib)
│   ├── window.py                  # Native window host (GTK3/WebKit2 & WebView2)
│   ├── icon.svg                   # Vector application icon
│   └── ui/                        # Frontend: Vite + React 19 + Tailwind v4 + Geist
├── warp/
│   ├── run.py                     # Core rotator, ProcessManager, and quota probe
│   ├── sing-box.json              # TUN routing template
│   ├── configs/hops.txt           # Foreign WARP transport hops
│   └── scripts/                   # VLESS profile extractor, hop scanner, relays
├── scripts/
│   └── fetch-binaries.sh          # Official sing-box & usque binary fetcher
├── packaging/
│   ├── arch/PKGBUILD              # Arch / CachyOS / Manjaro package
│   ├── deb/build-deb.sh           # Debian / Ubuntu .deb builder
│   ├── rpm/shlyuz.spec            # Fedora / openSUSE .rpm spec
│   ├── windows/shlyuz_launcher.c  # Native Win64 launcher (.exe) source
│   └── build-all.sh               # Unified local package build script
├── .github/workflows/release.yml  # CI/CD: automated Linux packages & Windows .exe
├── docs/
│   ├── ARCHITECTURE.md            # Detailed architecture (RU)
│   ├── ARCHITECTURE.en.md         # Detailed architecture (EN)
│   └── assets/                    # SVG banners, screenshots, and social-preview.png
├── CHANGELOG.md
├── CONTRIBUTING.md
├── SECURITY.md
├── NOTICE
└── LICENSE
```

---

## Building Packages & Release CI

Build Linux packages (`.tar.gz`, `.deb`, `.pkg.tar.zst`) and the Win64 launcher (`.exe`, portable `.zip`) locally:

```bash
cd app/ui && npm ci && npm run build && cd ../..
./packaging/build-all.sh 1.0.0
```

Pushing a `v*` Git tag triggers [`.github/workflows/release.yml`](.github/workflows/release.yml), which automatically builds the React UI, `.deb`, `.rpm`, `.tar.gz`, and the standalone single-file `shlyuz-windows-x64.exe` (PyInstaller + WebView2), attaching all artifacts to the GitHub Release.

---

## Troubleshooting & FAQ

| Symptom | Cause & Fix |
|---|---|
| **`Port 10808 / 9091 already in use`** | Another local proxy or stale instance holds the port. Run `stop-opencode-warp` and verify with `ss -tulpn \| grep -E '10808\|9091'`. |
| **Linux opens web browser instead of native window** | `python-gobject` or `webkit2gtk-4.1` is missing. Install your distro package (`webkit2gtk-4.1` on Arch, `gir1.2-webkit2-4.1` on Debian/Ubuntu, `webkit2gtk4.1` on Fedora). |
| **WARP tunnel times out repeatedly** | Public hops in `warp/configs/hops.txt` went stale. Press `U` ("Refresh hops") or run `python3 warp/scripts/refresh_hops.py`. |
| **Few live nodes in VLESS mode** | `xhttp` transport profiles are skipped (`sing-box` unsupported) and excluded countries are filtered out automatically. Press `U` to re-run the parallel sweep. |
| **TUN toggle asks for root privileges** | Creating `sb-ocwarp` requires kernel network capabilities. Launch via `pkexec` or `sudo -E ~/.local/bin/opencode-warp --tun`. |
| **OpenCode still displays the free-limit banner** | Press `X` ("Rotate and restart") to rotate egress, clear `state.free-limit` in `drafts.sqlite`, and relaunch OpenCode Desktop. |

---

## Security & Legal Disclaimer

- **Privacy**: Shlyuz collects zero telemetry and sends no data to third-party analytics. The local API listens exclusively on `127.0.0.1` behind a per-session Bearer token.
- **Terms of Service**: rotating egress IP addresses to bypass free-tier limits may violate third-party Terms of Service. Use at your own discretion and risk.
- **Security Policy**: threat model and vulnerability disclosure instructions are documented in [SECURITY.md](SECURITY.md).

---

## License & Copyright

- **License**: **MIT** — see [LICENSE](LICENSE). Copyright © 2026 **qubertuwu**.
- **Third-Party Notices**: copyright attributions for `sing-box` (GPL-3.0 external binary), `usque` (MIT), `Geist` fonts (OFL-1.1), React, Tailwind CSS, Motion, and Phosphor Icons, plus trademark disclaimers for Cloudflare and OpenCode, are listed in [NOTICE](NOTICE).
- **Contributing**: [CONTRIBUTING.md](CONTRIBUTING.md) · **Changelog**: [CHANGELOG.md](CHANGELOG.md).

---

<div align="center">

**[Releases](https://github.com/qubertuwu/shlyuz/releases)** · **[Issues](https://github.com/qubertuwu/shlyuz/issues)** · **[Architecture](docs/ARCHITECTURE.en.md)** · **[Security](SECURITY.md)** · **[Русский README](README.md)**

<sub>MIT License · Linux + Windows · <a href="https://github.com/qubertuwu">qubertuwu</a></sub>

</div>
