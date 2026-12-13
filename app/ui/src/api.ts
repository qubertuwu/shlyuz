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
  minimize_to_tray: boolean;
  notifications: boolean;
  autostart: boolean;
  auto_connect: boolean;
  auto_reset_quota: boolean;
  last_mode?: "auto" | "warp" | "vless";
  last_node_tag?: string;
  favorite_tags: string[];
  excluded_countries: string[];
}

export interface AppState {
  app_name: string;
  version: string;
  demo: boolean;
  native_window: boolean;
  mode: "auto" | "warp" | "vless";
  active_mode: "warp" | "vless";
  active_tag: string;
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
  core_api_port: number;
  settings: AppSettings;
  paths: Record<string, PathStatus>;
  recent_events: LogEntry[];
}

export interface MetricPoint {
  t: number;
  down_kbps: number;
  up_kbps: number;
  ping_ms: number;
}

export interface MetricsPayload {
  current: MetricPoint;
  total_down_bytes: number;
  total_up_bytes: number;
  history: MetricPoint[];
}

export interface NodeHealth {
  status: "unchecked" | "checking" | "ok" | "timeout" | "error";
  latency_ms: number | null;
  checked_at: string | null;
  error: string;
}

export interface VlessNode {
  tag: string;
  name: string;
  country: string;
  proto: string;
  server: string;
  latency: number;
  live: boolean;
  favorite: boolean;
  source_type: "subscription" | "manual" | "local";
  sub_id?: string;
  sub_name?: string;
  health?: NodeHealth;
}

export interface NodesResponse {
  source: string;
  available: boolean;
  total: number;
  live_count: number;
  active_tag: string;
  subscriptions_count?: number;
  nodes: VlessNode[];
}

export interface SubscriptionTraffic {
  upload?: number;
  download?: number;
  total?: number;
  expire?: number;
}

export interface SubscriptionItem {
  id: string;
  name: string;
  url: string;
  enabled: boolean;
  auto_update_hours: number;
  last_updated: string;
  last_error: string;
  node_count: number;
  live_count: number;
  traffic?: SubscriptionTraffic | null;
}

export interface SubscriptionsResponse {
  subscriptions: SubscriptionItem[];
  manual_count: number;
  total_nodes: number;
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

declare global {
  interface Window {
    webkit?: {
      messageHandlers?: {
        shluzWindow?: {
          postMessage: (action: string) => void;
        };
      };
    };
  }
}

function getToken(): string {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="shluz-token"]');
  return meta?.content ?? "";
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
  const res = await fetch(path, { ...init, headers });
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const msg =
      data && typeof data === "object" && "error" in data && typeof (data as { error: unknown }).error === "string"
        ? (data as { error: string }).error
        : `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data as T;
}

export function sendWindowAction(action: "drag" | "minimize" | "maximize" | "tray" | "close" | "quit"): void {
  const handler = window.webkit?.messageHandlers?.shluzWindow;
  if (handler) {
    handler.postMessage(action);
    return;
  }
  apiRequest("/api/window", {
    method: "POST",
    body: JSON.stringify({ action }),
  }).catch(() => {});
}

export const api = {
  getState: () => apiRequest<AppState>("/api/state"),
  getMetrics: () => apiRequest<MetricsPayload>("/api/metrics"),
  getNodes: () => apiRequest<NodesResponse>("/api/nodes"),
  getSubscriptions: () => apiRequest<SubscriptionsResponse>("/api/subscriptions"),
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
  launchOpenCode: () =>
    apiRequest<{ ok: boolean; error?: string }>("/api/launch-opencode", {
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

  // Subscriptions
  addSubscription: (payload: { name?: string; url?: string; raw_content?: string; check_health?: boolean }) =>
    apiRequest<{ ok: boolean; subscription?: SubscriptionItem; error?: string }>("/api/subscriptions", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateSubscription: (
    id: string,
    patch: { name?: string; enabled?: boolean; auto_update_hours?: number; url?: string }
  ) =>
    apiRequest<{ ok: boolean; subscription?: SubscriptionItem; error?: string }>(
      `/api/subscriptions/${encodeURIComponent(id)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      }
    ),
  deleteSubscription: (id: string) =>
    apiRequest<{ ok: boolean; deleted?: boolean; error?: string }>(
      `/api/subscriptions/${encodeURIComponent(id)}`,
      { method: "DELETE" }
    ),
  refreshSubscription: (id: string, checkHealth = false) =>
    apiRequest<{ ok: boolean; subscription?: SubscriptionItem; error?: string }>(
      `/api/subscriptions/${encodeURIComponent(id)}/refresh`,
      {
        method: "POST",
        body: JSON.stringify({ check_health: checkHealth }),
      }
    ),
  refreshAllSubscriptions: () =>
    apiRequest<{ ok: boolean; updated: number; errors: string[] }>("/api/subscriptions/refresh-all", {
      method: "POST",
      body: JSON.stringify({}),
    }),

  // Node health checks & daily-use QoL
  checkNodes: (payload?: { sub_id?: string; tags?: string[] }) =>
    apiRequest<{ ok: boolean; busy?: boolean; checked?: number }>("/api/nodes/check", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),
  connectFastest: (subId?: string) =>
    apiRequest<{ ok: boolean; tag?: string; latency_ms?: number; error?: string }>("/api/nodes/connect-fastest", {
      method: "POST",
      body: JSON.stringify(subId ? { sub_id: subId } : {}),
    }),
  toggleFavorite: (tag: string, favorite?: boolean) =>
    apiRequest<{ ok: boolean; tag: string; favorite: boolean }>(
      `/api/nodes/${encodeURIComponent(tag)}/favorite`,
      {
        method: "POST",
        body: JSON.stringify(favorite === undefined ? {} : { favorite }),
      }
    ),

  // Backup export / import
  exportBackup: () => apiRequest<Record<string, unknown>>("/api/backup/export"),
  importBackup: (bundle: Record<string, unknown>) =>
    apiRequest<{ ok: boolean; error?: string }>("/api/backup/import", {
      method: "POST",
      body: JSON.stringify(bundle),
    }),

  subscribeEvents: (
    onState: (s: AppState) => void,
    onLog: (l: LogEntry) => void,
    onMetrics: (m: MetricsPayload) => void,
    onNodes?: (n: NodesResponse) => void,
    onSubscriptions?: (subs: SubscriptionsResponse) => void
  ): (() => void) => {
    const token = getToken();
    const url = token ? `/api/events?token=${encodeURIComponent(token)}` : "/api/events";
    const es = new EventSource(url);
    es.addEventListener("state", (ev) => {
      try {
        onState(JSON.parse((ev as MessageEvent).data) as AppState);
      } catch {
        /* ignore */
      }
    });
    es.addEventListener("log", (ev) => {
      try {
        onLog(JSON.parse((ev as MessageEvent).data) as LogEntry);
      } catch {
        /* ignore */
      }
    });
    es.addEventListener("metrics", (ev) => {
      try {
        onMetrics(JSON.parse((ev as MessageEvent).data) as MetricsPayload);
      } catch {
        /* ignore */
      }
    });
    if (onNodes) {
      es.addEventListener("nodes", (ev) => {
        try {
          onNodes(JSON.parse((ev as MessageEvent).data) as NodesResponse);
        } catch {
          /* ignore */
        }
      });
    }
    if (onSubscriptions) {
      es.addEventListener("subscriptions", (ev) => {
        try {
          onSubscriptions(JSON.parse((ev as MessageEvent).data) as SubscriptionsResponse);
        } catch {
          /* ignore */
        }
      });
    }
    return () => es.close();
  },
};
