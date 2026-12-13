import { ArrowsClockwise } from "@phosphor-icons/react";
import type { HopsResponse } from "../api";

interface HopsViewProps {
  data: HopsResponse | null;
  busy: boolean;
  onRefreshHops: () => void;
}

export function HopsView({ data, busy, onRefreshHops }: HopsViewProps) {
  return (
    <section className="flex-1 p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b" style={{ borderColor: "var(--line)" }}>
        <div className="text-xs" style={{ color: "var(--muted)" }}>
          Зарубежные WARP-хопы из <span className="font-mono-tech" style={{ color: "var(--text)" }}>warp/configs/hops.txt</span> (
          <span className="font-mono-tech" style={{ color: "var(--text)" }}>{data?.count ?? 0}</span>)
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={onRefreshHops}
          className="btn-tactile px-3 py-1.5 text-xs font-medium border flex items-center gap-2 cursor-pointer disabled:opacity-60"
          style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
        >
          <ArrowsClockwise size={14} />
          <span>Обновить хопы</span>
          <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>U</kbd>
        </button>
      </div>

      {!data || data.hops.length === 0 ? (
        <div className="py-12 text-center space-y-2 text-xs" style={{ color: "var(--faint)" }}>
          <div>Список хопов пуст. Нажмите «Обновить хопы», чтобы запустить refresh_hops.py.</div>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs font-mono-tech">
            <thead>
              <tr className="border-b" style={{ borderColor: "var(--line)", color: "var(--faint)" }}>
                <th className="py-2 pr-3 font-medium">Схема</th>
                <th className="py-2 px-3 font-medium">Узел</th>
                <th className="py-2 pl-3 font-medium text-right">Состояние</th>
              </tr>
            </thead>
            <tbody className="divide-y" style={{ borderColor: "var(--line)" }}>
              {data.hops.map((h) => (
                <tr key={h.url} className="hover:bg-[#1C1F23]">
                  <td className="py-2.5 pr-3">
                    <span
                      className="px-2 py-0.5 rounded border uppercase"
                      style={{ borderColor: "var(--line)", color: "var(--muted)" }}
                    >
                      {h.scheme}
                    </span>
                  </td>
                  <td className="py-2.5 px-3" style={{ color: h.active ? "var(--accent)" : "var(--text)" }}>
                    {h.endpoint}
                  </td>
                  <td className="py-2.5 pl-3 text-right" style={{ color: h.active ? "var(--ok)" : "var(--faint)" }}>
                    {h.active ? "Активен" : "Готов"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
