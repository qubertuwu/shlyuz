import {
  ArrowsClockwise,
  Check,
  CheckCircle,
  Copy,
  Lightning,
  Power,
  ShieldCheck,
  Star,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { AppState, LogEntry, MetricsPayload, NodesResponse } from "../api";
import { SplitFlapIP } from "./SplitFlapIP";
import { TrafficChart } from "./TrafficChart";

interface OverviewViewProps {
  state: AppState;
  metrics: MetricsPayload | null;
  nodes: NodesResponse | null;
  events: LogEntry[];
  uptimeSec: number;
  pkexecHint: string;
  onTogglePower: () => void;
  onCancel: () => void;
  onRotate: () => void;
  onSelectNode: (tag: string) => void;
  onConnectFastest: () => void;
  onCheckQuota: () => void;
  onRestart: () => void;
  onModeChange: (mode: "auto" | "warp" | "vless") => void;
  onToggleTun: () => void;
  onClearLimit: () => void;
  onOpenNodes: () => void;
  onOpenLogs: () => void;
}

function fmtUptime(sec: number): string {
  const h = String(Math.floor(sec / 3600)).padStart(2, "0");
  const m = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

export function OverviewView({
  state,
  metrics,
  nodes,
  events,
  uptimeSec,
  pkexecHint,
  onTogglePower,
  onCancel,
  onRotate,
  onSelectNode,
  onConnectFastest,
  onCheckQuota,
  onRestart,
  onModeChange,
  onToggleTun,
  onClearLimit,
  onOpenNodes,
  onOpenLogs,
}: OverviewViewProps) {
  const [copiedProxy, setCopiedProxy] = useState(false);

  const isIdle = state.status === "idle";
  const isRot = state.status === "rotating" || state.status === "connecting";
  const isLimit = state.status === "quota-exhausted";
  const isErr = state.status === "error";
  const isConn = state.status === "connected";

  const statusColor = isConn ? "var(--ok)" : isLimit || isErr ? "var(--err)" : isRot ? "var(--text)" : "var(--faint)";
  const statusLabel = isIdle
    ? "Отключено"
    : state.status === "connecting"
      ? "Подключение..."
      : state.status === "rotating"
        ? `Ротация ${state.attempt.current}/${state.attempt.max}`
        : isLimit
          ? "Лимит квоты"
          : isErr
            ? "Ошибка туннеля"
            : "Защищённое соединение";

  const liveNodes = (nodes?.nodes ?? []).filter((n) => n.live);
  const quickNodes = [...liveNodes]
    .sort((a, b) => {
      if (a.favorite !== b.favorite) return a.favorite ? -1 : 1;
      const la = a.latency > 0 ? a.latency : 99999;
      const lb = b.latency > 0 ? b.latency : 99999;
      return la - lb;
    })
    .slice(0, 4);

  const handleCopyProxy = () => {
    const proxyUrl = `http://127.0.0.1:${state.proxy_port}`;
    const cmd = `export HTTP_PROXY=${proxyUrl} HTTPS_PROXY=${proxyUrl} ALL_PROXY=socks5h://127.0.0.1:${state.proxy_port}`;
    navigator.clipboard?.writeText(cmd).catch(() => {});
    setCopiedProxy(true);
    setTimeout(() => setCopiedProxy(false), 1400);
  };

  return (
    <div className="p-4 sm:p-5 space-y-4 max-w-[1160px]">
      <AnimatePresence>
        {isErr && state.error && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.16 }}
            className="px-4 py-2.5 rounded-[10px] border text-xs flex items-center gap-2.5"
            style={{
              borderColor: "rgba(248, 113, 113, 0.35)",
              backgroundColor: "rgba(248, 113, 113, 0.08)",
              color: "var(--err)",
            }}
            role="alert"
          >
            <WarningCircle size={16} weight="bold" className="shrink-0" />
            <span>{state.error}</span>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Hero VPN Connection Card */}
      <section className="card-mono p-5 sm:p-6 flex flex-col lg:flex-row lg:items-center justify-between gap-6">
        <div className="flex items-center gap-5 min-w-0">
          {/* Large Tactile Metallic Power Orb (clickable during connect to cancel) */}
          <button
            type="button"
            onClick={onTogglePower}
            title={
              isRot || state.busy
                ? "Отменить подключение (Q)"
                : isIdle || isErr
                  ? "Подключить Shluz (R)"
                  : "Отключить туннель (Q)"
            }
            aria-label={
              isRot || state.busy
                ? "Отменить подключение"
                : isIdle || isErr
                  ? "Подключить Shluz"
                  : "Отключить туннель"
            }
            className={`power-orb relative w-[86px] h-[86px] rounded-full shrink-0 flex items-center justify-center cursor-pointer ${
              isConn ? "is-connected" : ""
            } ${isRot || state.busy ? "is-connecting" : ""}`}
          >
            {(isRot || state.busy) && (
              <svg
                className="orb-spinner absolute inset-0 w-full h-full"
                viewBox="0 0 86 86"
                fill="none"
                aria-hidden="true"
              >
                <circle
                  cx="43"
                  cy="43"
                  r="41"
                  stroke="#F4F4F6"
                  strokeWidth="2"
                  strokeDasharray="64 200"
                  strokeLinecap="round"
                />
              </svg>
            )}
            <Power
              size={30}
              weight="bold"
              style={{ color: isConn || isRot ? "var(--text)" : "var(--muted)" }}
            />
          </button>

          {/* Status + Split-Flap Exit IP */}
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <span
                className={`w-2 h-2 rounded-full ${isConn ? "dot-live" : ""}`}
                style={{ backgroundColor: statusColor }}
              />
              <span className="text-xs font-medium tracking-wide uppercase" style={{ color: statusColor }}>
                {statusLabel}
              </span>
              {!isIdle && !isErr && (
                <span className="text-xs font-mono-tech" style={{ color: "var(--faint)" }}>
                  · {fmtUptime(uptimeSec)}
                </span>
              )}
            </div>

            {state.status === "connecting" ? (
              <div className="py-1">
                <div className="skeleton-box h-8 w-64" />
              </div>
            ) : (
              <SplitFlapIP value={state.exit?.ip || "Нет активного выхода"} />
            )}

            <div className="flex flex-wrap items-center gap-2 pt-0.5 text-xs font-mono-tech">
              <span
                className="px-2 py-0.5 rounded-[7px] border font-medium"
                style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--text)" }}
              >
                {state.exit ? `${state.exit.loc || "--"} · ${state.exit.colo || "--"}` : "--"}
              </span>
              <span
                className="px-2 py-0.5 rounded-[7px] border"
                style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--silver)" }}
              >
                {state.active_mode.toUpperCase()} · {state.use_tun ? "TUN" : `:${state.proxy_port}`}
              </span>
              {state.exit?.via && (
                <span className="truncate max-w-[240px]" style={{ color: "var(--muted)" }}>
                  {state.exit.via}
                  {state.exit.label && state.exit.label !== state.exit.via ? ` · ${state.exit.label}` : ""}
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Action Cluster */}
        <div className="flex flex-wrap lg:flex-col items-stretch gap-2 shrink-0">
          {isRot || state.busy ? (
            <button
              type="button"
              onClick={onCancel}
              className="btn-tactile px-4 py-2.5 text-xs font-semibold border flex items-center justify-between gap-4 cursor-pointer hover:bg-[#2A181B]"
              style={{
                backgroundColor: "rgba(248, 113, 113, 0.12)",
                borderColor: "rgba(248, 113, 113, 0.45)",
                color: "var(--err)",
              }}
            >
              <span className="flex items-center gap-2">
                <X size={15} weight="bold" />
                <span>Отменить</span>
              </span>
              <kbd className="keycap font-mono-tech" style={{ color: "var(--err)", borderColor: "rgba(248, 113, 113, 0.35)" }}>Q</kbd>
            </button>
          ) : (
            <button
              type="button"
              onClick={onRotate}
              className="btn-tactile btn-primary px-4 py-2.5 text-xs font-semibold flex items-center justify-between gap-4 cursor-pointer"
              style={{ backgroundColor: "var(--text)", color: "#0A0A0C" }}
            >
              <span className="flex items-center gap-2">
                <ArrowsClockwise size={15} weight="bold" />
                <span>{isIdle || isErr ? "Подключить" : "Сменить IP"}</span>
              </span>
              <kbd className="keycap font-mono-tech">R</kbd>
            </button>
          )}

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={state.busy || isIdle}
              onClick={onCheckQuota}
              className="btn-tactile flex-1 px-3 py-2 text-xs font-medium border flex items-center justify-between gap-2.5 cursor-pointer disabled:opacity-45 hover:bg-[#1B1B21]"
              style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--silver)" }}
            >
              <span className="flex items-center gap-1.5">
                <CheckCircle size={14} />
                <span>Квота</span>
              </span>
              <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>C</kbd>
            </button>

            <button
              type="button"
              disabled={state.busy}
              onClick={onRestart}
              className="btn-tactile flex-1 px-3 py-2 text-xs font-medium border flex items-center justify-between gap-2.5 cursor-pointer disabled:opacity-45 hover:bg-[#1B1B21]"
              style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--silver)" }}
            >
              <span>Рестарт</span>
              <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>X</kbd>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={state.busy || liveNodes.length === 0}
              onClick={onConnectFastest}
              title="Подключить быстрейший узел"
              className="btn-tactile flex-1 px-3 py-1.5 text-xs font-medium border flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-45 hover:bg-[#1B1B21]"
              style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--silver)" }}
            >
              <Lightning size={13} weight="bold" />
              <span>Быстрейший узел</span>
            </button>

            <button
              type="button"
              onClick={handleCopyProxy}
              title="Копировать HTTP_PROXY для терминала"
              aria-label="Копировать HTTP_PROXY"
              className="btn-tactile px-2.5 py-1.5 text-xs font-medium border flex items-center gap-1.5 cursor-pointer hover:bg-[#1B1B21]"
              style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: copiedProxy ? "var(--ok)" : "var(--silver)" }}
            >
              {copiedProxy ? <Check size={13} weight="bold" /> : <Copy size={13} />}
              <span>{copiedProxy ? "Скопировано" : "Proxy"}</span>
            </button>
          </div>
        </div>
      </section>

      {/* Live Traffic & Latency Telemetry Graph */}
      <TrafficChart metrics={metrics} connected={isConn || isLimit} />

      {/* Bottom 2-Column Split: Quick Routing & Live Events */}
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] gap-4">
        {/* Left: Mode Switcher + TUN + Quick Live Nodes */}
        <section className="card-mono p-4 sm:p-5 space-y-3.5 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
                Транспорт и узлы
              </span>
              <kbd className="keycap font-mono-tech" style={{ color: "var(--faint)" }}>M</kbd>
            </div>

            {/* Compact TUN Switch */}
            <button
              type="button"
              role="switch"
              aria-checked={state.use_tun}
              onClick={onToggleTun}
              className="flex items-center gap-2 text-xs px-2.5 py-1 rounded-[8px] border cursor-pointer transition-colors"
              style={{
                backgroundColor: state.use_tun ? "var(--raised)" : "var(--bg)",
                borderColor: state.use_tun ? "var(--silver)" : "var(--line)",
                color: state.use_tun ? "var(--text)" : "var(--muted)",
              }}
            >
              <ShieldCheck size={14} />
              <span>TUN</span>
              <span
                className="w-2 h-2 rounded-full"
                style={{ backgroundColor: state.use_tun ? "var(--ok)" : "var(--faint)" }}
              />
            </button>
          </div>

          {/* Segmented Mode Control */}
          <div
            className="grid grid-cols-3 p-1 rounded-[10px] border relative"
            style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)" }}
          >
            {(["auto", "warp", "vless"] as const).map((m) => {
              const active = state.mode === m;
              return (
                <button
                  key={m}
                  type="button"
                  onClick={() => onModeChange(m)}
                  className="relative py-1.5 text-xs font-medium rounded-[7px] cursor-pointer z-10 transition-colors"
                  style={{ color: active ? "var(--text)" : "var(--muted)" }}
                >
                  {active && (
                    <motion.span
                      layoutId="shluz-mode-pill"
                      transition={{ type: "spring", stiffness: 260, damping: 28 }}
                      className="absolute inset-0 rounded-[7px] -z-10 border"
                      style={{ backgroundColor: "var(--raised)", borderColor: "var(--line-strong)" }}
                    />
                  )}
                  {m === "auto" ? "Auto" : m.toUpperCase()}
                </button>
              );
            })}
          </div>

          {pkexecHint && (
            <div
              className="p-2.5 rounded-[8px] border text-xs font-mono-tech break-all"
              style={{ borderColor: "var(--line)", backgroundColor: "var(--bg)", color: "var(--muted)" }}
            >
              Для TUN нужен root: <span style={{ color: "var(--text)" }}>{pkexecHint}</span>
            </div>
          )}

          {/* Quick-Pick Live Nodes Grid */}
          <div className="space-y-2.5 pt-1">
            <div className="flex items-center justify-between text-xs">
              <span style={{ color: "var(--faint)" }}>Быстрое переключение живых узлов</span>
              <button
                type="button"
                onClick={onOpenNodes}
                className="cursor-pointer hover:underline"
                style={{ color: "var(--silver)" }}
              >
                Все серверы ({nodes?.total ?? 0}) →
              </button>
            </div>

            {quickNodes.length > 0 ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {quickNodes.map((n) => {
                  const isCurrent = state.active_mode === "vless" && (state.active_tag === n.tag || state.exit?.via === n.tag);
                  return (
                    <button
                      key={n.tag}
                      type="button"
                      onClick={() => onSelectNode(n.tag)}
                      className="btn-tactile px-3 py-2.5 text-left border flex items-center justify-between gap-2 cursor-pointer hover:bg-[#1B1B21]"
                      style={{
                        backgroundColor: isCurrent ? "var(--raised)" : "var(--bg)",
                        borderColor: isCurrent ? "var(--silver)" : "var(--line)",
                      }}
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 text-xs font-medium truncate" style={{ color: "var(--text)" }}>
                          {n.favorite && <Star size={11} weight="fill" style={{ color: "var(--text)" }} className="shrink-0" />}
                          <span
                            className="font-mono-tech text-[11px] px-1.5 py-0.2 rounded border shrink-0"
                            style={{ borderColor: "var(--line-strong)", color: "var(--silver)" }}
                          >
                            {n.country}
                          </span>
                          <span className="truncate">{n.name}</span>
                        </div>
                        <div className="text-[11px] font-mono-tech truncate mt-0.5" style={{ color: "var(--faint)" }}>
                          {n.proto}
                        </div>
                      </div>
                      <span
                        className="text-xs font-mono-tech shrink-0"
                        style={{ color: n.latency > 0 && n.latency < 140 ? "var(--ok)" : "var(--silver)" }}
                      >
                        {n.latency > 0 ? `${n.latency} ms` : "—"}
                      </span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div
                className="text-xs py-4 px-3 text-center rounded-[10px] border flex flex-wrap items-center justify-center gap-1.5"
                style={{ borderColor: "var(--line)", color: "var(--faint)" }}
              >
                <span>Откройте вкладку «Серверы», добавьте подписку или нажмите «Проверить»</span>
                <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>U</kbd>
              </div>
            )}
          </div>
        </section>

        {/* Right: Quota Status & Live Event Feed */}
        <section className="card-mono p-4 sm:p-5 flex flex-col justify-between gap-3.5 min-w-0">
          {/* Quota row */}
          <div className="space-y-2.5 pb-4 border-b" style={{ borderColor: "var(--line)" }} aria-live="polite">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
                Квота opencode-cli
              </span>
              <span
                className="text-xs font-mono-tech px-2 py-0.5 rounded border"
                style={{
                  color:
                    state.quota.status === "ok"
                      ? "var(--ok)"
                      : state.quota.status === "limit" || state.quota.status === "error"
                        ? "var(--err)"
                        : "var(--muted)",
                  borderColor:
                    state.quota.status === "ok"
                      ? "rgba(74, 222, 128, 0.3)"
                      : state.quota.status === "limit" || state.quota.status === "error"
                        ? "rgba(248, 113, 113, 0.35)"
                        : "var(--line)",
                  backgroundColor: "var(--bg)",
                }}
              >
                {state.quota.detail || "—"}
              </span>
            </div>
            <div className="flex items-center justify-between text-xs">
              <span style={{ color: "var(--faint)" }}>Проверка: {state.quota.checked_at || "—"}</span>
              <span
                className="font-mono-tech"
                style={{ color: state.quota.free_limit_flag ? "var(--err)" : "var(--faint)" }}
              >
                free-limit: {state.quota.free_limit_flag ? "обнаружен" : "чисто"}
              </span>
            </div>
            {state.quota.free_limit_flag && (
              <button
                type="button"
                onClick={onClearLimit}
                className="btn-tactile w-full py-1.5 text-xs font-medium border cursor-pointer"
                style={{
                  borderColor: "rgba(248, 113, 113, 0.4)",
                  color: "var(--err)",
                  backgroundColor: "rgba(248, 113, 113, 0.08)",
                }}
              >
                Сбросить флаг free-limit
              </button>
            )}
          </div>

          {/* Live Events */}
          <div className="flex-1 flex flex-col gap-2.5 min-h-[140px]">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
                События
              </span>
              <button
                type="button"
                onClick={onOpenLogs}
                className="text-xs cursor-pointer hover:underline"
                style={{ color: "var(--silver)" }}
              >
                Журнал →
              </button>
            </div>
            <ul className="space-y-1.5 text-xs font-mono-tech leading-relaxed overflow-hidden">
              <AnimatePresence initial={false}>
                {events.slice(0, 6).map((ev, i) => {
                  const col =
                    ev.tone === "ok"
                      ? "var(--ok)"
                      : ev.tone === "err"
                        ? "var(--err)"
                        : ev.tone === "accent"
                          ? "var(--text)"
                          : "var(--muted)";
                  return (
                    <motion.li
                      key={`${ev.ts}-${ev.tag}-${i}`}
                      initial={{ opacity: 0, y: -5 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.16 }}
                      className="flex items-baseline gap-2"
                    >
                      <span style={{ color: "var(--faint)", flexShrink: 0 }}>{ev.ts}</span>
                      <span style={{ color: col, flexShrink: 0 }}>{ev.tag}</span>
                      <span className="truncate" style={{ color: "var(--muted)" }} title={ev.text}>
                        {ev.text}
                      </span>
                    </motion.li>
                  );
                })}
              </AnimatePresence>
            </ul>
          </div>
        </section>
      </div>
    </div>
  );
}
