<p align="center">
  <img src="docs/assets/banner-hero.jpg" alt="Шлюз (Shlyuz) — OpenCode WARP / VLESS Tunnel Control" width="100%" />
</p>

<h1 align="center">Шлюз (Shlyuz)</h1>

<p align="center">
  Инженерный десктоп-пульт и CLI-ротатор для <strong>OpenCode</strong> поверх <strong>Cloudflare WARP (usque)</strong> и подписок <strong>Throne VLESS / Reality (sing-box)</strong>.<br/>
  Нативное окно на Linux (<code>GTK3 + WebKit2 4.1</code>, без Electron) и Windows (<code>WebView2 / .exe</code>).
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-E0A458?style=flat-square&labelColor=15171A" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/linux-Arch%20%7C%20Debian%20%7C%20Fedora%20%7C%20Any-6DBE8C?style=flat-square&labelColor=15171A" alt="Linux All Distros" />
  <img src="https://img.shields.io/badge/windows-x64%20.exe-E0A458?style=flat-square&labelColor=15171A" alt="Windows x64" />
  <img src="https://img.shields.io/badge/stack-Python%203%20%2B%20React%2019%20%2B%20WebKitGTK-8A9099?style=flat-square&labelColor=15171A" alt="Tech Stack" />
</p>

---

## Возможности

- **Два независимых транспорта с автопереключением (`Auto / WARP / VLESS`)**:
  - **Cloudflare WARP (`usque` v4.2)**: ротация зарубежных транспортных хопов (`hops.txt`) и IPv6 `/64` выходов.
  - **Подписки Throne (`throne.db`, строго read-only)**: поддержка нативных `vless` и `xrayvless` (Reality/TLS, `raw`/`tcp`/`ws`/`grpc`/`httpupgrade`), автоматическое исключение `RU/BY/CN/IR/SY` и параллельный прозвон до `opencode.ai` через Clash API.
- **Реальная проверка квоты OpenCode**: перед передачей туннеля выполняется проба через `opencode-cli --standalone` (`200 OK`) и при необходимости очищается флаг `state.free-limit` в `drafts.sqlite`.
- **Безопасная работа рядом с другими VPN**: трекер `ProcessManager` хранит и завершает только собственные дочерние PID (`warp/logs/pids.json`) — ваши системные `agvpn`, `xray` и `Throne` остаются нетронутыми.
- **Zero-root по умолчанию + опциональный TUN**:
  - Без `root`: локальный mixed-прокси `127.0.0.1:10808` (Clash API `127.0.0.1:9091`) с пробросом переменных прокси только в OpenCode.
  - `--tun`: интерфейс `sb-ocwarp` с фильтрацией по процессам OpenCode (`pkexec` / `sudo -E`), восстановлением Wayland/X11-переменных и сохранением владельца файлов.
- **Нативный тёмный интерфейс без нейрослопа**: палитра «графит `#0E0F11` + натриевый янтарь `#E0A458`», шрифты `Geist` + `Geist Mono`, split-flap смена IP, векторная трасса маршрута, полная поддержка `prefers-reduced-motion` и EN/RU горячих клавиш.

---

## Архитектура маршрута

<p align="center">
  <img src="docs/assets/banner-routing.jpg" alt="Схема маршрута OpenCode -> sing-box -> WARP / VLESS -> Zen API" width="100%" />
</p>

1. **Фронтенд** (`app/ui/`): Vite + React 19 + TypeScript + Tailwind v4 + Motion + Phosphor Icons + локально встроенный `Geist` / `Geist Mono`.
2. **Локальный мост** (`app/server.py`): Python stdlib `ThreadingHTTPServer`, бинд строго на `127.0.0.1` (эфемерный порт), одноразовый Bearer-токен на сессию, REST `/api/*` + поток событий SSE `/api/events`.
3. **Нативное окно** (`app/window.py`): на Linux — `PyGObject` (`Gtk 3` + `WebKit2 4.1`, `1120×720`, фолбэк в браузер); на Windows — `WebView2` / `Edge --app` или автономный `.exe`.

Подробная дизайн-документация: [docs/DESIGN.md](docs/DESIGN.md).

---

## Установка

Готовые сборки для всех платформ публикуются в разделе **[Releases](https://github.com/qubertuwu/shlyuz/releases)**.

### Arch Linux / CachyOS / Manjaro / EndeavourOS

```bash
# Установка готового пакета из Releases:
sudo pacman -U shlyuz-1.0.0-1-x86_64.pkg.tar.zst

# Или сборка локально из PKGBUILD:
cd packaging/arch && makepkg -si
```

### Debian / Ubuntu / Linux Mint / Pop!_OS

```bash
sudo apt install ./shlyuz_1.0.0_amd64.deb
```

### Fedora / RHEL / openSUSE

```bash
sudo dnf install ./shlyuz-1.0.0-1.*.rpm
```

### Любой Linux-дистрибутив (универсальный архив / исходники)

```bash
git clone https://github.com/qubertuwu/shlyuz.git
cd shlyuz
./install.sh
```

Скрипт `install.sh` установит приложение в `~/.local/share/shlyuz`, создаст команды `shlyuz`, `opencode-warp`, `stop-opencode-warp` в `~/.local/bin/`, добавит ярлык меню приложений и при необходимости скачает актуальные бинарники `sing-box` и `usque` (`scripts/fetch-binaries.sh`).

### Windows 10 / 11 (`.exe`)

- **Автономный исполняемый файл**: скачайте `shlyuz-windows-x64.exe` из **[Releases](https://github.com/qubertuwu/shlyuz/releases)** — Python и WebView2 уже встроены.
- **Портативный архив**: распакуйте `shlyuz-1.0.0-windows-x64-portable.zip` и запустите `shlyuz.exe` (нативный Win64-лаунчер).

---

## Быстрый старт

```bash
# Запуск графического пульта:
shlyuz

# Безопасный демо-режим интерфейса (без изменения сети):
shlyuz --demo

# Консольный режим (без GUI):
opencode-warp                    # Auto (WARP -> Throne VLESS)
opencode-warp --mode vless       # Сразу через подписки Throne
opencode-warp --mode warp        # Только WARP
opencode-warp --mode vless --check-only  # Проверка квоты без запуска OpenCode

# Режим TUN-изоляции процессов OpenCode:
sudo -E ~/.local/bin/opencode-warp --tun

# Штатная остановка всех компонентов Шлюза:
stop-opencode-warp
```

---

## Горячие клавиши (EN и RU раскладки)

| Клавиша (EN / RU) | Действие |
|---|---|
| `R` / `К` | Сменить IP / VLESS-ноду и проверить квоту |
| `C` / `С` | Проверить квоту `opencode-cli` на текущем выходе |
| `X` / `Ч` | Сменить IP, сбросить `free-limit` и перезапустить OpenCode |
| `M` / `Ь` | Переключить режим (`Auto → WARP → VLESS`) |
| `U` / `Г` | Обновить зарубежные хопы WARP / прозвонить ноды Throne |
| `Q` / `Й` | Остановить компоненты Шлюза |

---

## Безопасность, авторские права и лицензия

- **Лицензия**: проект распространяется под лицензией **MIT** — см. [LICENSE](LICENSE).
- **Авторские права**: Copyright © 2026 **qubertuwu**. Все права защищены в рамках условий лицензии MIT.
- **Сторонние компоненты и товарные знаки**: полные уведомления об авторских правах (`sing-box` GPL-3.0, `usque` MIT, шрифты `Geist` OFL-1.1, React/Tailwind/Phosphor/Motion MIT) и отказ от аффилированности с товарными знаками Cloudflare WARP, OpenCode и Throne приведены в [NOTICE](NOTICE).
- **Политика безопасности**: описана в [SECURITY.md](SECURITY.md).
- **Участие в разработке**: см. [CONTRIBUTING.md](CONTRIBUTING.md).
