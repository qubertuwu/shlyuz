# Shluz Architecture

<p align="center">
  <img src="assets/architecture-en.svg" alt="Shluz Architecture" width="100%" />
</p>

## 1. Four-Layer Overview

**Shluz** follows strict separation of concerns with zero Electron overhead:

| Layer | Files | Responsibility |
|---|---|---|
| **1. Desktop Shell & UI** | `app/window.py`, `app/ui/dist/` | Frameless native window (Linux: `GTK3 + WebKit2 4.1`, `AyatanaAppIndicator3` system tray; Windows 64/32-bit: `WebView2` / `pywebview`). Frontend built with React 19 + Tailwind CSS v4 + bundled **Inter** & **JetBrains Mono** fonts + Motion. |
| **2. Local API Bridge** | `app/server.py` | Multi-threaded Python stdlib `ThreadingHTTPServer` bound strictly to `127.0.0.1` on an ephemeral port. Issues a per-session Bearer token (`secrets.token_urlsafe(24)`) injected via `<meta name="shluz-token">`. |
| **3. Rotator & Subscriptions** | `warp/run.py`, `warp/scripts/subscriptions.py`, `warp/scripts/health_check.py`, `warp/scripts/profile_store.py`, `warp/scripts/paths.py` | Manages child process lifecycle (`ProcessManager`), persists settings, subscriptions, and health cache in user-writable XDG paths (`SHLUZ_DATA_DIR` / `XDG_DATA_HOME` / `XDG_CONFIG_HOME`), runs parallel node checks, and probes `opencode-cli` quota. |
| **4. Tunnel Engines** | `warp/bin/sing-box`, `warp/bin/usque`, `warp/scripts/warp_relay.py`, `warp/scripts/api_relay.py` | Independent external binaries (`sing-box` for mixed proxy `:10808`, local **Core API** `:9091`, and optional `TUN`; `usque` for Cloudflare WARP MASQUE over foreign hops). |

## 2. Writable State & Security

- **User-Writable XDG Paths**: all mutable data (settings, subscriptions, health cache, runtime logs, PID tracking, generated configs) is stored under `$SHLUZ_DATA_DIR` (defaulting to `$XDG_DATA_HOME/shluz` / `~/.local/share/shluz` and `$XDG_CONFIG_HOME/shluz`), allowing system-wide read-only installation in `/usr/lib/shluz`.
- **Loopback-Only Authenticated API**: every `/api/*` endpoint requires `Authorization: Bearer <token>` (or `?token=` for SSE `/api/events`).
- **Scoped Process Management**: `ProcessManager` tracks and terminates only Shluz-spawned child PIDs, leaving all other system VPNs and network services untouched.
- **Zero-Root Default**: Proxy mode isolates only OpenCode processes via `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, and `--proxy-server`.

## 3. Subscriptions & Node Health Checks

1. **Multi-Format Ingestion (`warp/scripts/subscriptions.py`)**: fetches remote HTTP/HTTPS URLs or imports raw text in Base64 (including unpadded URL-safe), URI lists (`vless://`, `trojan://`, `ss://`, `hy2://`), YAML, and JSON formats.
2. **Deduplication & Geo Filtering**: deduplicates endpoints across sources, tags nodes by ISO country, and honors `excluded_countries` during auto-selection.
3. **Parallel Health Checking (`warp/scripts/health_check.py`)**: checks reachability and latency (ms) concurrently, persists results across restarts, and broadcasts live updates via SSE (`nodes` and `subscriptions` events).
4. **Core API (`127.0.0.1:9091`)**: drives instant outbound switching and real-time session traffic telemetry (`/api/metrics`).

## 4. Traffic Path & Rotation Lifecycle

<p align="center">
  <img src="assets/traffic-flow-en.svg" alt="Shluz Traffic Flow" width="100%" />
</p>

<p align="center">
  <img src="assets/rotation-cycle-en.svg" alt="Shluz Rotation Lifecycle" width="100%" />
</p>

## 5. REST API & SSE Surface

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/state` | Current tunnel status, mode, quota, ports (`proxy_port`, `core_api_port`), settings, and paths |
| `GET` | `/api/metrics` | Download/upload throughput, ping latency, session totals, and sparkline history |
| `GET` | `/api/nodes` | Combined subscription and local nodes with health status and favorite flags |
| `GET` | `/api/subscriptions` | Configured subscriptions, live counts, error status, and traffic quotas |
| `POST` | `/api/subscriptions` | Add subscription by URL or raw payload (`raw_content`) |
| `PATCH` / `DELETE` | `/api/subscriptions/<id>` | Toggle enabled state, rename, or remove a subscription |
| `POST` | `/api/subscriptions/<id>/refresh` | Refresh a subscription (`/refresh-all` for all) |
| `POST` | `/api/nodes/check` | Concurrent health check across all nodes, a subscription, or selected tags |
| `POST` | `/api/nodes/connect-fastest` | Connect to the lowest-latency healthy node respecting excluded countries |
| `POST` | `/api/nodes/<tag>/favorite` | Pin or unpin a node as favorite |
| `GET` / `POST` | `/api/backup/export` · `/api/backup/import` | Export or restore settings, subscriptions, and favorites as JSON |
| `POST` | `/api/rotate` · `/api/check` · `/api/mode` · `/api/stop` | Trigger rotation, quota check, mode/TUN switching, or disconnect |
| `GET` | `/api/events` | Server-Sent Events stream (`state`, `metrics`, `log`, `nodes`, `subscriptions`) |
