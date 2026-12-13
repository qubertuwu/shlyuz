#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PID_FILE="$ROOT/warp/logs/pids.json"

if [[ -f "$PID_FILE" ]]; then
    python3 - "$PID_FILE" <<'PY'
import json, os, signal, sys
from pathlib import Path

p = Path(sys.argv[1])
try:
    data = json.loads(p.read_text(encoding="utf-8"))
except Exception:
    data = {}

for name, pid in data.items():
    try:
        os.killpg(int(pid), signal.SIGTERM)
        print(f"[stop] Sent SIGTERM to {name} (pgid={pid})")
    except OSError:
        try:
            os.kill(int(pid), signal.SIGTERM)
            print(f"[stop] Sent SIGTERM to {name} (pid={pid})")
        except OSError:
            pass
try:
    p.unlink()
except OSError:
    pass
PY
else
    echo "[stop] No active pids.json found ($PID_FILE)."
fi

# Fallback: stop any stray processes launched specifically from this directory
pkill -f "$ROOT/warp/bin/usque" 2>/dev/null || true
pkill -f "$ROOT/warp/bin/sing-box" 2>/dev/null || true
pkill -f "$ROOT/warp/scripts/warp_relay.py" 2>/dev/null || true
pkill -f "$ROOT/warp/scripts/api_relay.py" 2>/dev/null || true

echo "[OK] OpenCode-WARP components stopped (other VPNs/Throne untouched)."
