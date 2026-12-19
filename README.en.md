<div align="center">

<a href="README.en.md"><img src="docs/assets/hero-en.svg" alt="Shluz — Native Desktop VPN & Subscription Controller for OpenCode" width="100%" /></a>

<br/>

[![Release](https://img.shields.io/badge/Release-v2.2.0-F4F4F6?style=for-the-badge&labelColor=0A0A0C)](CHANGELOG.md)
[![Linux](https://img.shields.io/badge/Linux-64%2F32--bit%20All%20Distros-131317?style=for-the-badge&logo=linux&logoColor=F4F4F6&labelColor=0A0A0C)](#installation)
[![Windows](https://img.shields.io/badge/Windows-x64%20%26%20x86%2032--bit-131317?style=for-the-badge&logo=windows&logoColor=F4F4F6&labelColor=0A0A0C)](#windows-10--11-64-bit--32-bit)
[![License](https://img.shields.io/badge/License-MIT-131317?style=for-the-badge&labelColor=0A0A0C)](LICENSE)

[Русский](README.md) · **English** · [Architecture](docs/ARCHITECTURE.en.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

</div>

---

**Shluz** is a native cross-platform desktop VPN controller and subscription manager for **OpenCode** (Desktop & CLI). It orchestrates **Cloudflare WARP (IPv6 /64 via `usque`)** and **VLESS / Reality / Trojan / Shadowsocks (`sing-box`)**, provides full subscription management with concurrent node health checks, verifies `opencode-cli` quota, and isolates OpenCode traffic without touching other applications or system VPNs.

---

## Key Features

- **Native Desktop App (Zero Electron)**:
  - **Linux**: frameless CSD window (`GTK3 + WebKit2 4.1`), native system tray (`AyatanaAppIndicator3`), minimize-to-tray on close, desktop notifications (`notify-send`), XDG autostart (`~/.config/autostart/shluz.desktop`), and single-instance wakeup.
  - **Windows (64-bit & 32-bit)**: native `.exe` launchers (`x64` and `x86`) and `WebView2` desktop shell.
- **Subscriptions & Node Health Checks**:
  - Import subscriptions via remote URL or raw text (`Base64`, URI lists `vless://` / `trojan://` / `ss://` / `hy2://`, `YAML`, `JSON`) through the UI or `POST /api/subscriptions`.
  - Enable/disable, refresh individual or all subscriptions, view traffic quotas, and delete with atomic persistence across restarts.
  - Concurrent **node health checks** (`POST /api/nodes/check`) measuring latency (`ms`) and live status (`Живой`, `Таймаут`, `Офлайн`).
  - **WARP hop diagnostics & full refresh**: end-to-end chain probe (`POST /api/hops/check`) and hop list refresh with progress (`POST /api/hops/refresh-all`), scheduled auto-refresh, burned-exit memory (6 h), and automatic rotation on tunnel failure.
  - **Large subscriptions**: configurable node limit (`max_nodes`, default 2500), 15-second combined list cache, and paginated node table rendering.
- **Daily-Use Productivity**:
  - **Favorites** (`/api/nodes/<tag>/favorite`) pinned to the top of Quick Switch on the Overview tab.
  - **Connect Fastest Node** (`/api/nodes/connect-fastest`) — one-click lowest-latency routing respecting excluded ISO countries.
  - **Auto-connect on launch** and **auto-reset `free-limit`** flag in the local OpenCode database.
  - **Backup export & import** (`/api/backup/export`, `/api/backup/import`) of settings, subscriptions, and favorites in JSON.
  - One-click `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` shell copy, interactive excluded-country editor, search, and sorting.
- **Monochrome Graphite Design**:
  - Bundled **Inter** and **JetBrains Mono** fonts (full Cyrillic + Latin `.woff2`, zero external CDN), custom dark graphite dropdown menus, smooth transitions, and `prefers-reduced-motion` support.
  - Real-time traffic & latency sparkline graph powered by the local **Core API** (`127.0.0.1:9091`) and SSE `/api/events`.
  - Layout-independent physical hotkeys (`KeyboardEvent.code`): `R` connect/rotate, `C` quota probe, `X` restart, `M` switch mode, `U` check/refresh, `Q` disconnect.

---

## Screenshots

<table>
  <tr>
    <td width="50%">
      <strong>Overview & Live Telemetry</strong><br/>
      <img src="docs/assets/screenshots/desk.png" alt="Shluz Overview Tab" width="100%" />
    </td>
    <td width="50%">
      <strong>Servers, Subscriptions & Health Checks</strong><br/>
      <img src="docs/assets/screenshots/nodes.png" alt="Shluz Servers & Subscriptions Tab" width="100%" />
    </td>
  </tr>
  <tr>
    <td width="50%">
      <strong>WARP Hops</strong><br/>
      <img src="docs/assets/screenshots/hops.png" alt="Shluz WARP Hops Tab" width="100%" />
    </td>
    <td width="50%">
      <strong>Diagnostics Logs</strong><br/>
      <img src="docs/assets/screenshots/logs.png" alt="Shluz Logs Tab" width="100%" />
    </td>
  </tr>
  <tr>
    <td colspan="2">
      <strong>Settings, Backups & Environment Paths</strong><br/>
      <img src="docs/assets/screenshots/settings.png" alt="Shluz Settings Tab" width="100%" />
    </td>
  </tr>
</table>

---

## Architecture & Routing

<p align="center">
  <img src="docs/assets/architecture-en.svg" alt="Shluz Architecture" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/traffic-flow-en.svg" alt="Shluz Traffic Flow" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/modes-en.svg" alt="Proxy and TUN Isolation Modes" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/rotation-cycle-en.svg" alt="Health Check & Automatic Rotation Lifecycle" width="100%" />
</p>

Full technical documentation covering architecture, security, and REST/SSE API endpoints is available in [docs/ARCHITECTURE.en.md](docs/ARCHITECTURE.en.md).

---

## Installation

<p align="center">
  <img src="docs/assets/platforms-en.svg" alt="Supported Linux & Windows 64/32-bit Platforms" width="100%" />
</p>

All Linux packages are architecture-independent (`all` / `any` / `noarch`) and run on **64-bit (`x86_64`, `arm64`) and 32-bit (`i686`/`i386`, `armv7`)** CPUs. `scripts/fetch-binaries.sh` automatically fetches official `sing-box` and `usque` binaries matching your host architecture.

### Arch Linux / CachyOS / Manjaro (64-bit & 32-bit)

```bash
sudo pacman -U shluz-2.2.0-1-any.pkg.tar.zst
shluz
```

### Debian / Ubuntu / Linux Mint / Pop!_OS (`amd64`, `i386`, `arm64`, `armhf`)

```bash
sudo apt install ./shluz_2.2.0_all.deb
shluz
```

### Fedora / RHEL / openSUSE / AlmaLinux (`noarch`)

```bash
sudo dnf install ./shluz-2.2.0-1.noarch.rpm
shluz
```

### Any Linux Distribution (`.tar.gz` — 64-bit & 32-bit)

```bash
tar -xzf shluz-2.2.0-linux-universal.tar.gz
cd shluz-2.2.0
./install.sh
shluz
```

### Windows 10 / 11 (64-bit & 32-bit)

- **64-bit (`x64`)**: download `Shluz-windows-x64.exe` (standalone) or `shluz-2.2.0-windows-x64-portable.zip` (extract and run `Shluz.exe`).
- **32-bit (`x86`)**: download `Shluz-windows-x86.exe` (standalone 32-bit) or `shluz-2.2.0-windows-x86-portable.zip` (extract and run `Shluz.exe`).

---

## State Storage & Environment Variables

All user-writable state is kept outside read-only system directories following the XDG Base Directory Specification:

- **`$SHLUZ_DATA_DIR`** — overrides the base writable data directory (settings, subscriptions, health cache, logs, runtime configs).
- By default on Linux, state lives in **`$XDG_DATA_HOME/shluz`** (`~/.local/share/shluz`) and **`$XDG_CONFIG_HOME/shluz`** (`~/.config/shluz`).
- The local HTTP+SSE bridge binds strictly to `127.0.0.1` and enforces a per-session Bearer token.
- The local **Core API** (`127.0.0.1:9091`) and mixed proxy (`127.0.0.1:10808`) are bound exclusively to loopback.

---

## Build from Source & Verification

```bash
# 1. Build UI (Inter + JetBrains Mono, React 19, Tailwind v4)
cd app/ui && npm ci && npm run build && cd ../..

# 2. Fetch sing-box & usque binaries for host CPU (x86_64 / i686 / arm64 / armv7)
./scripts/fetch-binaries.sh

# 3. Launch safe demo mode (no network modifications)
python3 app/window.py --demo

# 4. Run full unit & E2E test suite (Chromium + real Linux GTK3/WebKit2)
python3 -m unittest discover -s tests -p "test_*.py" -v

# 5. Build Linux & Windows packages (64-bit & 32-bit)
./packaging/build-all.sh 2.2.0
```

---

## License & Attribution

**Shluz** source code is licensed under the [MIT License](LICENSE).  
Third-party notices and trademarks (`sing-box`, `usque`, `Inter`, and `JetBrains Mono`) are documented in [NOTICE](NOTICE).  
See [SECURITY.md](SECURITY.md) for security reporting and [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines.
