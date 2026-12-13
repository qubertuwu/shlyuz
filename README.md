<p align="right">
  <strong>Русский</strong> · <a href="README.en.md">English</a>
</p>

<div align="center">
  <img src="docs/assets/hero-ru.svg" width="100%" alt="Шлюз (Shlyuz) — инженерный пульт и ротатор туннелей для OpenCode" />
</div>

<p align="center">
  <strong>Управляемый выходной маршрут для OpenCode — через WARP IPv6 /64 или VLESS/Reality.</strong><br/>
  Нативный десктоп-пульт и CLI-ротатор с проверкой реальной квоты до передачи туннеля.<br/>
  Маршрутизируется только OpenCode — остальные приложения и системные VPN не затрагиваются.
</p>

<p align="center">
  <a href="#установка"><img src="https://img.shields.io/badge/Linux-Arch%20%7C%20Debian%20%7C%20Fedora%20%7C%20Any-1C1F23?style=for-the-badge&logo=linux&logoColor=E0A458&labelColor=0E0F11" alt="Linux All Distros" /></a>
  <a href="#установка"><img src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-1C1F23?style=for-the-badge&logo=windows&logoColor=E0A458&labelColor=0E0F11" alt="Windows x64" /></a>
  <a href="https://github.com/qubertuwu/shlyuz/releases"><img src="https://img.shields.io/github/v/release/qubertuwu/shlyuz?style=for-the-badge&color=E0A458&labelColor=0E0F11&label=Release" alt="Latest Release" /></a>
  <a href="https://github.com/qubertuwu/shlyuz/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/qubertuwu/shlyuz/release.yml?style=for-the-badge&labelColor=0E0F11&label=CI%20Build" alt="CI Status" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-1C1F23?style=for-the-badge&labelColor=0E0F11" alt="MIT License" /></a>
</p>

<p align="center">
  <a href="#что-это">О проекте</a> ·
  <a href="#скриншоты">Скриншоты</a> ·
  <a href="#возможности">Возможности</a> ·
  <a href="#как-это-работает">Архитектура</a> ·
  <a href="#режимы-сети">Режимы сети</a> ·
  <a href="#установка">Установка</a> ·
  <a href="#использование">Использование</a> ·
  <a href="#локальный-api">API</a> ·
  <a href="#диагностика-и-faq">FAQ</a>
</p>

---

## Что это

**Шлюз (`shlyuz`)** — кроссплатформенный десктоп-пульт и консольный контроллер сетевых маршрутов для **OpenCode** (Desktop и CLI). Приложение поднимает изолированный локальный туннель поверх **Cloudflare WARP (`usque`)** и/или **VLESS / Reality (`sing-box`)**, отсеивает нерабочие узлы и заблокированные регионы, проверяет реальную квоту через `opencode-cli` и при необходимости сбрасывает кэшированный флаг лимита в локальной базе OpenCode.

В отличие от тяжёлых Electron-оболочек и общесистемных VPN-клиентов, Шлюз запускается в нативном окне **GTK3 + WebKit2 4.1** на Linux и **WebView2** на Windows, не требует прав `root` в режиме по умолчанию и отслеживает строго собственные дочерние процессы.

---

## Скриншоты

<p align="center">
  <img src="docs/assets/screenshots/desk.png" width="100%" alt="Главный экран — Пульт управления маршрутом, выходной IP, SVG-трасса и поток событий" />
</p>

<details>
<summary><strong>Показать остальные экраны: Ноды VLESS, Хопы WARP, Журнал, Настройки</strong></summary>

<br/>

| Экран | Описание |
|---|---|
| **Ноды VLESS** | Плотная таблица профилей из локальной SQLite-базы (read-only), фильтрация по ISO-стране и протоколу, параллельный прозвон задержки через Clash API. |
| **Хопы WARP** | Список зарубежных транспортных хопов (`hops.txt`) для обхода региональных ограничений WARP и запуск сканера `refresh_hops.py`. |
| **Журнал** | Четыре потока логов (`rotator`, `sing-box`, `usque`, `warp-relay`) с поиском и паузой автопрокрутки. |
| **Настройки** | Валидация путей окружения в реальном времени, лимит попыток `--max-tries`, автозапуск OpenCode и список исключённых стран. |

<p align="center">
  <img src="docs/assets/screenshots/nodes.png" width="49%" alt="Экран Ноды VLESS" />
  <img src="docs/assets/screenshots/hops.png" width="49%" alt="Экран Хопы WARP" />
</p>
<p align="center">
  <img src="docs/assets/screenshots/logs.png" width="49%" alt="Экран Журнал" />
  <img src="docs/assets/screenshots/settings.png" width="49%" alt="Экран Настройки" />
</p>

</details>

---

## Возможности

| Категория | Возможность | Подробности |
|---|---|---|
| **Транспорт** | **Два бэкенда (`Auto / WARP / VLESS`)** | Cloudflare WARP через `usque` v4.2 (MASQUE + зарубежные хопы + IPv6 `/64`) и `sing-box` для VLESS / Reality / TLS / WS / gRPC / HTTPUpgrade. В режиме `Auto` выполняется автоматический переход между бэкендами при отказе. |
| **Отбор узлов** | **Параллельный прозвон (Clash API)** | До 120 профилей из локальной SQLite-базы проверяются параллельно до `opencode.ai/zen/v1/models` — ротация сразу работает с живыми узлами, отсортированными по реальной задержке. |
| **Квота** | **Реальная проба + сброс флага** | Перед подтверждением выхода выполняется проба `opencode-cli --standalone`. При обнаружении `state.free-limit` в `drafts.sqlite` флаг безопасно очищается. |
| **Изоляция** | **Proxy без `root` и опциональный `TUN`** | По умолчанию поднимается локальный mixed-прокси `127.0.0.1:10808` только для OpenCode. При необходимости включается `sb-ocwarp` TUN с фильтрацией по имени процесса. |
| **Совместимость** | **Безопасная работа рядом с другими VPN** | `ProcessManager` ведёт реестр только собственных PID (`warp/logs/pids.json`) и при выходе завершает исключительно дочерние процессы Шлюза. |
| **Интерфейс** | **Нативное окно + горячие клавиши EN/RU** | Тёмный интерфейс на `React 19 + Tailwind v4 + Geist`, физическая привязка клавиш (`KeyboardEvent.code`), поддержка `prefers-reduced-motion`. |
| **Платформы** | **Linux (все дистрибутивы) + Windows x64** | Готовые пакеты `.pkg.tar.zst`, `.deb`, `.rpm`, универсальный `.tar.gz` + `install.sh`, автономный `shlyuz-windows-x64.exe` и портативный `.zip`. |

---

## Как это работает

<p align="center">
  <img src="docs/assets/architecture-ru.svg" width="100%" alt="Четырёхслойная архитектура Шлюз" />
</p>

Система разделена на четыре независимых слоя:

1. **Окно и UI (`app/window.py`, `app/ui/dist/`)** — на Linux открывается нативное окно `Gtk 3 + WebKit2 4.1` (`1120×720`, фолбэк — системный браузер), на Windows — `WebView2` или режим `Edge --app`. Статика React-приложения и шрифты `Geist` встроены локально без обращений к внешним CDN.
2. **Локальный HTTP/SSE-мост (`app/server.py`)** — сервер на стандартной библиотеке Python (`ThreadingHTTPServer`), привязанный строго к `127.0.0.1` на случайном порту. Каждый запуск генерирует одноразовый Bearer-токен, который внедряется в `index.html` и требуется для всех запросов `/api/*`.
3. **Контроллер ротации (`warp/run.py`, `warp/scripts/`)** — управляет жизненным циклом туннелей, парсит локальную базу VLESS-профилей строго в режиме `read-only`, обновляет список зарубежных хопов (`refresh_hops.py`), проверяет квоту и ведёт учёт PID.
4. **Сетевые движки (`sing-box`, `usque`, `warp_relay.py`)** — обеспечивают локальный mixed-прокси `127.0.0.1:10808`, Clash API `127.0.0.1:9091`, MASQUE-туннель WARP и опциональный интерфейс `sb-ocwarp`.

Подробнее о конечном автомате, SSE-событиях и модели угроз: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Путь трафика

<p align="center">
  <img src="docs/assets/traffic-flow-ru.svg" width="100%" alt="Путь сетевого трафика от OpenCode до opencode.ai" />
</p>

1. **OpenCode Desktop / CLI** запускается с переменными окружения `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` и флагом `--proxy-server=http://127.0.0.1:10808` (либо перехватывается по имени процесса в режиме TUN).
2. **`sing-box`** принимает соединения локально и направляет их в активный исходящий узел (`WARP` через локальный SOCKS `usque:40000` или активный VLESS/Reality-профиль).
3. **В режиме WARP** при блокировке прямых эндпоинтов Cloudflare используется локальный релей `warp_relay.py`, туннелирующий транспорт через проверенный зарубежный хоп из `warp/configs/hops.txt`.
4. **Контроллер квоты** отправляет изолированную пробу `opencode-cli --standalone` через тот же туннель; при ответе `200 OK` маршрут фиксируется как активный.

---

## Режимы сети

<p align="center">
  <img src="docs/assets/modes-ru.svg" width="100%" alt="Сравнение Proxy-режима и TUN-режима" />
</p>

| Параметр | Proxy-режим (`--no-tun`, по умолчанию) | TUN-режим (`--tun`) |
|---|---|---|
| **Права администратора** | Не требуются | Требуются (`pkexec` или `sudo -E`) |
| **Точка входа** | `http://127.0.0.1:10808` (HTTP + SOCKS5) | Виртуальный интерфейс `sb-ocwarp` |
| **Охват процессов** | OpenCode, запущенный из Шлюза | `ai.opencode`, `opencode-cli`, `opencode` |
| **Блокировка утечек QUIC / DNS** | Через локальный прокси | Явный сброс `UDP/443` + DoH `1.1.1.1:443` |
| **Окружение GUI под `sudo`** | Не требуется | Автовосстановление `WAYLAND_DISPLAY`, `DISPLAY`, `XDG_RUNTIME_DIR` и владельца файлов |
| **Поддержка ОС** | Linux и Windows | Linux (`/dev/net/tun`) |

---

## Цикл ротации

<p align="center">
  <img src="docs/assets/rotation-cycle-ru.svg" width="100%" alt="Цикл автоматической ротации выходов" />
</p>

1. **Отбор кандидатов**: в режиме `VLESS` читаются совместимые профили (`raw`/`tcp`/`ws`/`grpc`/`httpupgrade`, TLS/Reality, без неподдерживаемого `xhttp`), выполняется дедупликация с приоритетом минимальной задержки и параллельный прозвон через Clash API. В режиме `WARP` выбирается свежий зарубежный хоп из `hops.txt`.
2. **Гео-фильтрация**: определяется реальный выходной IP, страна и Cloudflare `colo`. Узлы из списка исключённых стран (`RU`, `BY`, `CN`, `IR`, `SY` по умолчанию) и уже использованный IPv6 `/64` блок пропускаются.
3. **Проверка квоты**: запускается `opencode-cli --standalone`; при `200 OK` ротация завершается, при таймауте или `429 / free-limit` выполняется переход к следующему кандидату (до `--max-tries`, по умолчанию `15`).
4. **Автофолбэк**: в режиме `--mode auto` при исчерпании попыток в одном бэкенде Шлюз автоматически переключается на резервный (`WARP ↔ VLESS`).

---

## Установка

<p align="center">
  <img src="docs/assets/platforms-ru.svg" width="100%" alt="Пакеты для Linux и Windows x64" />
</p>

Готовые сборки доступны на странице **[GitHub Releases](https://github.com/qubertuwu/shlyuz/releases)**. Внешние бинарники `sing-box` и `usque` скачиваются автоматически при первом запуске `./install.sh` или командой `scripts/fetch-binaries.sh`.

<details open>
<summary><strong>Arch Linux / CachyOS / Manjaro / EndeavourOS (.pkg.tar.zst)</strong></summary>

```bash
# Установка готового пакета из Releases
sudo pacman -U shlyuz-1.0.0-1-x86_64.pkg.tar.zst

# Загрузка бинарников sing-box и usque (один раз)
sudo /usr/lib/shlyuz/scripts/fetch-binaries.sh /usr/lib/shlyuz/warp/bin
```

Либо локальная сборка из `PKGBUILD`:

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
<summary><strong>Любой Linux-дистрибутив — универсальный архив (.tar.gz + install.sh)</strong></summary>

Подходит для NixOS, Void, Gentoo, Alpine и любых систем без `sudo`:

```bash
# Из репозитория
git clone https://github.com/qubertuwu/shlyuz.git
cd shlyuz
./install.sh
```

Или из релизного архива:

```bash
tar -xzf shlyuz-1.0.0-linux-x86_64.tar.gz
cd shlyuz-1.0.0
./install.sh
```

Скрипт установит приложение в `~/.local/share/shlyuz`, создаст симлинки `shlyuz`, `opencode-warp`, `stop-opencode-warp` в `~/.local/bin/`, добавит `.desktop`-ярлык и загрузит `sing-box` и `usque`.

</details>

<details>
<summary><strong>Windows 10 / 11 x64 (.exe и портативный .zip)</strong></summary>

- **Автономный исполняемый файл**: скачайте `shlyuz-windows-x64.exe` со страницы [Releases](https://github.com/qubertuwu/shlyuz/releases) — содержит встроенный Python и нативное окно WebView2, не требует установки зависимостей.
- **Портативная сборка**: распакуйте `shlyuz-1.0.0-windows-x64-portable.zip` и запустите `shlyuz.exe` (требуется Python 3.10+ в `PATH`).
- Поместите `sing-box.exe` и `usque.exe` в подпапку `warp\bin\` рядом с приложением.

</details>

<details>
<summary><strong>Сборка из исходников (для разработки)</strong></summary>

```bash
git clone https://github.com/qubertuwu/shlyuz.git
cd shlyuz

# Сборка React-интерфейса
cd app/ui && npm ci && npm run build && cd ../..

# Загрузка бинарников sing-box и usque
./scripts/fetch-binaries.sh

# Запуск GUI (или --demo для безопасного предпросмотра без сети)
./shlyuz.sh
./shlyuz.sh --demo
```

</details>

---

## Использование

### Графический пульт (`shlyuz`)

```bash
shlyuz                  # запуск нативного окна
shlyuz --demo           # демо-режим с примерной телеметрией (без изменения сети)
shlyuz --browser        # открыть интерфейс в системном браузере
shlyuz --port 18080     # зафиксировать локальный порт на 127.0.0.1
sudo -E shlyuz --tun    # запуск с включённой TUN-изоляцией (Linux)
```

### Консольный контроллер (`opencode-warp`)

```bash
opencode-warp                           # авто-режим (WARP -> VLESS) без root
opencode-warp --mode vless              # сразу через VLESS/Reality-профили
opencode-warp --mode warp               # только Cloudflare WARP
opencode-warp --mode vless --check-only # проверить туннель и квоту без запуска GUI
opencode-warp --skip-quota --no-app     # только поднять туннель и проверить выходной IP
sudo -E ~/.local/bin/opencode-warp --tun # режим TUN-изоляции
stop-opencode-warp                      # штатная остановка всех дочерних процессов
```

#### Флаги CLI (`opencode-warp`)

| Флаг | Значение по умолчанию | Описание |
|---|---|---|
| `--mode {auto,warp,vless}` | `auto` | Выбор бэкенда маршрутизации |
| `--tun` / `--no-tun` | `--no-tun` | Включить TUN `sb-ocwarp` (`root`) или локальный прокси `:10808` |
| `--no-app` | выкл. | Не запускать OpenCode Desktop после подключения |
| `--check-only` | выкл. | Выполнить одну проверку туннеля и квоты, затем остановиться и выйти |
| `--skip-quota` | выкл. | Пропустить пробу `opencode-cli` (проверять только выходной IP) |
| `--max-tries N` | `15` | Максимум попыток ротации за один проход |

### Горячие клавиши (EN и RU раскладки)

Привязка в GUI выполняется по физическому коду клавиши (`KeyboardEvent.code`), в CLI — по таблице соответствия EN/RU символов:

| Клавиша (EN / RU) | Действие |
|---|---|
| `R` / `К` | Запустить туннель или сменить выходной IP / VLESS-ноду |
| `C` / `С` | Проверить квоту `opencode-cli` на текущем выходе |
| `X` / `Ч` | Сменить IP, сбросить флаг `free-limit` и перезапустить OpenCode |
| `I` / `Ш` | Показать текущий выходной IP, страну, `colo` и активный режим (CLI) |
| `M` / `Ь` | Переключить режим транспорта (`Auto → WARP → VLESS`) |
| `U` / `Г` | Обновить зарубежные хопы WARP (`hops.txt`) или прозвонить VLESS-ноды |
| `Q` / `Й` | Остановить компоненты Шлюза и выйти |

---

## Конфигурация

| Файл / параметр | Расположение | Назначение |
|---|---|---|
| **Хопы WARP** | `warp/configs/hops.txt` | Список зарубежных HTTP/SOCKS5-хопов (`http://ip:port`, `socks5://ip:port`). Обновляется скриптом `warp/scripts/refresh_hops.py`. |
| **Настройки пульта** | `warp/configs/shlyuz-settings.json` | Параметры `max_tries`, `auto_launch_app`, `excluded_countries`. |
| **Эталон TUN-конфига** | `warp/sing-box.json` | Базовая схема маршрутизации `sing-box` для Linux TUN. |
| **Локальный прокси** | `127.0.0.1:10808` | Mixed HTTP/SOCKS5 порт для OpenCode. |
| **Clash API** | `127.0.0.1:9091` | Внутренний контроллер переключения нод и измерения задержки `sing-box`. |
| **Реестр процессов** | `warp/logs/pids.json` | Активные PID дочерних процессов (`sing-box`, `usque`, `warp_relay`). |
| **Журналы** | `warp/logs/{rotator,sing-box,usque,warp-relay}.log` | Раздельные логи всех компонентов. |
| **Исключённые страны** | `RU, BY, CN, IR, SY` | Фильтрация выходных узлов по ISO-коду и имени профиля. |
| **База VLESS-профилей** | Локальная SQLite-база профилей клиента (`read-only`) | Извлечение совместимых VLESS / Reality / TLS / WS / gRPC узлов без записи в файл БД. |

---

## Локальный API

Сервер `app/server.py` слушает только `127.0.0.1` и требует заголовок `Authorization: Bearer <token>` (для SSE также принимается параметр `?token=<token>`):

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `GET` | `/api/state` | Текущий режим, состояние автомата, `ExitInfo`, статус квоты, пути и настройки |
| `GET` | `/api/nodes` | Санитизированный список VLESS-нод, задержки и статус доступности |
| `GET` | `/api/hops` | Список WARP-хопов из `hops.txt` и маркер активного хопа |
| `GET` | `/api/logs?stream=...` | Хвост выбранного лог-файла (`rotator`, `sing-box`, `usque`, `warp-relay`) |
| `GET` | `/api/events` | Поток **Server-Sent Events** (`state`, `log`, keepalive-пинг каждые 15 с) |
| `POST` | `/api/rotate` | Запуск туннеля, ротация выхода или выбор конкретной ноды (`{"nodeTag": "..."}`) |
| `POST` | `/api/check` | Проба реальной квоты через `opencode-cli` |
| `POST` | `/api/restart` | Ротация выхода, очистка `free-limit` и перезапуск OpenCode Desktop |
| `POST` | `/api/mode` | Переключение режима (`{"mode": "auto|warp|vless"}`) или TUN (`{"tun": true|false}`) |
| `POST` | `/api/refresh` | Обновление `hops.txt` или параллельный sweep VLESS-нод (`{"target": "auto|hops|nodes"}`) |
| `POST` | `/api/clear-limit` | Удаление записи `state.free-limit` из `drafts.sqlite` |
| `POST` | `/api/settings` | Сохранение `max_tries`, `auto_launch_app`, `excluded_countries` |
| `POST` | `/api/stop` | Остановка дочерних процессов без завершения сторонних VPN |

---

## Структура репозитория

```text
shlyuz/
├── shlyuz.sh                      # Лаунчер GUI (Linux)
├── opencode-warp.sh               # Лаунчер CLI-ротатора
├── stop-warp.sh                   # Безопасная остановка по pids.json
├── install.sh                     # Универсальный установщик для всех Linux
├── app/
│   ├── server.py                  # Локальный HTTP + SSE мост (Python stdlib)
│   ├── window.py                  # Нативное окно (GTK3/WebKit2 и WebView2)
│   ├── icon.svg                   # Векторная иконка приложения
│   └── ui/                        # Фронтенд: Vite + React 19 + Tailwind v4 + Geist
├── warp/
│   ├── run.py                     # Ядро ротации, ProcessManager и проба квоты
│   ├── sing-box.json              # Конфигурация TUN-маршрутизации
│   ├── configs/hops.txt           # Список зарубежных WARP-хопов
│   └── scripts/                   # Экстрактор VLESS, сканер хопов и релеи
├── scripts/
│   └── fetch-binaries.sh          # Автозагрузка официальных sing-box и usque
├── packaging/
│   ├── arch/PKGBUILD              # Пакет Arch / CachyOS / Manjaro
│   ├── deb/build-deb.sh           # Сборщик .deb (Debian / Ubuntu)
│   ├── rpm/shlyuz.spec            # Спецификация .rpm (Fedora / openSUSE)
│   ├── windows/shlyuz_launcher.c  # Исходник нативного Win64-лаунчера (.exe)
│   └── build-all.sh               # Единый скрипт локальной сборки пакетов
├── .github/workflows/release.yml  # CI/CD: автосборка Linux-пакетов и Windows .exe
├── docs/
│   ├── ARCHITECTURE.md            # Подробная архитектура (RU)
│   ├── ARCHITECTURE.en.md         # Подробная архитектура (EN)
│   └── assets/                    # SVG-баннеры, скриншоты и social-preview.png
├── CHANGELOG.md
├── CONTRIBUTING.md
├── SECURITY.md
├── NOTICE
└── LICENSE
```

---

## Сборка пакетов и релизный CI

Локальная сборка пакетов под Linux (`.tar.gz`, `.deb`, `.pkg.tar.zst`) и Win64-лаунчера (`.exe`, portable `.zip`):

```bash
cd app/ui && npm ci && npm run build && cd ../..
./packaging/build-all.sh 1.0.0
```

При публикации Git-тега `v*` рабочий процесс [`.github/workflows/release.yml`](.github/workflows/release.yml) автоматически собирает фронтенд, пакеты `.deb`, `.rpm`, `.tar.gz` и автономный однофайловый `shlyuz-windows-x64.exe` (PyInstaller + WebView2), прикрепляя артефакты к релизу.

---

## Диагностика и FAQ

| Симптом | Причина и решение |
|---|---|
| **Ошибка `Port 10808 / 9091 already in use`** | Порт занят другим локальным прокси или предыдущим экземпляром. Выполните `stop-opencode-warp` и проверьте `ss -tulpn \| grep -E '10808\|9091'`. |
| **Окно не открывается на Linux, открывается браузер** | Не установлены `python-gobject` или `webkit2gtk-4.1`. Установите пакеты вашего дистрибутива (например, `webkit2gtk-4.1` в Arch, `gir1.2-webkit2-4.1` в Debian/Ubuntu, `webkit2gtk4.1` в Fedora). |
| **WARP долго подключается или таймаутится** | Устарели публичные хопы в `warp/configs/hops.txt`. Нажмите `U` («Обновить хопы») или запустите `python3 warp/scripts/refresh_hops.py`. |
| **В режиме VLESS мало живых нод** | Профили с транспортом `xhttp` пропускаются (не поддерживаются `sing-box`), а узлы в `RU/BY/CN/IR/SY` отфильтровываются автоматически. Нажмите `U` для повторного параллельного прозвона. |
| **Тумблер TUN просит права root** | Создание интерфейса `sb-ocwarp` требует привилегий ядра. Запустите через `pkexec` или `sudo -E ~/.local/bin/opencode-warp --tun`. |
| **OpenCode всё равно показывает баннер лимита** | Нажмите `X` («Сменить и перезапустить») — Шлюз сменит выходной IP, удалит `state.free-limit` в `drafts.sqlite` и перезапустит клиент. |

---

## Безопасность и правовая оговорка

- **Приватность**: Шлюз не собирает телеметрию и не передаёт данные на сторонние серверы. Локальный API доступен только с `127.0.0.1` по одноразовому Bearer-токену.
- **Условия использования сервисов**: ротация выходных адресов для обхода ограничений бесплатного тарифа может противоречить условиям использования сторонних сервисов — используйте на собственный риск.
- **Политика безопасности**: подробности модели угроз и инструкция по уведомлению об уязвимостях — в [SECURITY.md](SECURITY.md).

---

## Лицензия и авторские права

- **Лицензия**: **MIT** — см. [LICENSE](LICENSE). Copyright © 2026 **qubertuwu**.
- **Сторонние компоненты**: атрибуция `sing-box` (GPL-3.0, внешний бинарник), `usque` (MIT), шрифтов `Geist` (OFL-1.1), React, Tailwind CSS, Motion и Phosphor Icons, а также отказ от аффилированности с товарными знаками Cloudflare и OpenCode приведены в [NOTICE](NOTICE).
- **Участие в разработке**: [CONTRIBUTING.md](CONTRIBUTING.md) · **История изменений**: [CHANGELOG.md](CHANGELOG.md).

---

<div align="center">

**[Releases](https://github.com/qubertuwu/shlyuz/releases)** · **[Issues](https://github.com/qubertuwu/shlyuz/issues)** · **[Архитектура](docs/ARCHITECTURE.md)** · **[Безопасность](SECURITY.md)** · **[English README](README.en.md)**

<sub>MIT License · Linux + Windows · <a href="https://github.com/qubertuwu">qubertuwu</a></sub>

</div>
