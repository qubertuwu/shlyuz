<p align="right">
  <a href="ARCHITECTURE.md">Русский</a> · <strong>English</strong> · <a href="../README.en.md">README</a>
</p>

# Shlyuz Architecture

<p align="center">
  <img src="assets/architecture-en.svg" width="100%" alt="Shlyuz 4-layer architecture" />
</p>

## 1. Modules & Responsibilities

| Module | Role | Key Mechanisms |
|---|---|---|
| `app/window.py` | Native desktop host | `PyGObject` (`Gtk 3 + WebKit2 4.1`, `1120×720`, min `900×600`) on Linux; `pywebview` (WebView2) or `Edge --app` on Windows. Guarantees `action_stop()` on window close. |
| `app/server.py` | Local HTTP + SSE bridge | Python stdlib `ThreadingHTTPServer` on `127.0.0.1:0` (ephemeral port). Per-session `secrets.token_urlsafe(24)` injected into `index.html`, serialized mutations via `_op_lock`. |
| `app/ui/` | Frontend interface | React 19, TypeScript, Tailwind CSS v4, `motion`, `@phosphor-icons/react`, bundled `Geist` & `Geist Mono`. Zero runtime CDN dependencies. |
| `warp/run.py` | Tunnel controller | `Rotator` and `ProcessManager`, dynamic `sing-box` config generation, live `test_quota()`, and `drafts.sqlite` `state.free-limit` clearing. |
| `warp/scripts/` | Helper utilities | Read-only VLESS/Reality profile extractor, foreign WARP hop scanner (`refresh_hops.py`), and local relays (`warp_relay.py`, `api_relay.py`). |

---

## 2. State Machine

```text
idle ──(rotate / start)──▶ connecting ──(proxy/TUN up)──▶ rotating (1..max_tries)
  ▲                                                             │
  │                                               ┌─────────────┴─────────────┐
  │                                               ▼                           ▼
(stop)                                       connected                 quota-exhausted
  │                                               │                           │
  └─────────────────────(error / stop)────────────┴───────(check / 429)───────┘
```

- **`idle`**: all child processes stopped; local ports `10808` and `9091` released.
- **`connecting`**: starting `sing-box` (plus `usque` and `warp_relay` in WARP mode) and waiting for local TCP readiness.
- **`rotating`**: iterating through candidates while streaming `attempt.current / attempt.max` over SSE.
- **`connected`**: egress IP verified outside excluded countries and confirmed with a real `200 OK` quota probe.
- **`quota-exhausted`**: `opencode-cli` reported a limit (`429 / free-limit`), exposing flag reset and immediate rotation.
- **`error`**: port conflict, missing binaries, or exhausted candidates — surfaced cleanly inline without crashing the host.

---

## 3. Server-Sent Events Protocol (`/api/events`)

Clients connect to `GET /api/events?token=<bearer>`. The server emits three frame types:

1. `event: state` — complete `AppState` JSON snapshot upon connection and on every state or rotation-step transition.
2. `event: log` — structured `{ ts, tag, text, tone }` object forwarded from `core.log()` with emoji sanitization.
3. `: ping` — keepalive comment every 15 seconds.

---

## 4. Security & Isolation Model

1. **Localhost Boundary**: the HTTP/SSE bridge listens exclusively on `127.0.0.1` and rejects requests missing `Authorization: Bearer <token>` with `401 Unauthorized`.
2. **Process Isolation**: `ProcessManager` spawns each engine in its own process group and records PIDs in `warp/logs/pids.json`. Shutdown sends `SIGTERM` only to tracked groups, leaving external VPN daemons untouched.
3. **Read-Only Profile Ingestion**: local VLESS profile SQLite stores are opened strictly read-only and never modified.
4. **Privilege Separation**: default proxy mode (`127.0.0.1:10808`) requires no root privileges. In `--tun` mode (`pkexec` / `sudo -E`), OpenCode Desktop is launched as `SUDO_USER` with restored `WAYLAND_DISPLAY`/`DISPLAY`/`XDG_RUNTIME_DIR`, and runtime files retain user ownership via `os.chown`.
