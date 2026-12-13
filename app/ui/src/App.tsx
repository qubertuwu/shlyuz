import {
  ArrowSquareOut,
  Check,
  Copy,
  Faders,
  GlobeHemisphereWest,
  ListBullets,
  Pulse,
  TerminalWindow,
} from "@phosphor-icons/react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useCallback, useEffect, useState } from "react";
import {
  api,
  type AppSettings,
  type AppState,
  type HopsResponse,
  type LogEntry,
  type MetricsPayload,
  type NodesResponse,
  type SubscriptionsResponse,
} from "./api";
import { HopsView } from "./components/HopsView";
import { LogsView } from "./components/LogsView";
import { NodesView } from "./components/NodesView";
import { OverviewView } from "./components/OverviewView";
import { SettingsView } from "./components/SettingsView";
import { TitleBar } from "./components/TitleBar";

type TabId = "overview" | "nodes" | "hops" | "logs" | "settings";

export function App() {
  const [tab, setTab] = useState<TabId>("overview");
  const [state, setState] = useState<AppState | null>(null);
  const [metrics, setMetrics] = useState<MetricsPayload | null>(null);
  const [events, setEvents] = useState<LogEntry[]>([]);
  const [nodes, setNodes] = useState<NodesResponse | null>(null);
  const [subscriptions, setSubscriptions] = useState<SubscriptionsResponse | null>(null);
  const [hops, setHops] = useState<HopsResponse | null>(null);
  const [pkexecHint, setPkexecHint] = useState("");
  const [uptimeTick, setUptimeTick] = useState(0);
  const [copiedDock, setCopiedDock] = useState(false);

  const loadAux = useCallback(() => {
    api.getNodes().then(setNodes).catch(() => {});
    api.getSubscriptions().then(setSubscriptions).catch(() => {});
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
    api.getMetrics().then(setMetrics).catch(() => {});
    loadAux();

    const unsub = api.subscribeEvents(
      (nextState) => {
        setState(nextState);
        setUptimeTick(nextState.uptime_sec || 0);
      },
      (logEntry) => {
        setEvents((prev) => [logEntry, ...prev].slice(0, 40));
      },
      (nextMetrics) => {
        setMetrics(nextMetrics);
      },
      (nextNodes) => {
        setNodes(nextNodes);
      },
      (nextSubs) => {
        setSubscriptions(nextSubs);
      }
    );
    return unsub;
  }, [loadAux]);

  useEffect(() => {
    if (!state || state.status === "idle" || state.status === "error") return;
    const id = setInterval(() => setUptimeTick((v) => v + 1), 1000);
    return () => clearInterval(id);
  }, [state?.status]);

  const handleRotate = useCallback(() => {
    api.rotate().catch(() => {});
  }, []);
  const handleStop = useCallback(() => {
    api.stop().catch(() => {});
  }, []);
  const handleTogglePower = useCallback(() => {
    if (!state) return;
    if (state.status === "connecting" || state.status === "rotating" || state.busy) {
      handleStop();
      return;
    }
    if (state.status === "idle" || state.status === "error") handleRotate();
    else handleStop();
  }, [state, handleRotate, handleStop]);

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
        if (res.requires_pkexec && res.command) setPkexecHint(res.command);
        else setPkexecHint("");
      })
      .catch(() => {});
  }, [state]);

  const handleRefresh = useCallback(
    (target: "auto" | "hops" | "nodes" = "auto") => {
      if (target === "nodes") {
        api.checkNodes().then(() => setTimeout(loadAux, 700)).catch(() => {});
        return;
      }
      api.refresh(target).then(() => setTimeout(loadAux, 900)).catch(() => {});
    },
    [loadAux]
  );

  const handleCheckNodes = useCallback(
    (subId?: string, tags?: string[]) => {
      api
        .checkNodes({ ...(subId ? { sub_id: subId } : {}), ...(tags ? { tags } : {}) })
        .then(() => setTimeout(loadAux, 700))
        .catch(() => {});
    },
    [loadAux]
  );

  const handleSelectNode = useCallback((tag: string) => {
    api
      .setMode({ mode: "vless" })
      .then(() => api.rotate(tag))
      .catch(() => {});
    setTab("overview");
  }, []);

  const handleConnectFastest = useCallback((subId?: string) => {
    api
      .connectFastest(subId)
      .then((res) => {
        if (res.ok) setTab("overview");
      })
      .catch(() => {});
  }, []);

  const handleToggleFavorite = useCallback(
    (tag: string, favorite: boolean) => {
      api
        .toggleFavorite(tag, favorite)
        .then(() => loadAux())
        .catch(() => {});
    },
    [loadAux]
  );

  const handleSaveSettings = useCallback((patch: Partial<AppSettings>) => {
    api.saveSettings(patch).catch(() => {});
  }, []);

  // EN / RU physical KeyboardEvent.code shortcuts with strict editable-field guard
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      const tag = el?.tagName || "";
      if (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        el?.isContentEditable ||
        el?.getAttribute("role") === "textbox"
      ) {
        return;
      }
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

  const navItems: { id: TabId; label: string; icon: typeof Pulse; badge?: number }[] = [
    { id: "overview", label: "Обзор", icon: Pulse },
    { id: "nodes", label: "Серверы", icon: GlobeHemisphereWest, badge: nodes?.live_count },
    { id: "hops", label: "WARP Хопы", icon: ListBullets, badge: hops?.count },
    { id: "logs", label: "Журнал", icon: TerminalWindow },
    { id: "settings", label: "Настройки", icon: Faders },
  ];

  const handleCopyDockProxy = () => {
    const port = state?.proxy_port ?? 10808;
    navigator.clipboard?.writeText(`http://127.0.0.1:${port}`).catch(() => {});
    setCopiedDock(true);
    setTimeout(() => setCopiedDock(false), 1200);
  };

  return (
    <MotionConfig reducedMotion="user">
      <div className="shluz-app flex flex-col">
        <TitleBar state={state} />

        {/* Compact Narrow-Viewport Navigation (< 768px) */}
        <nav
          aria-label="Навигация"
          className="flex md:hidden items-center gap-1 px-2.5 py-2 border-b overflow-x-auto shrink-0"
          style={{ backgroundColor: "var(--sidebar)", borderColor: "var(--line)" }}
        >
          {navItems.map(({ id, label, icon: Icon }) => {
            const active = tab === id;
            return (
              <button
                key={id}
                type="button"
                aria-current={active ? "page" : undefined}
                onClick={() => {
                  setTab(id);
                  if (id === "nodes" || id === "hops") loadAux();
                }}
                className="px-2.5 py-1.5 rounded-[8px] text-xs font-medium flex items-center gap-1.5 whitespace-nowrap border cursor-pointer transition-colors"
                style={{
                  backgroundColor: active ? "var(--raised)" : "transparent",
                  borderColor: active ? "var(--line-strong)" : "transparent",
                  color: active ? "var(--text)" : "var(--muted)",
                }}
              >
                <Icon size={14} weight={active ? "bold" : "regular"} />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="flex flex-1 min-h-0">
          {/* Desktop Monochrome Graphite Sidebar */}
          <aside
            aria-label="Навигация"
            className="w-[214px] shrink-0 hidden md:flex flex-col justify-between p-3 border-r"
            style={{ backgroundColor: "var(--sidebar)", borderColor: "var(--line)" }}
          >
            <nav className="space-y-1">
              {navItems.map(({ id, label, icon: Icon, badge }) => {
                const active = tab === id;
                return (
                  <button
                    key={id}
                    type="button"
                    aria-current={active ? "page" : undefined}
                    onClick={() => {
                      setTab(id);
                      if (id === "nodes" || id === "hops") loadAux();
                    }}
                    className="relative w-full px-3 py-2 rounded-[9px] text-[13px] font-medium flex items-center justify-between transition-colors cursor-pointer"
                    style={{ color: active ? "var(--text)" : "var(--muted)" }}
                  >
                    {active && (
                      <motion.span
                        layoutId="shluz-nav-pill"
                        transition={{ type: "spring", stiffness: 280, damping: 28 }}
                        className="absolute inset-0 rounded-[9px] border -z-0"
                        style={{ backgroundColor: "var(--raised)", borderColor: "var(--line-strong)" }}
                      />
                    )}
                    <span className="relative z-10 flex items-center gap-2.5">
                      <Icon size={16} weight={active ? "bold" : "regular"} />
                      <span>{label}</span>
                    </span>
                    {typeof badge === "number" && badge > 0 && (
                      <span
                        className="relative z-10 text-[11px] font-mono-tech px-1.5 py-0.2 rounded"
                        style={{ backgroundColor: "var(--bg)", color: active ? "var(--text)" : "var(--faint)" }}
                      >
                        {badge}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>

            {/* Bottom Dock: Local Endpoints + Launch OpenCode */}
            <div
              className="p-3 rounded-[11px] border space-y-2.5"
              style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)" }}
            >
              <div className="space-y-1.5 text-[11px] font-mono-tech">
                <div className="flex items-center justify-between gap-1">
                  <span style={{ color: "var(--faint)" }}>Proxy</span>
                  <button
                    type="button"
                    onClick={handleCopyDockProxy}
                    title="Копировать адрес прокси"
                    aria-label="Копировать адрес прокси"
                    className="inline-flex items-center gap-1 cursor-pointer hover:underline"
                    style={{ color: copiedDock ? "var(--ok)" : "var(--silver)" }}
                  >
                    <span>127.0.0.1:{state?.proxy_port ?? 10808}</span>
                    {copiedDock ? <Check size={11} /> : <Copy size={11} />}
                  </button>
                </div>
                <div className="flex items-center justify-between">
                  <span style={{ color: "var(--faint)" }}>Core API</span>
                  <span style={{ color: "var(--silver)" }}>127.0.0.1:{state?.core_api_port ?? 9091}</span>
                </div>
              </div>

              <button
                type="button"
                onClick={() => api.launchOpenCode().catch(() => {})}
                className="btn-tactile w-full py-1.5 px-2.5 text-xs font-medium border flex items-center justify-center gap-1.5 cursor-pointer hover:bg-[#1B1B21]"
                style={{ backgroundColor: "var(--surface)", borderColor: "var(--line-strong)", color: "var(--text)" }}
              >
                <ArrowSquareOut size={14} />
                <span>Открыть OpenCode</span>
              </button>
            </div>
          </aside>

          {/* Scrollable Content Viewport with Smooth Tab Transitions */}
          <main className="flex-1 min-w-0 overflow-y-auto overflow-x-hidden">
            {!state ? (
              <div className="p-6 space-y-4">
                <div className="skeleton-box h-32 w-full" />
                <div className="skeleton-box h-36 w-full" />
              </div>
            ) : (
              <AnimatePresence mode="wait" initial={false}>
                <motion.div
                  key={tab}
                  data-testid="tab-panel"
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.14, ease: [0.22, 1, 0.36, 1] }}
                  className="h-full"
                >
                  {tab === "overview" ? (
                    <OverviewView
                      state={state}
                      metrics={metrics}
                      nodes={nodes}
                      events={events}
                      uptimeSec={uptimeTick}
                      pkexecHint={pkexecHint}
                      onTogglePower={handleTogglePower}
                      onCancel={handleStop}
                      onRotate={handleRotate}
                      onSelectNode={handleSelectNode}
                      onConnectFastest={() => handleConnectFastest()}
                      onCheckQuota={handleCheck}
                      onRestart={handleRestart}
                      onModeChange={handleMode}
                      onToggleTun={handleToggleTun}
                      onClearLimit={() => api.clearLimit().catch(() => {})}
                      onOpenNodes={() => {
                        setTab("nodes");
                        loadAux();
                      }}
                      onOpenLogs={() => setTab("logs")}
                    />
                  ) : tab === "nodes" ? (
                    <NodesView
                      data={nodes}
                      subscriptions={subscriptions}
                      loading={state.busy}
                      onCheckNodes={handleCheckNodes}
                      onSelectNode={handleSelectNode}
                      onConnectFastest={handleConnectFastest}
                      onToggleFavorite={handleToggleFavorite}
                      onReload={loadAux}
                    />
                  ) : tab === "hops" ? (
                    <HopsView data={hops} busy={state.busy} onRefreshHops={() => handleRefresh("hops")} />
                  ) : tab === "logs" ? (
                    <LogsView />
                  ) : (
                    <SettingsView state={state} onSave={handleSaveSettings} onReload={loadAux} />
                  )}
                </motion.div>
              </AnimatePresence>
            )}
          </main>
        </div>
      </div>
    </MotionConfig>
  );
}
