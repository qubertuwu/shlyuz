# Changelog

All notable changes to **Шлюз (Shlyuz)** are documented in this file.

## [1.0.0] — 2026-12-13

### Added
- **Desktop GUI (`app/window.py`, `app/ui/`)**: native `GTK3 + WebKit2 4.1` window on Linux and `WebView2` / `Edge --app` on Windows; five views (Console, VLESS Nodes, WARP Hops, Logs, Settings), split-flap exit IP transition, vector route topology, and layout-independent EN/RU keyboard shortcuts.
- **Local HTTP + SSE Bridge (`app/server.py`)**: stdlib `ThreadingHTTPServer` on `127.0.0.1` with per-session Bearer authentication and real-time Server-Sent Events.
- **Dual-Backend Tunnel Controller (`warp/run.py`)**: Cloudflare WARP (`usque` v4.2 + foreign hops `hops.txt`) and `sing-box` VLESS/Reality with parallel Clash API delay sweeping, `Auto` fallback, real `opencode-cli` quota probes, and `drafts.sqlite` `free-limit` reset.
- **Zero-Root Proxy & Optional TUN**: default `127.0.0.1:10808` mixed proxy plus optional Linux `sb-ocwarp` TUN process isolation preserving desktop session environment and file ownership.
- **Cross-Platform Packaging & CI**: `.pkg.tar.zst` (Arch/CachyOS), `.deb` (Debian/Ubuntu), `.rpm` (Fedora/openSUSE), universal `.tar.gz` + `install.sh`, standalone `shlyuz-windows-x64.exe`, and portable Windows `.zip`.
