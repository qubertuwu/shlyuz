# Changelog

All notable changes to **Shluz** are documented in this file.

## [2.0.0] — 2026-12-13

### Changed & Added
- **Renamed to `Shluz`**: unified desktop command (`shluz`), application ID (`StartupWMClass=shluz`), icon set (`hicolor` SVG + 256px PNG), and package naming (`shluz`).
- **Full Native Desktop Integration (`app/window.py`)**:
  - Custom frameless CSD titlebar on Linux (`GTK3 + WebKit2 4.1`) with native drag, minimize, maximize, hide-to-tray, and close controls via JS→GTK message bridge.
  - Native system tray icon (`AyatanaAppIndicator3`) for Waybar/Hyprland/KDE/GNOME with live status readout, quick IP rotation, quota probe, OpenCode launcher, and minimize-to-tray on close.
  - Single-instance Unix socket wakeup (re-launching `shluz` brings the existing tray/window to front).
  - Native desktop notifications (`notify-send`) and XDG autostart toggle (`~/.config/autostart/shluz.desktop`).
- **Monochrome VPN Client UI Redesign (`app/ui/`)**:
  - Linear/Raycast-inspired monochrome graphite palette (`#0A0A0C` canvas, `#131317` cards, `#F4F4F6` crisp white/silver accent).
  - Large tactile Power Orb hero button, live real-time Clash API traffic & latency sparkline graph (`/api/metrics` + SSE `metrics`), 2×2 quick-switch live nodes grid, labeled desktop sidebar with one-click **Open OpenCode** dock button, and full desktop integration controls in Settings.

## [1.0.0] — 2026-12-13

### Added
- Initial cross-platform release with Cloudflare WARP (`usque`) + `sing-box` VLESS/Reality dual-backend rotator, local HTTP+SSE bridge, and Linux/Windows packaging.
