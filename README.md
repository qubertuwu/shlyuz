<div align="center">

<a href="README.md"><img src="docs/assets/hero-ru.svg" alt="Shluz — Нативный VPN-контроллер и менеджер подписок для OpenCode" width="100%" /></a>

<br/>

[![Release](https://img.shields.io/badge/Release-v2.2.0-F4F4F6?style=for-the-badge&labelColor=0A0A0C)](CHANGELOG.md)
[![Linux](https://img.shields.io/badge/Linux-64%2F32--bit%20All%20Distros-131317?style=for-the-badge&logo=linux&logoColor=F4F4F6&labelColor=0A0A0C)](#установка)
[![Windows](https://img.shields.io/badge/Windows-x64%20%26%20x86%2032--bit-131317?style=for-the-badge&logo=windows&logoColor=F4F4F6&labelColor=0A0A0C)](#windows-10--11-64-bit-и-32-bit)
[![License](https://img.shields.io/badge/License-MIT-131317?style=for-the-badge&labelColor=0A0A0C)](LICENSE)

**Русский** · [English](README.en.md) · [Архитектура](docs/ARCHITECTURE.md) · [Список изменений](CHANGELOG.md) · [Безопасность](SECURITY.md)

</div>

---

**Shluz** — нативный кроссплатформенный десктопный VPN-контроллер и менеджер подписок для **OpenCode** (Desktop и CLI). Приложение объединяет маршрутизацию через **Cloudflare WARP (IPv6 /64, `usque`)** и **VLESS / Reality / Trojan / Shadowsocks (`sing-box`)**, управляет подписками с проверкой работоспособности узлов, проверяет квоту `opencode-cli` и изолирует трафик OpenCode без вмешательства в остальные программы и системные VPN.

---

## Возможности

- **Нативное десктопное приложение без Electron**:
  - **Linux**: собственное окно без системных рамок (`GTK3 + WebKit2 4.1`), иконка и меню в системном трее (`AyatanaAppIndicator3`), сворачивание в трей при закрытии, уведомления (`notify-send`), автозапуск (`~/.config/autostart/shluz.desktop`) и защита от повторного запуска.
  - **Windows (64-bit и 32-bit)**: нативный лаунчер `.exe` (`x64` и `x86`) и окно на базе `WebView2`.
- **Менеджер подписок и проверка узлов**:
  - Добавление подписок по URL или ручной вставкой (`Base64`, URI-списки `vless://` / `trojan://` / `ss://` / `hy2://`, `YAML`, `JSON`) через интерфейс или `POST /api/subscriptions`.
  - Включение/отключение, обновление одной или всех подписок, отображение квоты трафика и удаление с сохранением между перезапусками.
  - Параллельная **проверка работоспособности узлов** (`POST /api/nodes/check`) с измерением задержки (`ms`) и статусами (`Живой`, `Таймаут`, `Офлайн`).
  - **Диагностика и полное обновление WARP-хопов**: сквозная проверка текущей цепочки (`POST /api/hops/check`) и обновление списка хопов с прогрессом (`POST /api/hops/refresh-all`), автообновление по расписанию и защита от «сожжённых» выходных узлов (память 6 часов), автопереключение при сбое туннеля.
  - **Большие подписки**: лимит отображаемых узлов (`max_nodes`, по умолчанию 2500), кэш объединённого списка на 15 секунд и постраничный вывод таблицы узлов.
- **Повседневные функции**:
  - **Избранные узлы** (`/api/nodes/<tag>/favorite`) с закреплением в быстром переключении на главной вкладке.
  - **Быстрейший узел** (`/api/nodes/connect-fastest`) — подключение к минимальному пингу в один клик с учётом исключённых стран.
  - **Автоподключение при запуске** и **автосброс флага `free-limit`** в локальной базе OpenCode.
  - **Резервное копирование и восстановление** (`/api/backup/export`, `/api/backup/import`) всех настроек, подписок и избранного в JSON.
  - Копирование `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` для терминала в один клик, редактор исключённых стран (ISO), поиск и сортировка серверов.
- **Монохромный графитовый интерфейс**:
  - Локально встроенные шрифты **Inter** и **JetBrains Mono** (полная кириллица и латиница без внешних CDN), кастомные тёмные выпадающие меню, плавные переходы и поддержка `prefers-reduced-motion`.
  - Живой график трафика и задержки в реальном времени через **Core API** (`API ядра`, `127.0.0.1:9091`) и SSE-поток `/api/events`.
  - Горячие клавиши по физическому коду клавиш (`KeyboardEvent.code` — работают в русской и английской раскладках): `R` подключение/ротация, `C` проверка квоты, `X` рестарт, `M` смена режима, `U` проверка/обновление, `Q` остановка.

---

## Интерфейс

<table>
  <tr>
    <td width="50%">
      <strong>Обзор и телеметрия</strong><br/>
      <img src="docs/assets/screenshots/desk.png" alt="Вкладка Обзор Shluz" width="100%" />
    </td>
    <td width="50%">
      <strong>Серверы, подписки и проверка узлов</strong><br/>
      <img src="docs/assets/screenshots/nodes.png" alt="Вкладка Серверы и подписки Shluz" width="100%" />
    </td>
  </tr>
  <tr>
    <td width="50%">
      <strong>WARP Хопы</strong><br/>
      <img src="docs/assets/screenshots/hops.png" alt="Вкладка WARP Хопы Shluz" width="100%" />
    </td>
    <td width="50%">
      <strong>Журнал диагностики</strong><br/>
      <img src="docs/assets/screenshots/logs.png" alt="Вкладка Журнал Shluz" width="100%" />
    </td>
  </tr>
  <tr>
    <td colspan="2">
      <strong>Настройки, резервные копии и пути окружения</strong><br/>
      <img src="docs/assets/screenshots/settings.png" alt="Вкладка Настройки Shluz" width="100%" />
    </td>
  </tr>
</table>

---

## Архитектура и принцип работы

<p align="center">
  <img src="docs/assets/architecture-ru.svg" alt="Архитектура Shluz" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/traffic-flow-ru.svg" alt="Путь сетевого трафика Shluz" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/modes-ru.svg" alt="Режимы изоляции Proxy и TUN" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/rotation-cycle-ru.svg" alt="Цикл проверки и автоматической ротации" width="100%" />
</p>

Подробная техническая документация по слоям, безопасности и REST/SSE API вынесена в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Установка

<p align="center">
  <img src="docs/assets/platforms-ru.svg" alt="Поддерживаемые платформы Linux и Windows 64/32-bit" width="100%" />
</p>

Все Linux-пакеты собраны как архитектурно-независимые (`all` / `any` / `noarch`) и поддерживают **64-bit (`x86_64`, `arm64`) и 32-bit (`i686`/`i386`, `armv7`)** процессоры. Скрипт `scripts/fetch-binaries.sh` автоматически загружает официальные бинарники `sing-box` и `usque` под архитектуру вашей системы.

### Arch Linux / CachyOS / Manjaro (64-bit и 32-bit)

```bash
sudo pacman -U shluz-2.2.0-1-any.pkg.tar.zst
shluz
```

### Debian / Ubuntu / Linux Mint / Pop!_OS (`amd64`, `i386`, `arm64`, `armhf`)

```bash
sudo apt install ./shluz_2.2.0_all.deb
shluz
```

### Fedora / RHEL / openSUSE / AlmaLinux (`noarch`)

```bash
sudo dnf install ./shluz-2.2.0-1.noarch.rpm
shluz
```

### Любой Linux-дистрибутив (`.tar.gz` — 64-bit и 32-bit)

```bash
tar -xzf shluz-2.2.0-linux-universal.tar.gz
cd shluz-2.2.0
./install.sh
shluz
```

### Windows 10 / 11 (64-bit и 32-bit)

- **64-bit (`x64`)**: скачайте `Shluz-windows-x64.exe` (автономная сборка) или `shluz-2.2.0-windows-x64-portable.zip` (распакуйте и запустите `Shluz.exe`).
- **32-bit (`x86`)**: скачайте `Shluz-windows-x86.exe` (автономная 32-битная сборка) или `shluz-2.2.0-windows-x86-portable.zip` (распакуйте и запустите `Shluz.exe`).

---

## Хранилище данных и переменные окружения

Все записываемые данные пользователя хранятся вне системной директории установки, по стандарту XDG:

- **`$SHLUZ_DATA_DIR`** — приоритетная директория всех данных приложения (настройки, подписки, кэш проверок, логи, временные конфиги).
- По умолчанию на Linux используются **`$XDG_DATA_HOME/shluz`** (`~/.local/share/shluz`) и **`$XDG_CONFIG_HOME/shluz`** (`~/.config/shluz`).
- Локальный API-мост слушает только `127.0.0.1` и защищён одноразовым Bearer-токеном сессии.
- **Core API** (`API ядра`, порт `127.0.0.1:9091`) и смешанный прокси (`127.0.0.1:10808`) также доступны исключительно на loopback-интерфейсе.

---

## Сборка из исходников и тестирование

```bash
# 1. Сборка интерфейса (Inter + JetBrains Mono, React 19, Tailwind v4)
cd app/ui && npm ci && npm run build && cd ../..

# 2. Загрузка бинарников sing-box и usque под текущую архитектуру (x86_64 / i686 / arm64 / armv7)
./scripts/fetch-binaries.sh

# 3. Безопасный запуск в демо-режиме (без изменения сети)
python3 app/window.py --demo

# 4. Запуск полного набора юнит- и E2E-тестов (включая Chromium и Linux GTK3/WebKit2)
python3 -m unittest discover -s tests -p "test_*.py" -v

# 5. Сборка пакетов для Linux и Windows (64-bit и 32-bit)
./packaging/build-all.sh 2.2.0
```

---

## Лицензия и права авторов

Исходный код **Shluz** распространяется под лицензией [MIT](LICENSE).  
Информация о сторонних компонентах и товарных знаках (`sing-box`, `usque`, шрифты `Inter` и `JetBrains Mono`) приведена в файле [NOTICE](NOTICE).  
Политика безопасности описана в [SECURITY.md](SECURITY.md), правила участия в разработке — в [CONTRIBUTING.md](CONTRIBUTING.md).
