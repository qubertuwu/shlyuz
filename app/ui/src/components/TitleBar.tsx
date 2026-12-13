import { Minus, Square, TrayArrowDown, X } from "@phosphor-icons/react";
import { sendWindowAction, type AppState } from "../api";

interface TitleBarProps {
  state: AppState | null;
}

function getCapsuleLabel(state: AppState | null): string {
  if (!state || state.status === "idle") return "Отключено";
  if (state.status === "connecting") return "Подключение...";
  if (state.status === "rotating") {
    return `Подбор ${state.attempt.current}/${state.attempt.max}`;
  }
  if (state.status === "error") return "Ошибка туннеля";
  if (state.status === "quota-exhausted") return "Лимит квоты";
  if (state.exit) {
    return `${state.active_mode.toUpperCase()} · ${state.exit.loc} · ${state.exit.ip}`;
  }
  return "Подключено";
}

export function TitleBar({ state }: TitleBarProps) {
  const isConn = state?.status === "connected";
  const isRot = state?.status === "rotating" || state?.status === "connecting";
  const isErr = state?.status === "error" || state?.status === "quota-exhausted";

  const dotColor = isConn ? "var(--ok)" : isErr ? "var(--err)" : isRot ? "var(--text)" : "var(--faint)";

  return (
    <header
      className="h-10 shrink-0 px-3.5 flex items-center justify-between border-b select-none"
      style={{ backgroundColor: "var(--sidebar)", borderColor: "var(--line)" }}
      onMouseDown={(e) => {
        if ((e.target as HTMLElement).closest("button")) return;
        if (e.button === 0) sendWindowAction("drag");
      }}
      onDoubleClick={(e) => {
        if ((e.target as HTMLElement).closest("button")) return;
        sendWindowAction("maximize");
      }}
    >
      {/* Left: Brand */}
      <div className="flex items-center gap-2.5">
        <div
          className="w-6 h-6 rounded-[7px] flex items-center justify-center border"
          style={{ borderColor: "var(--line-strong)", backgroundColor: "var(--bg)" }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#F4F4F6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M9 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h4" stroke="#848492" />
            <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" stroke="#848492" />
            <path d="M8 12h8" />
            <path d="m13 9 3 3-3 3" />
          </svg>
        </div>
        <span className="text-[13px] font-semibold tracking-tight" style={{ color: "var(--text)" }}>
          Shluz
        </span>
        <span
          className="text-[11px] font-mono-tech px-1.5 py-0.5 rounded border"
          style={{ color: "var(--faint)", borderColor: "var(--line)", backgroundColor: "var(--bg)" }}
        >
          v{state?.version ?? "2.0"}
        </span>
        {state?.demo && (
          <span
            className="text-[11px] font-mono-tech px-1.5 py-0.5 rounded border"
            style={{ color: "var(--silver)", borderColor: "var(--line-strong)", backgroundColor: "var(--raised)" }}
          >
            DEMO
          </span>
        )}
      </div>

      {/* Center: Compact live status capsule */}
      <div
        className="hidden sm:flex items-center gap-2 px-3 py-1 rounded-full border text-xs font-mono-tech"
        style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)" }}
      >
        <span
          className={`w-1.5 h-1.5 rounded-full ${isConn ? "dot-live" : ""}`}
          style={{ backgroundColor: dotColor }}
        />
        <span style={{ color: isErr ? "var(--err)" : "var(--silver)" }}>
          {getCapsuleLabel(state)}
        </span>
      </div>

      {/* Right: Frameless Window Controls */}
      <div className="flex items-center gap-1">
        <button
          type="button"
          title="Свернуть в системный трей"
          aria-label="Свернуть в трей"
          onClick={() => sendWindowAction("tray")}
          className="w-7 h-7 rounded-[7px] flex items-center justify-center transition-colors hover:bg-[#1B1B21] cursor-pointer"
          style={{ color: "var(--muted)" }}
        >
          <TrayArrowDown size={14} />
        </button>
        <button
          type="button"
          title="Свернуть"
          aria-label="Свернуть"
          onClick={() => sendWindowAction("minimize")}
          className="w-7 h-7 rounded-[7px] flex items-center justify-center transition-colors hover:bg-[#1B1B21] cursor-pointer"
          style={{ color: "var(--muted)" }}
        >
          <Minus size={14} />
        </button>
        <button
          type="button"
          title="Развернуть"
          aria-label="Развернуть"
          onClick={() => sendWindowAction("maximize")}
          className="w-7 h-7 rounded-[7px] flex items-center justify-center transition-colors hover:bg-[#1B1B21] cursor-pointer"
          style={{ color: "var(--muted)" }}
        >
          <Square size={12} />
        </button>
        <button
          type="button"
          title="Закрыть окно"
          aria-label="Закрыть"
          onClick={() => sendWindowAction("close")}
          className="w-7 h-7 rounded-[7px] flex items-center justify-center transition-colors hover:bg-[#2E1A1C] hover:text-[#F87171] cursor-pointer"
          style={{ color: "var(--muted)" }}
        >
          <X size={14} />
        </button>
      </div>
    </header>
  );
}
