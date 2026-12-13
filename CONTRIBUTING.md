# Contributing / Участие в разработке

Contributions to **Shluz** are welcome! / Спасибо за интерес к развитию **Shluz**!

## Local Setup / Локальная разработка

```bash
# 1. Build frontend / Сборка интерфейса
cd app/ui
npm ci
npm run build
cd ../..

# 2. Launch safe demo mode / Безопасный демо-режим без изменения сети
python3 app/window.py --demo

# 3. Run unit & E2E tests / Запуск юнит- и E2E-тестов
python3 -m unittest discover -s tests -p "test_*.py" -v
```

## Packaging / Сборка пакетов (64-bit & 32-bit)

```bash
./packaging/build-all.sh 2.1.0
```

## Pull Request Checklist / Требования к PR

- Never commit external binaries (`sing-box`, `usque`), personal keys (`usque-config.json`), or runtime logs (`warp/logs/*.log`).
- Keep UI styling aligned with the monochrome graphite `#0A0A0C` / `#131317` / `#F4F4F6` design system, **Inter** + **JetBrains Mono** bundled fonts, and `prefers-reduced-motion` accessibility rules.
- Ensure all checks pass before opening a PR:
  - `cd app/ui && npm run build`
  - `python3 -m py_compile warp/run.py app/server.py app/window.py`
  - `bash -n install.sh shluz.sh stop-warp.sh scripts/fetch-binaries.sh packaging/build-all.sh`
  - `python3 -m unittest discover -s tests -p "test_*.py"`
