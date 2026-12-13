# Участие в разработке (Contributing)

Спасибо за интерес к **Шлюз (Shlyuz)**!

## Локальная разработка

```bash
# 1. Сборка интерфейса
cd app/ui
npm ci
npm run build

# 2. Запуск в безопасном демо-режиме (без изменения сети)
python3 app/window.py --demo

# 3. Проверка бэкенда без GUI
./opencode-warp.sh --mode vless --check-only
```

## Сборка пакетов под все дистрибутивы

```bash
./packaging/build-all.sh 1.0.0
```

## Правила Pull Request

- Не добавляйте в коммиты бинарники `sing-box`/`usque`, личные ключи `usque-config.json` и логи `warp/logs/*.log`.
- Придерживайтесь дизайн-системы из `design_plan.md`: тёмная графитовая палитра `#0E0F11`, единственный акцент `#E0A458`, без эмодзи в UI.
- Перед отправкой PR убедитесь, что проходят `npm run build` и `python3 -m py_compile warp/run.py app/server.py app/window.py`.
