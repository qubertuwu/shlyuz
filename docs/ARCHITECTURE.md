# Архитектура Shluz

<p align="center">
  <img src="assets/architecture-ru.svg" alt="Архитектура Shluz" width="100%" />
</p>

## 1. Обзор четырёх слоёв

**Shluz** построен по принципу жёсткого разделения ответственности и работает без Electron и без тяжёлых фреймворков:

| Слой | Файлы | Роль |
|---|---|---|
| **1. Desktop Shell & UI** | `app/window.py`, `app/ui/dist/` | Нативное окно без рамок (Linux: `GTK3 + WebKit2 4.1`, системный трей `AyatanaAppIndicator3`; Windows 64/32-bit: `WebView2` / `pywebview`). Интерфейс на React 19 + Tailwind CSS v4 + локальные шрифты Inter и JetBrains Mono + Motion. |
| **2. Локальный API-мост** | `app/server.py` | Многопоточный `ThreadingHTTPServer` на стандартной библиотеке Python. Слушает **только** `127.0.0.1` на случайном свободном порту. Генерирует одноразовый Bearer-токен (`secrets.token_urlsafe(24)`), внедряемый в `<meta name="shluz-token">`. |
| **3. Ядро ротации и подписок** | `warp/run.py`, `warp/scripts/subscriptions.py`, `warp/scripts/health_check.py`, `warp/scripts/profile_store.py`, `warp/scripts/paths.py` | Управляет жизненным циклом дочерних процессов (`ProcessManager`), хранит подписки, кэш проверок и настройки в XDG-каталоге (`SHLUZ_DATA_DIR` / `XDG_DATA_HOME` / `XDG_CONFIG_HOME`), выполняет параллельную проверку узлов и пробу квоты `opencode-cli`. |
| **4. Сетевые движки** | `warp/bin/sing-box`, `warp/bin/usque`, `warp/scripts/warp_relay.py`, `warp/scripts/api_relay.py` | Внешние независимые бинарники (`sing-box` для смешанного прокси `:10808`, локального **Core API** `:9091` и опционального `TUN`; `usque` для Cloudflare WARP MASQUE через зарубежные хопы). |

## 2. Хранилище данных и безопасность

- **Записываемые данные**: все изменяемые файлы (настройки, подписки, кэш задержек, логи, учёт PID, временные конфиги) хранятся в каталоге пользователя (`$SHLUZ_DATA_DIR`, по умолчанию `$XDG_DATA_HOME/shluz` или `~/.local/share/shluz` и `$XDG_CONFIG_HOME/shluz`), что позволяет устанавливать само приложение в системные каталоги `/usr/lib/shluz` в режиме read-only.
- **Изоляция API**: сервер привязан исключительно к `127.0.0.1`. Каждый запрос `/api/*` требует `Authorization: Bearer <token>` (или `?token=` для `EventSource` на `/api/events`).
- **Безопасность процессов**: `ProcessManager` ведёт точный учёт собственных PID и завершает только дочерние процессы Shluz, никогда не затрагивая сторонние VPN-клиенты или системные сервисы.
- **Нет утечки трафика**: в режиме Proxy по умолчанию проксируется только OpenCode (через `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` и `--proxy-server`), права `root` не требуются.

## 3. Подписки и проверка работоспособности узлов

1. **Импорт (`warp/scripts/subscriptions.py`)**: поддерживает HTTP/HTTPS URL и ручной импорт текста в форматах Base64 (включая url-safe без padding), списки URI (`vless://`, `trojan://`, `ss://`, `hy2://`), YAML и JSON.
2. **Дедупликация и фильтрация**: узлы дедуплицируются по endpoint, тегируются по источнику и стране (ISO), а исключённые страны (`excluded_countries`) отфильтровываются при автоматическом выборе.
3. **Проверка узлов (`warp/scripts/health_check.py`)**: параллельный замер доступности и задержки (ms) с сохранением результатов в кэш и мгновенной трансляцией через SSE-события `nodes` и `subscriptions`.
4. **Core API (`127.0.0.1:9091`)**: используется `sing-box` для мгновенного переключения активного узла и потоковой телеметрии трафика (`/api/metrics`).

## 4. Путь трафика и цикл ротации

<p align="center">
  <img src="assets/traffic-flow-ru.svg" alt="Путь трафика Shluz" width="100%" />
</p>

<p align="center">
  <img src="assets/rotation-cycle-ru.svg" alt="Цикл ротации Shluz" width="100%" />
</p>

## 5. REST API и SSE-события

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `GET` | `/api/state` | Текущее состояние туннеля, режим, квота, порты (`proxy_port`, `core_api_port`), настройки и пути |
| `GET` | `/api/metrics` | Скорость загрузки/отдачи, пинг, объём сессии и история точек графика |
| `GET` | `/api/nodes` | Список всех узлов из подписок и локальной базы с результатами health-check и флагами избранного |
| `GET` | `/api/subscriptions` | Список подписок, статистика живых узлов и квота трафика |
| `POST` | `/api/subscriptions` | Добавление подписки по URL или ручному содержимому (`raw_content`) |
| `PATCH` / `DELETE` | `/api/subscriptions/<id>` | Включение/выключение, переименование или удаление подписки |
| `POST` | `/api/subscriptions/<id>/refresh` | Обновление выбранной подписки (`/refresh-all` — всех подписок) |
| `POST` | `/api/nodes/check` | Параллельная проверка работоспособности всех узлов, подписки или выбранных тегов |
| `POST` | `/api/nodes/connect-fastest` | Подключение к быстрейшему живому узлу с учётом исключённых стран |
| `POST` | `/api/nodes/<tag>/favorite` | Добавление/снятие узла из избранного |
| `GET` / `POST` | `/api/backup/export` · `/api/backup/import` | Экспорт и восстановление настроек, подписок и избранного в JSON |
| `POST` | `/api/rotate` · `/api/check` · `/api/mode` · `/api/stop` | Управление ротацией, проверкой квоты, режимами (`auto`/`warp`/`vless`, `tun`) и остановкой |
| `GET` | `/api/events` | SSE-поток событий (`state`, `metrics`, `log`, `nodes`, `subscriptions`) |
