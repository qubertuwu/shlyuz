#!/usr/bin/env python3
"""health_check.py - Decoupled pure-stdlib node latency and health probe.

Probe resolution order:
  1. Custom `probe_fn` dependency injection OR `SHLUZ_MOCK_PROBES=1` deterministic mock
  2. Active sing-box controller (`core_api_port`, e.g. 9091) when all target tags are loaded
  3. Ephemeral sing-box sandbox on free loopback ports (no TUN, isolated invalid outbounds)
  4. Pure-stdlib TCP connect RTT fallback when sing-box binary is unavailable

Offline, timed-out, and errored nodes are always retained with `live=False` and `latency=-1`.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import paths  # noqa: E402

DEFAULT_PROBE_URL = "https://opencode.ai/zen/v1/models"
_EXE = ".exe" if paths.IS_WINDOWS else ""


def _utc_now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _node_tag(node: dict[str, Any]) -> str:
    out = node.get("outbound") if isinstance(node.get("outbound"), dict) else {}
    return str(node.get("tag") or out.get("tag") or "")


def _make_result(
    tag: str,
    *,
    status: str,
    latency_ms: int | None,
    error: str,
    probe_type: str,
    checked_at: str | None = None,
) -> dict[str, Any]:
    ok = status == "ok" and latency_ms is not None and latency_ms > 0
    norm_status = "ok" if ok else (status if status in ("timeout", "error") else "error")
    norm_lat = int(latency_ms) if ok and latency_ms is not None else None
    health = {
        "status": norm_status,
        "latency_ms": norm_lat,
        "checked_at": checked_at or _utc_now_iso(),
        "error": "" if ok else (error or ("Probe timed out" if norm_status == "timeout" else "Probe failed")),
        "probe_type": probe_type,
    }
    return {
        "tag": tag,
        "health": health,
        "latency": norm_lat if norm_lat is not None else -1,
        "live": ok,
    }


def _mock_probe_node(node: dict[str, Any], _url: str, _timeout_ms: int) -> dict[str, Any]:
    tag = _node_tag(node)
    text = f"{tag} {node.get('name', '')}".lower()
    if any(k in text for k in ("timeout", "offline", "dead", "unreachable")):
        return {
            "status": "timeout",
            "latency_ms": None,
            "error": "Probe timed out",
            "probe_type": "mock",
        }
    if any(k in text for k in ("error", "invalid", "bad")):
        return {
            "status": "error",
            "latency_ms": None,
            "error": "Handshake error",
            "probe_type": "mock",
        }
    digest = hashlib.sha256(tag.encode("utf-8")).digest()
    latency_ms = 40 + (int.from_bytes(digest[:2], "big") % 210)
    return {
        "status": "ok",
        "latency_ms": latency_ms,
        "error": "",
        "probe_type": "mock",
    }


def _http_get_json(url: str, timeout: float) -> tuple[int, dict[str, Any] | None, str]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            try:
                return resp.status, json.loads(raw), raw
            except Exception:
                return resp.status, None, raw
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="ignore")
            try:
                return exc.code, json.loads(raw), raw
            except Exception:
                return exc.code, None, raw
        finally:
            exc.close()
    except (TimeoutError, socket.timeout) as exc:
        return 504, None, str(exc)
    except Exception as exc:
        return 0, None, str(exc)


def _query_controller_delay(
    controller_port: int,
    tag: str,
    probe_url: str,
    timeout_ms: int,
    *,
    probe_type: str,
) -> dict[str, Any]:
    q = urllib.parse.urlencode({"url": probe_url, "timeout": str(timeout_ms)})
    endpoint = f"http://127.0.0.1:{controller_port}/proxies/{urllib.parse.quote(tag, safe='')}/delay?{q}"
    code, body_obj, raw = _http_get_json(endpoint, timeout=(timeout_ms / 1000.0) + 1.5)
    if code == 200 and isinstance(body_obj, dict):
        delay = body_obj.get("delay")
        if isinstance(delay, (int, float)) and int(delay) > 0:
            return _make_result(tag, status="ok", latency_ms=int(delay), error="", probe_type=probe_type)

    msg = ""
    if isinstance(body_obj, dict):
        msg = str(body_obj.get("message") or body_obj.get("error") or "")
    if not msg:
        msg = raw.strip()[:160]
    low = msg.lower()
    if code == 504 or "timeout" in low or "deadline" in low or "timed out" in low:
        return _make_result(tag, status="timeout", latency_ms=None, error=msg or "Probe timed out", probe_type=probe_type)
    return _make_result(tag, status="error", latency_ms=None, error=msg or f"HTTP {code}", probe_type=probe_type)


def _controller_has_all_tags(controller_port: int, tags: list[str]) -> bool:
    code, obj, _ = _http_get_json(f"http://127.0.0.1:{controller_port}/proxies", timeout=1.5)
    if code != 200 or not isinstance(obj, dict):
        return False
    proxies = obj.get("proxies")
    if not isinstance(proxies, dict):
        return False
    return all(t in proxies for t in tags if t)


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def build_sandbox_config(
    outbounds: list[dict[str, Any]],
    mixed_port: int,
    controller_port: int,
) -> dict[str, Any]:
    """Build minimal TUN-free ephemeral sing-box config for isolated node probing."""
    seen: set[str] = set()
    unique_outs: list[dict[str, Any]] = []
    tags: list[str] = []
    for raw in outbounds:
        t = str(raw.get("tag") or "")
        if not t or t in seen:
            continue
        seen.add(t)
        unique_outs.append(raw)
        tags.append(t)

    return {
        "log": {"level": "error"},
        "inbounds": [
            {
                "type": "mixed",
                "tag": "mixed-in",
                "listen": "127.0.0.1",
                "listen_port": int(mixed_port),
            }
        ],
        "outbounds": [
            {
                "type": "selector",
                "tag": "proxy",
                "outbounds": tags if tags else ["direct"],
                "default": tags[0] if tags else "direct",
            },
            *unique_outs,
            {"type": "direct", "tag": "direct"},
        ],
        "route": {
            "final": "proxy" if tags else "direct",
        },
        "experimental": {
            "clash_api": {
                "external_controller": f"127.0.0.1:{int(controller_port)}",
                "default_mode": "rule",
            }
        },
    }


def _resolve_singbox_bin(singbox_bin: Path | str | None) -> Path | None:
    if singbox_bin is not None:
        p = Path(singbox_bin)
        return p if p.is_file() and os.access(p, os.X_OK) else None
    default_bin = paths.BIN_DIR / f"sing-box{_EXE}"
    if default_bin.is_file() and os.access(default_bin, os.X_OK):
        return default_bin
    which = shutil.which("sing-box")
    if which:
        p = Path(which)
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


def _isolate_valid_sandbox_nodes(
    sb_bin: Path,
    nodes: list[dict[str, Any]],
    mixed_port: int,
    controller_port: int,
    cfg_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    valid_nodes: list[dict[str, Any]] = []
    invalid_results: dict[str, dict[str, Any]] = {}

    def _run_check(outs: list[dict[str, Any]]) -> tuple[bool, str]:
        cfg = build_sandbox_config(outs, mixed_port, controller_port)
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        res = subprocess.run(
            [str(sb_bin), "check", "-c", str(cfg_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0, (res.stderr or res.stdout or "").strip()

    with_outs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for n in nodes:
        tag = _node_tag(n)
        out = n.get("outbound")
        if not isinstance(out, dict) or not tag:
            invalid_results[tag] = _make_result(
                tag,
                status="error",
                latency_ms=None,
                error="Missing sing-box outbound definition",
                probe_type="sandbox",
            )
        else:
            o = dict(out)
            o["tag"] = tag
            with_outs.append((n, o))

    if not with_outs:
        return [], invalid_results

    ok_all, _ = _run_check([o for _, o in with_outs])
    if ok_all:
        return [n for n, _ in with_outs], invalid_results

    def _split(batch: list[tuple[dict[str, Any], dict[str, Any]]]) -> None:
        if not batch:
            return
        ok_b, err_b = _run_check([o for _, o in batch])
        if ok_b:
            valid_nodes.extend(n for n, _ in batch)
            return
        if len(batch) == 1:
            n, _ = batch[0]
            t = _node_tag(n)
            first_line = next((ln.strip() for ln in err_b.splitlines() if ln.strip()), "Invalid outbound config")
            invalid_results[t] = _make_result(
                t,
                status="error",
                latency_ms=None,
                error=first_line[:160],
                probe_type="sandbox",
            )
            return
        mid = len(batch) // 2
        _split(batch[:mid])
        _split(batch[mid:])

    _split(with_outs)
    return valid_nodes, invalid_results


def _tcp_probe_node(node: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
    tag = _node_tag(node)
    out = node.get("outbound") if isinstance(node.get("outbound"), dict) else {}
    server = str(node.get("server") or out.get("server") or "").strip()
    port_raw = node.get("port") or out.get("server_port") or 0
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = 0

    if not server or port < 1 or port > 65535:
        return _make_result(tag, status="error", latency_ms=None, error="Invalid server or port", probe_type="tcp")

    t0 = time.monotonic()
    try:
        with socket.create_connection((server, port), timeout=max(0.2, timeout_ms / 1000.0)):
            pass
        elapsed = max(1, int((time.monotonic() - t0) * 1000))
        return _make_result(tag, status="ok", latency_ms=elapsed, error="", probe_type="tcp")
    except (TimeoutError, socket.timeout):
        return _make_result(tag, status="timeout", latency_ms=None, error="TCP connect timed out", probe_type="tcp")
    except OSError as exc:
        return _make_result(tag, status="error", latency_ms=None, error=str(exc), probe_type="tcp")


def check_nodes(
    nodes: list[dict[str, Any]],
    *,
    probe_fn: Callable[[dict[str, Any], str, int], dict[str, Any]] | None = None,
    url: str = DEFAULT_PROBE_URL,
    timeout_ms: int = 4000,
    max_workers: int = 24,
    core_api_port: int | None = None,
    singbox_bin: Path | str | None = None,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Probe `nodes` latency and health using DI / mock / active controller / sandbox / TCP fallback."""
    if not nodes:
        return []

    workers = max(1, min(int(max_workers), len(nodes)))
    ordered_tags = [_node_tag(n) for n in nodes]
    results_by_idx: dict[int, dict[str, Any]] = {}

    def _emit(idx: int, res: dict[str, Any]) -> None:
        results_by_idx[idx] = res
        if on_progress is not None:
            try:
                on_progress(res)
            except Exception:
                pass

    # Mode 1: Custom probe_fn or SHLUZ_MOCK_PROBES=1
    if probe_fn is not None or os.environ.get("SHLUZ_MOCK_PROBES") == "1":
        fn = probe_fn if probe_fn is not None else _mock_probe_node

        def _run_custom(idx: int, n: dict[str, Any]) -> tuple[int, dict[str, Any]]:
            tag = ordered_tags[idx]
            try:
                raw = fn(n, url, timeout_ms)
                if not isinstance(raw, dict):
                    raise TypeError("probe_fn must return a dict")
                status = str(raw.get("status") or ("ok" if raw.get("live") else "error"))
                lat = raw.get("latency_ms")
                if lat is None and status == "ok" and isinstance(raw.get("latency"), int) and raw["latency"] > 0:
                    lat = raw["latency"]
                err = str(raw.get("error") or "")
                ptype = str(raw.get("probe_type") or ("mock" if probe_fn is None else "custom"))
                return idx, _make_result(
                    tag,
                    status=status,
                    latency_ms=int(lat) if isinstance(lat, (int, float)) else None,
                    error=err,
                    probe_type=ptype,
                    checked_at=raw.get("checked_at"),
                )
            except (TimeoutError, socket.timeout) as exc:
                return idx, _make_result(tag, status="timeout", latency_ms=None, error=str(exc), probe_type="custom")
            except Exception as exc:
                return idx, _make_result(tag, status="error", latency_ms=None, error=str(exc), probe_type="custom")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_run_custom, idx, n) for idx, n in enumerate(nodes)]
            for fut in as_completed(futs):
                idx, res = fut.result()
                _emit(idx, res)
        return [results_by_idx[i] for i in range(len(nodes))]

    # Mode 2: Active sing-box controller
    if core_api_port is not None and _controller_has_all_tags(int(core_api_port), ordered_tags):
        def _run_active(idx: int, tag: str) -> tuple[int, dict[str, Any]]:
            return idx, _query_controller_delay(int(core_api_port), tag, url, timeout_ms, probe_type="core_api")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_run_active, idx, tag) for idx, tag in enumerate(ordered_tags)]
            for fut in as_completed(futs):
                idx, res = fut.result()
                _emit(idx, res)
        return [results_by_idx[i] for i in range(len(nodes))]

    # Mode 3: Ephemeral sing-box sandbox
    sb_bin = _resolve_singbox_bin(singbox_bin)
    if sb_bin is not None:
        indices_by_tag: dict[str, list[int]] = {}
        unique_probe_nodes: list[dict[str, Any]] = []
        for i, n in enumerate(nodes):
            t = ordered_tags[i]
            out = n.get("outbound")
            if not t or not isinstance(out, dict):
                _emit(
                    i,
                    _make_result(
                        t,
                        status="error",
                        latency_ms=None,
                        error="Missing sing-box outbound definition",
                        probe_type="sandbox",
                    ),
                )
                continue
            if t not in indices_by_tag:
                unique_probe_nodes.append(n)
            indices_by_tag.setdefault(t, []).append(i)

        if unique_probe_nodes:
            mixed_port = _free_loopback_port()
            ctrl_port = _free_loopback_port()
            while ctrl_port == mixed_port:
                ctrl_port = _free_loopback_port()

            with tempfile.TemporaryDirectory(prefix="shluz-hc-") as tmp_dir:
                cfg_path = Path(tmp_dir) / "sandbox.json"
                valid_nodes, invalid_results = _isolate_valid_sandbox_nodes(
                    sb_bin, unique_probe_nodes, mixed_port, ctrl_port, cfg_path
                )
                for t, res in invalid_results.items():
                    for idx in indices_by_tag.get(t, []):
                        _emit(idx, res)

                if valid_nodes:
                    valid_outs = [{**n["outbound"], "tag": _node_tag(n)} for n in valid_nodes]
                    cfg = build_sandbox_config(valid_outs, mixed_port, ctrl_port)
                    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
                    proc = subprocess.Popen(
                        [str(sb_bin), "run", "-c", str(cfg_path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                    )
                    try:
                        ready = False
                        deadline = time.monotonic() + 6.0
                        while time.monotonic() < deadline:
                            if proc.poll() is not None:
                                break
                            code, _, _ = _http_get_json(f"http://127.0.0.1:{ctrl_port}/proxies", timeout=0.6)
                            if code == 200:
                                ready = True
                                break
                            time.sleep(0.1)

                        if ready:
                            with ThreadPoolExecutor(max_workers=min(workers, len(valid_nodes))) as pool:
                                futs = [
                                    pool.submit(
                                        lambda t: (t, _query_controller_delay(ctrl_port, t, url, timeout_ms, probe_type="sandbox")),
                                        _node_tag(n),
                                    )
                                    for n in valid_nodes
                                ]
                                for fut in as_completed(futs):
                                    t, res = fut.result()
                                    for idx in indices_by_tag.get(t, []):
                                        _emit(idx, res)
                        else:
                            err_out = ""
                            try:
                                if proc.stderr is not None and proc.poll() is not None:
                                    err_out = proc.stderr.read().strip()[:160]
                            except Exception:
                                pass
                            for n in valid_nodes:
                                t = _node_tag(n)
                                err_res = _make_result(
                                    t,
                                    status="error",
                                    latency_ms=None,
                                    error=err_out or "Sandbox core did not become ready",
                                    probe_type="sandbox",
                                )
                                for idx in indices_by_tag.get(t, []):
                                    _emit(idx, err_res)
                    finally:
                        if proc.poll() is None:
                            proc.terminate()
                            try:
                                proc.wait(timeout=3.0)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                                try:
                                    proc.wait(timeout=2.0)
                                except subprocess.TimeoutExpired:
                                    pass
                        if proc.stderr is not None:
                            try:
                                proc.stderr.close()
                            except OSError:
                                pass

        for i, t in enumerate(ordered_tags):
            if i not in results_by_idx:
                _emit(i, _make_result(t, status="error", latency_ms=None, error="Probe skipped", probe_type="sandbox"))
        return [results_by_idx[i] for i in range(len(nodes))]

    # Mode 4: Pure-stdlib TCP connect RTT fallback
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(lambda idx, n: (idx, _tcp_probe_node(n, timeout_ms)), idx, n) for idx, n in enumerate(nodes)]
        for fut in as_completed(futs):
            idx, res = fut.result()
            _emit(idx, res)
    return [results_by_idx[i] for i in range(len(nodes))]


def apply_health_results(
    nodes: list[dict[str, Any]],
    results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge probe results onto node dicts while retaining every offline/errored node."""
    by_tag = {str(r.get("tag")): r for r in results if r.get("tag")}
    updated: list[dict[str, Any]] = []
    for node in nodes:
        copy = dict(node)
        tag = _node_tag(copy)
        res = by_tag.get(tag)
        if res is not None:
            health = dict(res.get("health") or {})
            is_ok = health.get("status") == "ok" and isinstance(health.get("latency_ms"), int) and health["latency_ms"] > 0
            copy["health"] = {
                "status": health.get("status", "error"),
                "latency_ms": health.get("latency_ms") if is_ok else None,
                "checked_at": health.get("checked_at"),
                "error": "" if is_ok else str(health.get("error") or ""),
            }
            copy["latency"] = int(health["latency_ms"]) if is_ok else -1
            copy["live"] = is_ok
        updated.append(copy)
    return updated
