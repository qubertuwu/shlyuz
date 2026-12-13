import { ArrowsClockwise } from "@phosphor-icons/react";
import type { HopsResponse } from "../api";

interface HopsViewProps {
  data: HopsResponse | null;
  busy: boolean;
  onRefreshHops: () => void;
}

export function HopsView({ data, busy, onRefreshHops }: HopsViewProps) {
  return (
    <section className="p-4 sm:p-6 space-y-4 max-w-[1160px]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight" style={{ color: "var(--text)" }}>
            WARP Хопы
          </h1>
          <p className="text-xs mt-0.5" style={{ color: "var(--muted)" }}>
            Зарубежные транспортные хопы из{" "}
            <span className="font-mono-tech" style={{ color: "var(--text)" }}>
              hops.txt
            </span>{" "}
            ({data?.count ?? 0})
          </p>
        </div>

        <button
          type="button"
          disabled={busy}
          onClick={onRefreshHops}
          className="btn-tactile px-3 py-1.5 text-xs font-medium border flex items-center gap-2 cursor-pointer disabled:opacity-55 hover:bg-[#1B1B21]"
          style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
        >
          <ArrowsClockwise size={14} className={busy ? "orb-spinner" : ""} />
          <span>Обновить хопы</span>
          <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>U</kbd>
        </button>
      </div>

      <div className="card-mono overflow-hidden">
        {!data || data.hops.length === 0 ? (
          <div className="py-12 text-center text-xs" style={{ color: "var(--faint)" }}>
            Список хопов пуст. Нажмите «Обновить хопы» для запуска сканера.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs font-mono-tech">
              <thead>
                <tr className="border-b" style={{ borderColor: "#23232A", color: "var(--faint)" }}>
                  <th className="py-2.5 px-4 font-medium">Протокол</th>
                  <th className="py-2.5 px-3 font-medium">Узел</th>
                  <th className="py-2.5 px-4 font-medium text-right">Состояние</th>
                </tr>
              </thead>
              <tbody className="divide-graphite">
                {data.hops.map((h) => (
                  <tr key={h.url} className="transition-colors hover:bg-[#1B1B21]">
                    <td className="py-2.5 px-4">
                      <span
                        className="px-2 py-0.5 rounded border uppercase"
                        style={{ borderColor: "var(--line-strong)", color: "var(--silver)" }}
                      >
                        {h.scheme}
                      </span>
                    </td>
                    <td className="py-2.5 px-3" style={{ color: h.active ? "var(--text)" : "var(--silver)" }}>
                      {h.endpoint}
                    </td>
                    <td className="py-2.5 px-4 text-right" style={{ color: h.active ? "var(--ok)" : "var(--faint)" }}>
                      {h.active ? "Активен" : "Готов"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
