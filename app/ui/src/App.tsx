import {
  Faders,
  Graph,
  ListBullets,
  Power,
  Pulse,
  TerminalWindow,
} from "@phosphor-icons/react";
import { MotionConfig, motion } from "motion/react";
import { useCallback, useEffect, useState } from "react";
import { api, type AppSettings, type AppState, type HopsResponse, type LogEntry, type NodesResponse } from "./api";
import { DeskView } from "./components/DeskView";
import { HopsView } from "./components/HopsView";
import { LogsView } from "./components/LogsView";
import { NodesView } from "./components/NodesView";
import { SettingsView } from "./components/SettingsView";

type TabId = "desk" | "nodes" | "hops" | "logs" | "settings";

const NAV_ITEMS: { id: TabId; label: string; icon: typeof Pulse }[] = [
  { id: "desk", label: "Пульт", icon: Pulse },
  { id: "nodes", label: "Ноды Throne VLESS", icon: Graph },
  { id: "hops", label: "Хопы WARP", icon: ListBullets },
  { id: "logs", label: "Журнал", icon: TerminalWindow },
  { id: "settings", label: "Настройки", icon: Faders },
];

function formatUptime(sec: number): string {
  const h = String(Math.floor(sec / 3600)).padStart(2, "0");
  const m = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

export function App() {
  const [tab, setTab] = useState<TabId>("desk");
  const [state, setState] = useState<AppState | null>(null);
  const [events, setEvents] = useState<LogEntry[]>([]);
  const [nodes, setNodes] = useState<NodesResponse | null>(null);
  const [hops, setHops] = useState<HopsResponse | null>(null);
  const [pkexecHint, setPkexecHint] = useState("");
  const [uptimeTick, setUptimeTick] = useState(0);

  const loadAux = useCallback(() => {
    api.getNodes().then(setNodes).catch(() => {});
    api.getHops().then(setHops).catch(() => {});
  }, []);

  useEffect(() => {
    api
      .getState()
      .then((s) => {
        setState(s);
        setEvents(s.recent_events || []);
        setUptimeTick(s.uptime_sec || 0);
      })
      .catch(() => {});
    loadAux();

    const unsub = api.subscribeEvents(
      (nextState) => {
        setState(nextState);
        setUptimeTick(nextState.uptime_sec || 0);
      },
      (logEntry) => {
        setEvents((prev) => [logEntry, ...prev].slice(0, 40));
      }
    );
    return unsub;
  }, [loadAux]);

  useEffect(() => {
    if (!state || state.status === "idle") return;
    const id = setInterval(() => setUptimeTick((v) => v + 1), 1000);
    return () => clearInterval(id);
  }, [state?.status]);

  const handleRotate = useCallback(() => {
    api.rotate().catch(() => {});
  }, []);

  const handleCheck = useCallback(() => {
    api.checkQuota().catch(() => {});
  }, []);

  const handleRestart = useCallback(() => {
    api.restart().catch(() => {});
  }, []);

  const handleMode = useCallback((mode: "auto" | "warp" | "vless") => {
    api.setMode({ mode }).catch(() => {});
  }, []);

  const handleToggleTun = useCallback(() => {
    if (!state) return;
    api
      .setMode({ tun: !state.use_tun })
      .then((res) => {
        if (res.requires_pkexec && res.command) {
          setPkexecHint(res.command);
        } else {
          setPkexecHint("");
        }
      })
      .catch(() => {});
  }, [state]);

  const handleRefresh = useCallback(
    (target: "auto" | "hops" | "nodes" = "auto") => {
      api
        .refresh(target)
        .then(() => setTimeout(loadAux, 1200))
        .catch(() => {});
    },
    [loadAux]
  );

  const handleStop = useCallback(() => {
    api.stop().catch(() => {});
  }, []);

  const handleSelectNode = useCallback((tag: string) => {
    api.setMode({ mode: "vless" }).then(() => api.rotate(tag)).catch(() => {});
    setTab("desk");
  }, []);

  const handleSaveSettings = useCallback((patch: Partial<AppSettings>) => {
    api.saveSettings(patch).catch(() => {});
  }, []);

  // EN / RU physical KeyboardEvent.code shortcuts
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const tag = (e.target as HTMLElement | null)?.tagName || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

      switch (e.code) {
        case "KeyR":
          e.preventDefault();
          handleRotate();
          break;
        case "KeyC":
          e.preventDefault();
          handleCheck();
          break;
        case "KeyX":
          e.preventDefault();
          handleRestart();
          break;
        case "KeyM": {
          e.preventDefault();
          const order: ("auto" | "warp" | "vless")[] = ["auto", "warp", "vless"];
          const cur = state?.mode ?? "auto";
          handleMode(order[(order.indexOf(cur) + 1) % order.length]);
          break;
        }
        case "KeyU":
          e.preventDefault();
          handleRefresh(tab === "hops" ? "hops" : tab === "nodes" ? "nodes" : "auto");
          break;
        case "KeyQ":
          e.preventDefault();
          handleStop();
          break;
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleRotate, handleCheck, handleRestart, handleMode, handleRefresh, handleStop, state?.mode, tab]);

  const activeTitle = NAV_ITEMS.find((i) => i.id === tab)?.label ?? "Пульт";
  const islandDotColor = !state || state.status === "idle"
    ? "var(--faint)"
    : state.status === "rotating" || state.status === "connecting"
      ? "var(--accent)"
      : state.status === "quota-exhausted" || state.status === "error"
        ? "var(--err)"
        : "var(--ok)";

  return (
    <MotionConfig reducedMotion="user">
      <div className="shlyuz-shell flex flex-col">
        <div className="noise-overlay" aria-hidden="true" />

        <div className="flex flex-1">
          {/* Left 56px Navigation Rail */}
          <aside
            aria-label="Навигация"
            className="w-14 shrink-0 flex flex-col items-center justify-between py-4 border-r"
            style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)" }}
          >
            <div className="flex flex-col items-center gap-5 w-full">
              <div
                className="w-9 h-9 rounded-[10px] flex items-center justify-center border"
                style={{ borderColor: "var(--line)", backgroundColor: "var(--bg)" }}
                title="Шлюз (shlyuz)"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#E0A458" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M9 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h4" />
                  <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
                  <path d="M8 12h8" />
                  <path d="m13 9 3 3-3 3" />
                </svg>
              </div>

              <nav className="flex flex-col items-center gap-1 w-full">
                {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
                  const active = tab === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      title={label}
                      aria-label={label}
                      aria-current={active ? "page" : undefined}
                      onClick={() => {
                        setTab(id);
                        if (id === "nodes" || id === "hops") loadAux();
                      }}
                      className="relative w-10 h-9 rounded-[10px] flex items-center justify-center transition-colors cursor-pointer"
                      style={{
                        color: active ? "var(--text)" : "var(--muted)",
                        backgroundColor: active ? "var(--raised)" : "transparent",
                      }}
                    >
                      {active && (
                        <motion.span
                          layoutId="rail-indicator"
                          transition={{ type: "spring", stiffness: 100, damping: 20 }}
                          className="absolute -left-2 w-[2px] h-7 rounded-r"
                          style={{ backgroundColor: "var(--accent)" }}
                        />
                      )}
                      <Icon size={19} weight={active ? "bold" : "regular"} />
                    </button>
                  );
                })}
              </nav>
            </div>

            <button
              type="button"
              onClick={handleStop}
              title="Остановить шлюз (Q / Й)"
              aria-label="Остановить шлюз"
              className="btn-tactile w-10 h-9 flex items-center justify-center border cursor-pointer"
              style={{ borderColor: "var(--line)", color: "var(--muted)", backgroundColor: "var(--bg)" }}
            >
              <Power size={17} />
            </button>
          </aside>

          {/* Main Area */}
          <div className="flex-1 min-w-0 flex flex-col">
            <header
              className="px-6 py-3 flex flex-wrap items-center justify-between gap-3 border-b"
              style={{ borderColor: "var(--line)" }}
            >
              <div className="flex items-baseline gap-3">
                <h1 className="text-[20px] font-semibold tracking-tight leading-none" style={{ color: "var(--text)" }}>
                  {activeTitle}
                </h1>
                {state?.demo && (
                  <span
                    className="text-xs font-mono-tech px-2 py-0.5 rounded border"
                    style={{ color: "var(--muted)", borderColor: "var(--line)", backgroundColor: "var(--surface)" }}
                  >
                    DEMO
                  </span>
                )}
              </div>

              {/* Dynamic Island */}
              <motion.div
                layout
                transition={{ type: "spring", stiffness: 100, damping: 20 }}
                className="glass-island rounded-full px-3.5 py-1.5 flex items-center gap-2.5 text-xs font-mono-tech"
                aria-live="polite"
              >
                <span
                  className={`w-2 h-2 rounded-full ${state?.status === "connected" ? "dot-connected" : ""}`}
                  style={{ backgroundColor: islandDotColor }}
                />
                <span style={{ color: "var(--text)" }}>
                  {state
                    ? `${state.active_mode.toUpperCase()} · ${state.use_tun ? "TUN sb-ocwarp" : `proxy :${state.proxy_port}`}`
                    : "Подключение..."}
                </span>
                <span style={{ color: "var(--faint)" }}>|</span>
                <span style={{ color: "var(--muted)" }}>
                  {!state || state.status === "idle"
                    ? "Остановлен"
                    : state.status === "rotating"
                      ? `Ротация ${state.attempt.current}/${state.attempt.max}`
                      : state.status === "quota-exhausted"
                        ? "Лимит исчерпан"
                        : formatUptime(uptimeTick)}
                </span>
              </motion.div>

              <div className="hidden sm:flex items-center gap-2 text-xs font-mono-tech" style={{ color: "var(--faint)" }}>
                <span>shlyuz v1.0</span>
              </div>
            </header>

            {!state ? (
              <div className="p-8 space-y-4">
                <div className="skeleton-box h-10 w-80" />
                <div className="skeleton-box h-32 w-full" />
              </div>
            ) : tab === "desk" ? (
              <DeskView
                state={state}
                events={events}
                pkexecHint={pkexecHint}
                onRotate={handleRotate}
                onCheckQuota={handleCheck}
                onRestart={handleRestart}
                onModeChange={handleMode}
                onToggleTun={handleToggleTun}
                onClearLimit={() => api.clearLimit().catch(() => {})}
                onOpenLogs={() => setTab("logs")}
              />
            ) : tab === "nodes" ? (
              <NodesView
                data={nodes}
                loading={state.busy}
                onSweep={() => handleRefresh("nodes")}
                onSelectNode={handleSelectNode}
              />
            ) : tab === "hops" ? (
              <HopsView data={hops} busy={state.busy} onRefreshHops={() => handleRefresh("hops")} />
            ) : tab === "logs" ? (
              <LogsView />
            ) : (
              <SettingsView state={state} onSave={handleSaveSettings} />
            )}
          </div>
        </div>
      </div>
    </MotionConfig>
  );
}
