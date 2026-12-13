# Contributing / Участие в разработке

Contributions to **Шлюз (Shlyuz)** are welcome! / Спасибо за интерес к развитию **Шлюз (Shlyuz)**!

## Local Setup / Локальная разработка

```bash
# 1. Build frontend / Сборка интерфейса
cd app/ui
npm ci
npm run build
cd ../..

# 2. Launch safe demo mode / Безопасный демо-режим без изменения сети
python3 app/window.py --demo

# 3. Verify CLI backend / Проверка бэкенда без GUI
./opencode-warp.sh --mode vless --check-only
```

## Packaging / Сборка пакетов

```bash
./packaging/build-all.sh 1.0.0
```

## Pull Request Checklist / Требования к PR

- Never commit external binaries (`sing-box`, `usque`), personal keys (`usque-config.json`), or runtime logs (`warp/logs/*.log`).
- Keep UI styling aligned with the graphite `#0E0F11` + amber `#E0A458` design system and `prefers-reduced-motion` accessibility rules.
- Ensure checks pass before opening a PR:
  - `cd app/ui && npm run build`
  - `python3 -m py_compile warp/run.py app/server.py app/window.py`
  - `bash -n install.sh shlyuz.sh opencode-warp.sh stop-warp.sh`
