import { motion, useReducedMotion } from "motion/react";
import type { AppState } from "../api";

interface RouteTopologyProps {
  state: AppState;
}

export function RouteTopology({ state }: RouteTopologyProps) {
  const reduced = useReducedMotion();
  const isIdle = state.status === "idle";
  const isLimit = state.status === "quota-exhausted";
  const isError = state.status === "error";
  const isRot = state.status === "rotating" || state.status === "connecting";

  const midTitle = isIdle
    ? "не активен"
    : state.exit?.via
      ? state.exit.via.replace(/^https?:\/\/|^socks5:\/\//, "").slice(0, 15)
      : state.active_mode === "warp"
        ? "usque · WARP"
        : "VLESS Reality";

  const midSub = isIdle
    ? "ожидание"
    : state.active_mode === "warp"
      ? "WARP v4.2"
      : "VLESS Reality";

  const destSub = isIdle
    ? "ожидание"
    : isLimit
      ? "free-limit"
      : isError
        ? "ошибка"
        : isRot
          ? "проверка..."
          : state.quota.detail || "200 OK";

  const destColor = isIdle
    ? "#5A6068"
    : isLimit || isError
      ? "#E06C5F"
      : isRot
        ? "#E0A458"
        : "#6DBE8C";

  const pathKey = `${state.active_mode}-${state.exit?.ip ?? "none"}-${state.status}`;

  return (
    <div className="panel-surface p-4 sm:p-5 space-y-3">
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium" style={{ color: "var(--muted)" }}>
          Трасса маршрута OpenCode
        </span>
        <span className="font-mono-tech" style={{ color: "var(--faint)" }}>
          {isIdle
            ? "Туннель остановлен"
            : `${state.active_mode.toUpperCase()} · ${state.exit?.ip ?? "подбор..."}`}
        </span>
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox="0 0 680 116"
          className="w-full min-w-[540px] h-[116px]"
          role="img"
          aria-label="Схема сетевого маршрута от OpenCode до opencode.ai"
        >
          <line x1="132" y1="48" x2="222" y2="48" stroke="#262A2F" strokeWidth="2" />
          <line x1="346" y1="48" x2="434" y2="48" stroke="#262A2F" strokeWidth="2" />
          <line x1="558" y1="48" x2="594" y2="48" stroke="#262A2F" strokeWidth="2" />

          {!isIdle && (
            <motion.path
              key={pathKey}
              d={
                isLimit || isError
                  ? "M 132 48 L 222 48 M 346 48 L 434 48"
                  : "M 132 48 L 222 48 M 346 48 L 434 48 M 558 48 L 594 48"
              }
              fill="none"
              stroke="#E0A458"
              strokeWidth="2.25"
              strokeLinecap="round"
              initial={reduced ? { pathLength: 1 } : { pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: reduced ? 0.08 : 0.45, ease: [0.22, 1, 0.36, 1] }}
            />
          )}

          {(isLimit || isError) && (
            <line
              x1="558"
              y1="48"
              x2="594"
              y2="48"
              stroke="#E06C5F"
              strokeWidth="2.25"
              strokeDasharray="4 4"
            />
          )}

          <g transform="translate(8, 22)">
            <rect width="124" height="52" rx="10" fill="#0E0F11" stroke="#262A2F" />
            <text x="12" y="22" fill="#E6E8EA" fontSize="12" fontWeight="600">
              OpenCode
            </text>
            <text x="12" y="39" fill="#8A9099" fontSize="12" className="font-mono-tech">
              Desktop / CLI
            </text>
          </g>

          <g transform="translate(222, 22)">
            <rect width="124" height="52" rx="10" fill="#0E0F11" stroke="#262A2F" />
            <text x="12" y="22" fill="#E6E8EA" fontSize="12" fontWeight="600">
              sing-box
            </text>
            <text x="12" y="39" fill="#E0A458" fontSize="12" className="font-mono-tech">
              {state.use_tun ? "TUN sb-ocwarp" : `proxy :${state.proxy_port}`}
            </text>
          </g>

          <g transform="translate(434, 22)">
            <rect
              width="124"
              height="52"
              rx="10"
              fill="#0E0F11"
              stroke={isIdle ? "#262A2F" : "#E0A458"}
              strokeOpacity={isIdle ? 1 : 0.6}
            />
            <text x="12" y="22" fill="#E6E8EA" fontSize="12" fontWeight="600">
              {midTitle}
            </text>
            <text x="12" y="39" fill="#8A9099" fontSize="12" className="font-mono-tech">
              {midSub}
            </text>
          </g>

          <g transform="translate(594, 22)">
            <rect width="78" height="52" rx="10" fill="#0E0F11" stroke="#262A2F" />
            <text x="10" y="22" fill="#E6E8EA" fontSize="12" fontWeight="600">
              Zen API
            </text>
            <text x="10" y="39" fill={destColor} fontSize="12" className="font-mono-tech">
              {destSub.slice(0, 10)}
            </text>
          </g>

          <text x="12" y="98" fill="#5A6068" fontSize="12" className="font-mono-tech">
            HTTP_PROXY / env
          </text>
          <text x="226" y="98" fill="#5A6068" fontSize="12" className="font-mono-tech">
            Clash API :{state.clash_port}
          </text>
          <text x="442" y="98" fill="#5A6068" fontSize="12" className="font-mono-tech">
            Выход за рубеж
          </text>
        </svg>
      </div>
    </div>
  );
}
