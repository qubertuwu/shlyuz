import { ArrowsClockwise, MagnifyingGlass } from "@phosphor-icons/react";
import { useMemo, useState } from "react";
import type { NodesResponse } from "../api";

interface NodesViewProps {
  data: NodesResponse | null;
  loading: boolean;
  onSweep: () => void;
  onSelectNode: (tag: string) => void;
}

export function NodesView({ data, loading, onSweep, onSelectNode }: NodesViewProps) {
  const [query, setQuery] = useState("");
  const [country, setCountry] = useState("ALL");

  const countries = useMemo(() => {
    const set = new Set<string>();
    (data?.nodes ?? []).forEach((n) => {
      if (n.country && n.country !== "--") set.add(n.country);
    });
    return ["ALL", ...Array.from(set).sort()];
  }, [data]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data?.nodes ?? []).filter((n) => {
      if (country !== "ALL" && n.country !== country) return false;
      if (!q) return true;
      return (
        n.tag.toLowerCase().includes(q) ||
        n.name.toLowerCase().includes(q) ||
        n.proto.toLowerCase().includes(q) ||
        n.server.toLowerCase().includes(q)
      );
    });
  }, [data, query, country]);

  return (
    <section className="flex-1 p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b" style={{ borderColor: "var(--line)" }}>
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span style={{ color: "var(--muted)" }}>
            База <span className="font-mono-tech" style={{ color: "var(--text)" }}>throne.db</span> (read-only):{" "}
            <span className="font-mono-tech" style={{ color: "var(--text)" }}>{data?.total ?? 0}</span> загружено ·{" "}
            <span className="font-mono-tech" style={{ color: "var(--ok)" }}>{data?.live_count ?? 0} живых</span>
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <MagnifyingGlass
              size={14}
              className="absolute left-2.5 top-1/2 -translate-y-1/2"
              style={{ color: "var(--faint)" }}
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Поиск ноды или протокола..."
              className="pl-8 pr-3 py-1.5 text-xs rounded-[10px] border w-56"
              style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
            />
          </div>

          <select
            value={country}
            onChange={(e) => setCountry(e.target.value)}
            aria-label="Фильтр по стране"
            className="px-2.5 py-1.5 text-xs font-mono-tech rounded-[10px] border"
            style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
          >
            {countries.map((c) => (
              <option key={c} value={c}>
                {c === "ALL" ? "Все страны" : c}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={loading}
            onClick={onSweep}
            className="btn-tactile px-3 py-1.5 text-xs font-medium border flex items-center gap-2 cursor-pointer disabled:opacity-60"
            style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
          >
            <ArrowsClockwise size={14} />
            <span>Прозвонить</span>
            <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>U</kbd>
          </button>
        </div>
      </div>

      {!data?.available ? (
        <div className="py-12 text-center space-y-2 text-sm" style={{ color: "var(--muted)" }}>
          <div>Файл подписок Throne не найден</div>
          <div className="text-xs font-mono-tech" style={{ color: "var(--faint)" }}>
            {data?.source || "~/.config/Throne/config/throne.db"}
          </div>
          <div className="text-xs" style={{ color: "var(--faint)" }}>
            Добавьте подписку VLESS в Throne или используйте режим WARP.
          </div>
        </div>
      ) : filtered.length === 0 ? (
        <div className="py-12 text-center text-xs" style={{ color: "var(--faint)" }}>
          Нет нод по выбранному фильтру (RU/BY/CN/IR/SY и транспорт xhttp исключены автоматически).
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b" style={{ borderColor: "var(--line)", color: "var(--faint)" }}>
                <th className="py-2 pr-3 font-medium">Тег и имя</th>
                <th className="py-2 px-3 font-medium">ISO</th>
                <th className="py-2 px-3 font-medium">Протокол</th>
                <th className="py-2 px-3 font-medium">Сервер</th>
                <th className="py-2 px-3 font-medium">Задержка</th>
                <th className="py-2 pl-3 font-medium text-right">Статус</th>
              </tr>
            </thead>
            <tbody className="divide-y font-mono-tech" style={{ borderColor: "var(--line)" }}>
              {filtered.map((n) => {
                const isCur = n.tag === data.active_tag;
                const pingPct = n.latency > 0 ? Math.min(100, Math.round((n.latency / 500) * 100)) : 0;
                return (
                  <tr
                    key={n.tag}
                    onClick={() => onSelectNode(n.tag)}
                    className="cursor-pointer transition-colors hover:bg-[#1C1F23]"
                    style={isCur ? { backgroundColor: "rgba(224, 164, 88, 0.06)" } : undefined}
                  >
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-2">
                        <span
                          className="w-0.5 h-4 rounded shrink-0"
                          style={{ backgroundColor: isCur ? "var(--accent)" : "transparent" }}
                        />
                        <span style={{ color: isCur ? "var(--accent)" : "var(--text)" }}>{n.tag}</span>
                        <span className="truncate max-w-[260px]" style={{ color: "var(--muted)" }} title={n.name}>
                          {n.name}
                        </span>
                      </div>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className="px-1.5 py-0.5 rounded border"
                        style={{ borderColor: "var(--line)", color: "var(--text)" }}
                      >
                        {n.country}
                      </span>
                    </td>
                    <td className="py-2.5 px-3" style={{ color: "var(--muted)" }}>
                      {n.proto}
                    </td>
                    <td className="py-2.5 px-3" style={{ color: "var(--faint)" }}>
                      {n.server}
                    </td>
                    <td className="py-2.5 px-3">
                      {loading ? (
                        <div className="skeleton-box h-3.5 w-16" />
                      ) : n.latency > 0 ? (
                        <div className="flex items-center gap-2">
                          <span style={{ color: "var(--text)" }}>{n.latency} ms</span>
                          <span className="w-12 h-1 rounded overflow-hidden" style={{ backgroundColor: "var(--line)" }}>
                            <span
                              className="block h-full"
                              style={{
                                width: `${pingPct}%`,
                                backgroundColor: n.latency < 150 ? "var(--ok)" : "var(--accent)",
                              }}
                            />
                          </span>
                        </div>
                      ) : (
                        <span style={{ color: "var(--faint)" }}>—</span>
                      )}
                    </td>
                    <td
                      className="py-2.5 pl-3 text-right"
                      style={{ color: n.live ? "var(--ok)" : "var(--faint)" }}
                    >
                      {n.live ? "Живая" : "Не проверена"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
