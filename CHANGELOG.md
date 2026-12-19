# Changelog

All notable changes to **Shluz** are documented in this file.

## [2.2.0] — 2026-12-19

### Added
- **WARP hop diagnostics & maintenance**:
  - End-to-end hop availability check through the local proxy (`POST /api/hops/check`) and full hop refresh with SSE progress (`POST /api/hops/refresh-all`); UI buttons «Проверить доступность» and «Полное обновление WARP».
  - Background watchers: scheduled hop refresh (`auto_refresh_hops`, `hop_refresh_minutes`, default every 180 min; data older than 6 h triggers refresh) and tunnel health probe every 45 s with automatic rotation after 3 failures (minimum 600 s between rotations).
  - Periodic proactive quota recheck (`quota_recheck_minutes`) with dead-exit marking and rotation.
- **Burned-exit memory**: exits that spent their free allowance or were abuse-blocked are persisted to `dead-exits.json` for 6 h and skipped by rotation; latency after rotation is measured via `measure_rtt_ms()`.
- **Large subscriptions**: `max_nodes` setting (default 2500, range 100–20000), 15-second combined entries cache, and paginated node table (+200 rows per click) in the UI.

### Changed
- `test_quota` now tries three probe targets with an 8 s default timeout, re-discovers the OpenCode CLI, and reports `unknown` on probe timeout/nonzero exit instead of treating the tunnel as broken; rotators accept `unknown` as success and auto mode falls back to WARP rescue after VLESS failure.
- Hop discovery only chains through the local proxy when the tunnel is alive; otherwise proxy environment variables are stripped. With a pre-proxy, discovery falls back to direct probing if too few hops pass.
- UI hop-check errors are always shown in the result panel.

### Fixed
- `POST /api/settings` now validates and applies `max_nodes`, `auto_refresh_hops`, `hop_refresh_minutes`, and `quota_recheck_minutes`, invalidating the node cache when `max_nodes` changes.

## [2.1.2] — 2026-12-14

### Added & Changed
- Fast live-only VLESS rotation, quick Auto fallback, and click the Power Orb to cancel an in-flight operation.

## [2.1.1] — 2026-12-14

### Fixed
- Fixed WARP relay port conflict on rotation, local DB discovery, and proxy-mode `auto_detect_interface`.

## [2.1.0] — 2026-12-13

### Added
- **Subscriptions & Node Health Checks**:
  - Full subscription management via REST API (`/api/subscriptions`) and the **Servers** tab: add by URL or raw text import (Base64, URI lists `vless://` / `trojan://` / `ss://`, YAML, JSON), enable/disable, refresh individually or all at once, and delete with atomic persistence in `SHLUZ_DATA_DIR` / `XDG_DATA_HOME`.
  - Concurrent node health checker (`/api/nodes/check`) with live per-node latency indicators and status badges (`Живой`, `Таймаут`, `Офлайн`, `Проверка...`).
- **Daily-Use Features**:
  - **Favorites** (`/api/nodes/:tag/favorite`) pinned to the top of Quick Switch and filterable in the Servers view.
  - **Connect Fastest Node** (`/api/nodes/connect-fastest`) with excluded-country filtering.
  - **Backup Export & Import** (`/api/backup/export`, `/api/backup/import`) for settings, subscriptions, and favorites.
  - **Auto-connect on launch**, **auto-reset `free-limit`**, interactive excluded-country ISO editor, and one-click `HTTP_PROXY` copy.
- **64-bit & 32-bit Packaging**:
  - Architecture-independent Linux packages (`.deb` `all`, `.pkg.tar.zst` `any`, `.rpm` `noarch`, `.tar.gz`) plus native **Windows 64-bit (`x64`) and 32-bit (`x86`)** launchers and portable archives, with 32-bit (`386` / `i686`) engine binary support in `scripts/fetch-binaries.sh`.

### Fixed & Changed
- **Typography & Transitions**: switched bundled fonts to **Inter** + **JetBrains Mono** (full local Cyrillic & Latin `.woff2`, zero external CDN), added smooth tab transitions and micro-interactions respecting `prefers-reduced-motion`.
- **UI & WebKit2GTK Fixes**:
  - Fixed collapsed spaces in Cyrillic idle status text (`SplitFlapIP`).
  - Replaced native `<select>` controls with accessible dark graphite custom dropdowns (`GraphiteDropdown`) so Linux GTK3/WebKit2 never renders white boxes.
  - Fixed Tailwind v4 light row dividers (`divide-graphite` `#23232A`), localized all titlebar/overview status strings, and standardized the neutral **Core API** (`API ядра`) label.
- **Documentation & Banners**: redesigned all 13 SVG banners and social preview into the monochrome graphite palette (`#0A0A0C`) with a brand-new desktop console hero composition and refreshed screenshots.

## [2.0.0] — 2026-12-13

### Changed & Added
- **Unified `Shluz` desktop identity**: command (`shluz`), application ID (`StartupWMClass=shluz`), monochrome icons (`hicolor` SVG + 256px PNG), and package naming.
- **Full Native Desktop Integration (`app/window.py`)**:
  - Custom frameless CSD titlebar on Linux (`GTK3 + WebKit2 4.1`) with native drag, minimize, maximize, hide-to-tray, and close controls via JS-to-GTK message bridge.
  - Native system tray icon (`AyatanaAppIndicator3`) for Waybar/Hyprland/KDE/GNOME with live status readout, quick IP rotation, quota probe, OpenCode launcher, and minimize-to-tray on close.
  - Single-instance Unix socket wakeup and XDG autostart toggle (`~/.config/autostart/shluz.desktop`).
- **Monochrome Graphite UI (`app/ui/`)**: Power Orb hero control, real-time Core API traffic & latency sparkline (`/api/metrics` + SSE `metrics`), and labeled desktop sidebar.

## [1.0.0] — 2026-12-13

### Added
- Initial cross-platform release with Cloudflare WARP (`usque`) + `sing-box` VLESS/Reality dual-backend rotator, local HTTP+SSE bridge, and Linux/Windows packaging.
