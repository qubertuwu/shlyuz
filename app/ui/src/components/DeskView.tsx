import { ArrowsClockwise, CheckCircle, Play, WarningCircle } from "@phosphor-icons/react";
import { AnimatePresence, motion } from "motion/react";
import type { AppState, LogEntry } from "../api";
import { RouteTopology } from "./RouteTopology";
import { SplitFlapIP } from "./SplitFlapIP";

interface DeskViewProps {
  state: AppState;
  events: LogEntry[];
  pkexecHint: string;
  onRotate: () => void;
  onCheckQuota: () => void;
  onRestart: () => void;
  onModeChange: (mode: "auto" | "warp" | "vless") => void;
  onToggleTun: () => void;
  onClearLimit: () => void;
  onOpenLogs: () => void;
}

export function DeskView({
  state,
  events,
  pkexecHint,
  onRotate,
  onCheckQuota,
  onRestart,
  onModeChange,
  onToggleTun,
  onClearLimit,
  onOpenLogs,
}: DeskViewProps) {
  const isIdle = state.status === "idle";
  const isRot = state.status === "rotating" || state.status === "connecting";
  const isLimit = state.status === "quota-exhausted";
  const isError = state.status === "error";

  const statusColor = isIdle
    ? "var(--faint)"
    : isRot
      ? "var(--accent)"
      : isLimit || isError
        ? "var(--err)"
        : "var(--ok)";

  const statusLabel = isIdle
    ? "Остановлен"
    : state.status === "connecting"
      ? "Подключение..."
      : state.status === "rotating"
        ? `Ротация ${state.attempt.current}/${state.attempt.max}`
        : isLimit
          ? "Лимит исчерпан"
          : isError
            ? "Ошибка подключения"
            : "Подключено";

  return (
    <main className="flex-1 desk-grid">
      {/* Left column: Status + Split-Flap IP + Route SVG + Actions */}
      <section className="p-6 lg:p-7 flex flex-col justify-between gap-6">
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5" aria-live="polite">
              <span
                className={`w-2.5 h-2.5 rounded-full ${state.status === "connected" ? "dot-connected" : ""}`}
                style={{ backgroundColor: statusColor }}
              />
              <span className="text-sm font-medium" style={{ color: statusColor }}>
                {statusLabel}
              </span>
            </div>
            <div className="flex items-center gap-2 text-xs font-mono-tech" style={{ color: "var(--muted)" }}>
              <span>Clash API</span>
              <span style={{ color: "var(--text)" }}>127.0.0.1:{state.clash_port}</span>
            </div>
          </div>

          {isError && state.error && (
            <div
              className="px-3.5 py-2.5 rounded-[10px] border text-xs flex items-start gap-2.5"
              style={{
                borderColor: "rgba(224, 108, 95, 0.4)",
                backgroundColor: "rgba(224, 108, 95, 0.08)",
                color: "var(--err)",
              }}
              role="alert"
            >
              <WarningCircle size={16} weight="bold" className="shrink-0 mt-0.5" />
              <span>{state.error}</span>
            </div>
          )}

          <div className="space-y-2.5">
            <div className="text-xs uppercase tracking-wider" style={{ color: "var(--faint)" }}>
              Внешний выходной адрес
            </div>

            {state.status === "connecting" ? (
              <div className="py-1" aria-busy="true">
                <div className="skeleton-box h-9 w-72" />
              </div>
            ) : (
              <SplitFlapIP value={state.exit?.ip || "—"} />
            )}

            <div className="flex flex-wrap items-center gap-2.5 pt-1 text-xs font-mono-tech">
              <span
                className="px-2.5 py-1 rounded-[8px] border font-medium"
                style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
              >
                {state.exit ? `${state.exit.loc || "--"} · ${state.exit.colo || "--"}` : "—"}
              </span>
              <span
                className="px-2.5 py-1 rounded-[8px] border"
                style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--muted)" }}
              >
                {state.latency_ms ? `${state.latency_ms} ms` : "—"}
              </span>
              <span
                className="px-2.5 py-1 rounded-[8px] border truncate max-w-full"
                style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--muted)" }}
              >
                {state.exit
                  ? `via ${state.exit.via}${state.exit.label && state.exit.label !== state.exit.via ? ` · ${state.exit.label}` : ""}`
                  : "Нажмите «Запустить» или R для старта туннеля"}
              </span>
            </div>
          </div>
        </div>

        <RouteTopology state={state} />

        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={state.busy}
              onClick={onRotate}
              className="btn-tactile btn-accent px-4 py-2.5 text-sm font-semibold flex items-center gap-2.5 cursor-pointer disabled:opacity-60"
              style={{ backgroundColor: "var(--accent)", color: "#0E0F11" }}
            >
              {isIdle ? <Play size={16} weight="bold" /> : <ArrowsClockwise size={16} weight="bold" />}
              <span>{isIdle ? "Запустить туннель" : "Сменить IP"}</span>
              <kbd className="keycap font-mono-tech">R</kbd>
            </button>

            <button
              type="button"
              disabled={state.busy || isIdle}
              onClick={onCheckQuota}
              className="btn-tactile px-3.5 py-2.5 text-sm font-medium border flex items-center gap-2 cursor-pointer disabled:opacity-50"
              style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
            >
              <CheckCircle size={16} />
              <span>Проверить квоту</span>
              <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>C</kbd>
            </button>

            <button
              type="button"
              disabled={state.busy}
              onClick={onRestart}
              className="btn-tactile px-3.5 py-2.5 text-sm font-medium border flex items-center gap-2 cursor-pointer disabled:opacity-50"
              style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
            >
              <span>Сменить и перезапустить</span>
              <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>X</kbd>
            </button>
          </div>

          <div className="text-xs flex flex-wrap items-center gap-x-4 gap-y-1" style={{ color: "var(--faint)" }}>
            <span>Клавиши (EN / RU):</span>
            <span className="font-mono-tech">R/К · C/С · X/Ч · M/Ь режим · U/Г обновить · Q/Й стоп</span>
          </div>
        </div>
      </section>

      {/* Right column: Strictly 1px divide-y, no card boxes */}
      <aside className="desk-right border-l flex flex-col divide-y" style={{ borderColor: "var(--line)" }}>
        {/* Backend Mode */}
        <div className="p-5 space-y-3" style={{ borderColor: "var(--line)" }}>
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
              Режим транспорта
            </span>
            <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>M</kbd>
          </div>

          <div
            className="grid grid-cols-3 p-1 rounded-[10px] border relative"
            style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)" }}
            role="radiogroup"
            aria-label="Режим транспорта"
          >
            {(["auto", "warp", "vless"] as const).map((m) => {
              const active = state.mode === m;
              return (
                <button
                  key={m}
                  type="button"
                  onClick={() => onModeChange(m)}
                  className="relative py-1.5 text-xs font-medium rounded-[7px] cursor-pointer z-10 transition-colors"
                  style={{ color: active ? "var(--accent)" : "var(--muted)" }}
                >
                  {active && (
                    <motion.span
                      layoutId="mode-pill"
                      transition={{ type: "spring", stiffness: 100, damping: 20 }}
                      className="absolute inset-0 rounded-[7px] -z-10"
                      style={{ backgroundColor: "var(--raised)" }}
                    />
                  )}
                  {m === "auto" ? "Auto" : m.toUpperCase()}
                </button>
              );
            })}
          </div>
          <div className="text-xs" style={{ color: "var(--faint)" }}>
            {state.active_mode === "warp"
              ? "WARP (usque v4.2): ротация зарубежных хопов из hops.txt"
              : "VLESS / Reality: чтение локальной базы профилей + прозвон через Clash API"}
          </div>
        </div>

        {/* TUN Toggle */}
        <div className="p-5 space-y-2.5" style={{ borderColor: "var(--line)" }}>
          <div className="flex items-start justify-between gap-4">
            <div className="space-y-1">
              <div className="text-sm font-medium" style={{ color: "var(--text)" }}>
                TUN-изоляция (sb-ocwarp)
              </div>
              <div className="text-xs leading-relaxed" style={{ color: "var(--faint)" }}>
                {state.use_tun
                  ? "Активно: перехват процессов OpenCode на уровне ядра."
                  : `Выключено: локальный прокси :${state.proxy_port}. Нужен pkexec для TUN.`}
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={state.use_tun}
              aria-label="TUN-изоляция"
              onClick={onToggleTun}
              className="w-11 h-6 rounded-full p-0.5 border shrink-0 transition-colors cursor-pointer"
              style={{
                backgroundColor: state.use_tun ? "rgba(224, 164, 88, 0.18)" : "var(--surface)",
                borderColor: state.use_tun ? "var(--accent)" : "var(--line)",
              }}
            >
              <span
                className="block rounded-full transition-transform duration-150"
                style={{
                  width: 18,
                  height: 18,
                  backgroundColor: state.use_tun ? "var(--accent)" : "var(--muted)",
                  transform: state.use_tun ? "translateX(20px)" : "translateX(0)",
                }}
              />
            </button>
          </div>
          {pkexecHint && (
            <div
              className="p-2.5 rounded-[8px] border text-xs font-mono-tech break-all"
              style={{ borderColor: "var(--line)", backgroundColor: "var(--surface)", color: "var(--muted)" }}
            >
              Для TUN запустите с правами root: <span style={{ color: "var(--accent)" }}>{pkexecHint}</span>
            </div>
          )}
        </div>

        {/* Quota */}
        <div className="p-5 space-y-2.5" style={{ borderColor: "var(--line)" }} aria-live="polite">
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
                      : "var(--faint)",
                borderColor:
                  state.quota.status === "ok"
                    ? "rgba(109, 190, 140, 0.35)"
                    : state.quota.status === "limit" || state.quota.status === "error"
                      ? "rgba(224, 108, 95, 0.45)"
                      : "var(--line)",
              }}
            >
              {state.quota.detail || "—"}
            </span>
          </div>

          {state.busy && state.status !== "rotating" ? (
            <div className="space-y-2 py-1" aria-busy="true">
              <div className="skeleton-box h-3.5 w-full" />
              <div className="skeleton-box h-3.5 w-3/4" />
            </div>
          ) : (
            <div className="space-y-1.5 text-xs">
              <div className="flex items-center justify-between">
                <span style={{ color: "var(--faint)" }}>Последняя проверка</span>
                <span className="font-mono-tech" style={{ color: "var(--muted)" }}>
                  {state.quota.checked_at || "—"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span style={{ color: "var(--faint)" }}>drafts.sqlite (free-limit)</span>
                <span
                  className="font-mono-tech"
                  style={{ color: state.quota.free_limit_flag ? "var(--err)" : "var(--muted)" }}
                >
                  {state.quota.free_limit_flag ? "обнаружен" : "чисто"}
                </span>
              </div>
              {state.quota.free_limit_flag && (
                <button
                  type="button"
                  onClick={onClearLimit}
                  className="btn-tactile mt-1.5 w-full py-1.5 text-xs font-medium border cursor-pointer"
                  style={{
                    borderColor: "rgba(224, 108, 95, 0.45)",
                    color: "var(--err)",
                    backgroundColor: "rgba(224, 108, 95, 0.08)",
                  }}
                >
                  Сбросить флаг free-limit
                </button>
              )}
            </div>
          )}
        </div>

        {/* Live Event Stream */}
        <div className="p-5 flex-1 flex flex-col gap-3 min-h-[210px]" style={{ borderColor: "var(--line)" }}>
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
              Поток событий
            </span>
            <button
              type="button"
              onClick={onOpenLogs}
              className="text-xs cursor-pointer hover:underline"
              style={{ color: "var(--accent)" }}
            >
              Весь журнал →
            </button>
          </div>
          <ul className="space-y-1.5 text-xs font-mono-tech leading-relaxed overflow-hidden">
            <AnimatePresence initial={false}>
              {events.slice(0, 8).map((ev, i) => {
                const tagColor =
                  ev.tone === "ok"
                    ? "var(--ok)"
                    : ev.tone === "err"
                      ? "var(--err)"
                      : ev.tone === "accent"
                        ? "var(--accent)"
                        : "var(--muted)";
                return (
                  <motion.li
                    key={`${ev.ts}-${ev.tag}-${ev.text.slice(0, 20)}-${i}`}
                    initial={{ opacity: 0, y: -8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                    className="flex items-baseline gap-2"
                  >
                    <span style={{ color: "var(--faint)", flexShrink: 0 }}>{ev.ts}</span>
                    <span style={{ color: tagColor, flexShrink: 0 }}>{ev.tag}</span>
                    <span className="truncate" style={{ color: "var(--muted)" }} title={ev.text}>
                      {ev.text}
                    </span>
                  </motion.li>
                );
              })}
            </AnimatePresence>
          </ul>
        </div>
      </aside>
    </main>
  );
}
