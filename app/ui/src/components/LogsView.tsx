import { MagnifyingGlass } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";

const STREAMS = ["rotator", "sing-box", "usque", "warp-relay"] as const;

export function LogsView() {
  const [stream, setStream] = useState<(typeof STREAMS)[number]>("rotator");
  const [lines, setLines] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const preRef = useRef<HTMLPreElement>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      api
        .getLogs(stream)
        .then((res) => {
          if (active) setLines(res.lines);
        })
        .catch(() => {});
    };
    load();
    const id = setInterval(load, 2500);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [stream]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return lines;
    return lines.filter((l) => l.toLowerCase().includes(q));
  }, [lines, query]);

  useEffect(() => {
    if (autoScroll && preRef.current) {
      preRef.current.scrollTop = preRef.current.scrollHeight;
    }
  }, [filtered, autoScroll]);

  return (
    <section className="flex-1 p-6 flex flex-col gap-4 min-h-0">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b" style={{ borderColor: "var(--line)" }}>
        <div className="flex flex-wrap items-center gap-1.5 text-xs font-mono-tech">
          {STREAMS.map((s) => {
            const active = s === stream;
            return (
              <button
                key={s}
                type="button"
                onClick={() => setStream(s)}
                className="px-2.5 py-1 rounded-[8px] border cursor-pointer transition-colors"
                style={{
                  borderColor: active ? "var(--accent)" : "var(--line)",
                  color: active ? "var(--accent)" : "var(--muted)",
                  backgroundColor: active ? "var(--surface)" : "transparent",
                }}
              >
                {s}.log
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2">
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
              placeholder="Фильтр строк..."
              className="pl-8 pr-3 py-1.5 text-xs rounded-[10px] border w-48"
              style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
            />
          </div>
          <button
            type="button"
            onClick={() => setAutoScroll((v) => !v)}
            className="px-2.5 py-1.5 text-xs rounded-[10px] border cursor-pointer"
            style={{
              borderColor: autoScroll ? "var(--accent)" : "var(--line)",
              color: autoScroll ? "var(--accent)" : "var(--muted)",
              backgroundColor: "var(--surface)",
            }}
          >
            {autoScroll ? "Автопрокрутка: вкл" : "Пауза"}
          </button>
        </div>
      </div>

      <pre
        ref={preRef}
        className="flex-1 p-4 rounded-[12px] border text-xs font-mono-tech leading-relaxed overflow-auto max-h-[540px]"
        style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--muted)" }}
      >
        {filtered.length ? filtered.join("\n") : "Лог пока пуст."}
      </pre>
    </section>
  );
}
