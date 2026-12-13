export interface ExitInfo {
  ip: string;
  block: string;
  colo: string;
  loc: string;
  warp: string;
  via: string;
  label?: string;
}

export interface LogEntry {
  ts: string;
  tag: string;
  text: string;
  tone: "ok" | "err" | "accent" | "muted";
}

export interface PathStatus {
  path: string;
  exists: boolean;
}

export interface AppSettings {
  max_tries: number;
  auto_launch_app: boolean;
  excluded_countries: string[];
}

export interface AppState {
  demo: boolean;
  mode: "auto" | "warp" | "vless";
  active_mode: "warp" | "vless";
  use_tun: boolean;
  is_root: boolean;
  status: "idle" | "connecting" | "rotating" | "connected" | "quota-exhausted" | "error";
  busy: boolean;
  attempt: { current: number; max: number };
  error: string;
  uptime_sec: number;
  latency_ms: number | null;
  exit: ExitInfo | null;
  quota: {
    status: string;
    detail: string;
    checked_at: string;
    free_limit_flag: boolean;
  };
  proxy_port: number;
  clash_port: number;
  settings: AppSettings;
  paths: Record<string, PathStatus>;
  recent_events: LogEntry[];
}

export interface ThroneNode {
  tag: string;
  name: string;
  country: string;
  proto: string;
  server: string;
  latency: number;
  live: boolean;
}

export interface NodesResponse {
  source: string;
  available: boolean;
  total: number;
  live_count: number;
  active_tag: string;
  nodes: ThroneNode[];
}

export interface HopEntry {
  url: string;
  scheme: string;
  endpoint: string;
  active: boolean;
}

export interface HopsResponse {
  path: string;
  count: number;
  hops: HopEntry[];
}

export interface LogsResponse {
  stream: string;
  path: string;
  lines: string[];
}

function getToken(): string {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="shlyuz-token"]');
  return meta?.content ?? "";
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export const api = {
  getState: () => apiRequest<AppState>("/api/state"),
  getNodes: () => apiRequest<NodesResponse>("/api/nodes"),
  getHops: () => apiRequest<HopsResponse>("/api/hops"),
  getLogs: (stream: string) => apiRequest<LogsResponse>(`/api/logs?stream=${encodeURIComponent(stream)}`),
  rotate: (nodeTag?: string) =>
    apiRequest<{ ok: boolean; busy: boolean }>("/api/rotate", {
      method: "POST",
      body: JSON.stringify(nodeTag ? { nodeTag } : {}),
    }),
  restart: () =>
    apiRequest<{ ok: boolean; busy: boolean }>("/api/restart", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  checkQuota: () =>
    apiRequest<{ ok: boolean; busy: boolean }>("/api/check", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  setMode: (payload: { mode?: "auto" | "warp" | "vless"; tun?: boolean }) =>
    apiRequest<{ ok: boolean; requires_pkexec?: boolean; command?: string }>("/api/mode", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  refresh: (target: "auto" | "hops" | "nodes" = "auto") =>
    apiRequest<{ ok: boolean; busy: boolean }>("/api/refresh", {
      method: "POST",
      body: JSON.stringify({ target }),
    }),
  clearLimit: () =>
    apiRequest<{ ok: boolean; cleared: boolean }>("/api/clear-limit", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  saveSettings: (settings: Partial<AppSettings>) =>
    apiRequest<{ ok: boolean; settings: AppSettings }>("/api/settings", {
      method: "POST",
      body: JSON.stringify(settings),
    }),
  stop: () =>
    apiRequest<{ ok: boolean }>("/api/stop", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  subscribeEvents: (onState: (s: AppState) => void, onLog: (l: LogEntry) => void): (() => void) => {
    const token = getToken();
    const url = token ? `/api/events?token=${encodeURIComponent(token)}` : "/api/events";
    const es = new EventSource(url);
    es.addEventListener("state", (ev) => {
      try {
        onState(JSON.parse((ev as MessageEvent).data) as AppState);
      } catch {
        // ignore malformed frames
      }
    });
    es.addEventListener("log", (ev) => {
      try {
        onLog(JSON.parse((ev as MessageEvent).data) as LogEntry);
      } catch {
        // ignore malformed frames
      }
    });
    return () => es.close();
  },
};
