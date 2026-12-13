import { ArrowDown, ArrowUp, Pulse } from "@phosphor-icons/react";
import type { MetricsPayload } from "../api";

interface TrafficChartProps {
  metrics: MetricsPayload | null;
  connected: boolean;
}

function fmtSpeed(kbps: number): string {
  if (kbps >= 1024) return `${(kbps / 1024).toFixed(2)} MB/s`;
  return `${kbps.toFixed(0)} KB/s`;
}

function fmtBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

export function TrafficChart({ metrics, connected }: TrafficChartProps) {
  const hist = metrics?.history ?? [];
  const cur = metrics?.current ?? { down_kbps: 0, up_kbps: 0, ping_ms: 0 };

  const W = 640;
  const H = 84;
  const padX = 4;
  const padY = 10;

  const maxVal = Math.max(
    120,
    ...hist.map((p) => Math.max(p.down_kbps, p.up_kbps))
  );

  const buildPath = (key: "down_kbps" | "up_kbps"): string => {
    if (hist.length < 2) return `M ${padX} ${H - padY} L ${W - padX} ${H - padY}`;
    return hist
      .map((pt, i) => {
        const x = padX + (i / (hist.length - 1)) * (W - padX * 2);
        const y = H - padY - (pt[key] / maxVal) * (H - padY * 2);
        return `${i === 0 ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`;
      })
      .join(" ");
  };

  const downLine = buildPath("down_kbps");
  const upLine = buildPath("up_kbps");
  const downArea = `${downLine} L ${W - padX} ${H - padY} L ${padX} ${H - padY} Z`;

  return (
    <div className="card-mono p-4 sm:p-5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-5 text-xs">
          <div className="flex items-center gap-1.5">
            <ArrowDown size={13} style={{ color: "var(--text)" }} />
            <span style={{ color: "var(--muted)" }}>Загрузка</span>
            <span className="font-mono-tech font-medium" style={{ color: "var(--text)" }}>
              {connected ? fmtSpeed(cur.down_kbps) : "0 KB/s"}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <ArrowUp size={13} style={{ color: "var(--muted)" }} />
            <span style={{ color: "var(--muted)" }}>Отдача</span>
            <span className="font-mono-tech font-medium" style={{ color: "var(--silver)" }}>
              {connected ? fmtSpeed(cur.up_kbps) : "0 KB/s"}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Pulse size={13} style={{ color: "var(--muted)" }} />
            <span style={{ color: "var(--muted)" }}>Пинг</span>
            <span className="font-mono-tech font-medium" style={{ color: "var(--text)" }}>
              {connected && cur.ping_ms > 0 ? `${cur.ping_ms} ms` : "—"}
            </span>
          </div>
        </div>

        <div className="text-xs font-mono-tech" style={{ color: "var(--faint)" }}>
          Сессия: ↓ {fmtBytes(metrics?.total_down_bytes ?? 0)} · ↑ {fmtBytes(metrics?.total_up_bytes ?? 0)}
        </div>
      </div>

      <div className="w-full">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-[84px] block" preserveAspectRatio="none" aria-label="График сетевого трафика">
          <defs>
            <linearGradient id="shluzAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#F4F4F6" stopOpacity="0.16" />
              <stop offset="100%" stopColor="#F4F4F6" stopOpacity="0.0" />
            </linearGradient>
          </defs>

          {/* Subtle horizontal guide lines */}
          <line x1="0" y1={H * 0.25} x2={W} y2={H * 0.25} stroke="#23232A" strokeWidth="1" strokeDasharray="3 4" />
          <line x1="0" y1={H * 0.58} x2={W} y2={H * 0.58} stroke="#23232A" strokeWidth="1" strokeDasharray="3 4" />
          <line x1="0" y1={H - padY} x2={W} y2={H - padY} stroke="#23232A" strokeWidth="1" />

          {/* Area + lines */}
          {connected && <path d={downArea} fill="url(#shluzAreaGrad)" />}
          <path
            d={upLine}
            fill="none"
            stroke="#6C6C7A"
            strokeWidth="1.5"
            strokeDasharray="4 3"
            vectorEffect="non-scaling-stroke"
          />
          <path
            d={downLine}
            fill="none"
            stroke={connected ? "#F4F4F6" : "#3A3A46"}
            strokeWidth="1.85"
            strokeLinejoin="round"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
      </div>
    </div>
  );
}
