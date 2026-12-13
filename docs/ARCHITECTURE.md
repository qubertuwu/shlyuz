<p align="right">
  <strong>Русский</strong> · <a href="ARCHITECTURE.en.md">English</a> · <a href="../README.md">README</a>
</p>

# Архитектура «Шлюз» (`shlyuz`)

<p align="center">
  <img src="assets/architecture-ru.svg" width="100%" alt="Четырёхслойная архитектура Шлюз" />
</p>

## 1. Модули и ответственность

| Модуль | Роль | Ключевые механизмы |
|---|---|---|
| `app/window.py` | Нативный контейнер окна | На Linux — `PyGObject` (`Gtk 3 + WebKit2 4.1`, `1120×720`, min `900×600`), на Windows — `pywebview` (WebView2) или `Edge --app`. При закрытии окна гарантированно вызывает `action_stop()`. |
| `app/server.py` | Локальный HTTP + SSE сервер | `ThreadingHTTPServer` на `127.0.0.1:0` (случайный порт). Сессионный токен (`secrets.token_urlsafe(24)`), внедрение `<meta name="shlyuz-token">` в `index.html`, сериализация мутирующих операций через `_op_lock`. |
| `app/ui/` | Веб-интерфейс | React 19, TypeScript, Tailwind CSS v4, `motion`, `@phosphor-icons/react`, встроенные `Geist` и `Geist Mono`. Работает без внешних CDN. |
| `warp/run.py` | Контроллер туннелей | Классы `Rotator` и `ProcessManager`, генерация конфига `sing-box`, проверка квоты `test_quota()`, очистка `state.free-limit` в `drafts.sqlite`. |
| `warp/scripts/` | Вспомогательные утилиты | Read-only экстрактор VLESS/Reality профилей, сканер зарубежных WARP-хопов (`refresh_hops.py`), локальные релеи (`warp_relay.py`, `api_relay.py`). |

---

## 2. Конечный автомат состояний

```text
idle ──(rotate / start)──▶ connecting ──(proxy/TUN up)──▶ rotating (1..max_tries)
  ▲                                                             │
  │                                               ┌─────────────┴─────────────┐
  │                                               ▼                           ▼
(stop)                                       connected                 quota-exhausted
  │                                               │                           │
  └─────────────────────(error / stop)────────────┴───────(check / 429)───────┘
```

- **`idle`**: дочерние процессы остановлены, локальные порты `10808`/`9091` свободны.
- **`connecting`**: запуск `sing-box` (и `usque` + `warp_relay` в режиме WARP), ожидание готовности TCP-портов.
- **`rotating`**: перебор кандидатов с обновлением счётчика `attempt.current / attempt.max` в реальном времени по SSE.
- **`connected`**: выходной IP вне исключённых стран и подтверждён реальной пробой квоты `200 OK`.
- **`quota-exhausted`**: `opencode-cli` вернул лимит (`429 / free-limit`), доступна очистка флага и немедленная ротация.
- **`error`**: занятый порт, отсутствие бинарников или исчерпание всех кандидатов — возвращается текстовая причина без падения процесса.

---

## 3. Протокол Server-Sent Events (`/api/events`)

Клиент подписывается на `GET /api/events?token=<bearer>`. Сервер отправляет три типа фреймов:

1. `event: state` — полный JSON-снимок `AppState` сразу при подключении и при каждом переходе конечного автомата или шаге ротации.
2. `event: log` — структурированная запись `{ ts, tag, text, tone }` из перехватчика `core.log()`, с очисткой эмодзи-глифов.
3. `: ping` — комментарий keepalive каждые 15 секунд для поддержания соединения.

---

## 4. Модель безопасности и изоляции

1. **Поверхность атаки**: локальный сервер не принимает соединений извне (`127.0.0.1`) и отклоняет запросы без `Authorization: Bearer <token>` кодом `401 Unauthorized`.
2. **Изоляция процессов**: `ProcessManager` запускает дочерние процессы в собственных группах и сохраняет их PID в `warp/logs/pids.json`. При остановке сигнал `SIGTERM` отправляется только этим группам, сторонние VPN-демоны не затрагиваются.
3. **Read-only чтение профилей**: локальная SQLite-база VLESS-профилей открывается исключительно на чтение; исходные профили пользователя не изменяются.
4. **Границы привилегий**: по умолчанию используется zero-root прокси `127.0.0.1:10808`. В режиме `--tun` (`pkexec` / `sudo -E`) десктоп-клиент запускается от имени исходного пользователя (`SUDO_USER`) с восстановлением `WAYLAND_DISPLAY`/`DISPLAY`/`XDG_RUNTIME_DIR`, а создаваемые логи и конфиги возвращаются во владение пользователя через `os.chown`.
