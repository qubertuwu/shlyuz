# Security Policy / Политика безопасности

## Architectural Guarantees / Архитектурные гарантии

- **Localhost Only / Только локальный интерфейс**: `app/server.py` binds exclusively to `127.0.0.1` on an ephemeral port and never exposes a network listener to LAN/WAN.
- **Session Token Auth / Сессионная авторизация**: every `/api/*` endpoint requires a per-session cryptographic Bearer token (`secrets.token_urlsafe(24)`) injected only into the local window's `index.html`.
- **Read-Only Profile Ingestion / Чтение профилей без записи**: local SQLite VLESS profile databases are opened strictly in read-only mode; user profiles are never modified.
- **Strict PID Isolation / Изоляция по PID**: `ProcessManager` tracks and terminates only its own child PIDs (`warp/logs/pids.json`), leaving other system VPNs and network services untouched.
- **Least Privilege / Минимум привилегий**: default proxy mode (`127.0.0.1:10808`) runs as a standard user. Elevation (`pkexec` / `sudo -E`) is requested only for optional Linux `--tun` mode while preserving desktop user ownership on generated files.

## Reporting a Vulnerability / Сообщение об уязвимостях

If you discover a security vulnerability / Если вы нашли уязвимость:

1. **Do not** open a public Issue with exploit details. / **Не публикуйте** эксплойт в открытых Issues.
2. Submit a private report via **Security → Advisories → Report a vulnerability** in this repository.
3. Include reproduction steps, OS/distribution version, and the affected component (`app/server.py`, `warp/run.py`, or `app/ui`).
