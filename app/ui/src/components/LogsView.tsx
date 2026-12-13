import { Copy, MagnifyingGlass } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";

const STREAMS = ["rotator", "sing-box", "usque", "warp-relay"] as const;

export function LogsView() {
  const [stream, setStream] = useState<(typeof STREAMS)[number]>("rotator");
  const [lines, setLines] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const [copied, setCopied] = useState(false);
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
    return q ? lines.filter((l) => l.toLowerCase().includes(q)) : lines;
  }, [lines, query]);

  useEffect(() => {
    if (autoScroll && preRef.current) preRef.current.scrollTop = preRef.current.scrollHeight;
  }, [filtered, autoScroll]);

  return (
    <section className="p-4 sm:p-6 flex flex-col gap-4 h-full max-w-[1160px]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight" style={{ color: "var(--text)" }}>
            Журнал событий
          </h1>
          <p className="text-xs mt-0.5" style={{ color: "var(--muted)" }}>
            Потоки диагностики туннеля и прокси-ядра
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <MagnifyingGlass
              size={14}
              className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
              style={{ color: "var(--faint)" }}
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Фильтр строк..."
              aria-label="Фильтр строк журнала"
              className="pl-8 pr-3 py-1.5 text-xs rounded-[10px] border w-44"
              style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
            />
          </div>
          <button
            type="button"
            onClick={() => {
              navigator.clipboard?.writeText(filtered.join("\n")).catch(() => {});
              setCopied(true);
              setTimeout(() => setCopied(false), 1200);
            }}
            className="btn-tactile px-2.5 py-1.5 text-xs border flex items-center gap-1.5 cursor-pointer hover:bg-[#1B1B21]"
            style={{ borderColor: "var(--line)", color: "var(--silver)", backgroundColor: "var(--surface)" }}
          >
            <Copy size={13} />
            <span>{copied ? "Скопировано" : "Копировать"}</span>
          </button>
          <button
            type="button"
            onClick={() => setAutoScroll((v) => !v)}
            className="btn-tactile px-2.5 py-1.5 text-xs border cursor-pointer"
            style={{
              borderColor: autoScroll ? "var(--silver)" : "var(--line)",
              color: autoScroll ? "var(--text)" : "var(--muted)",
              backgroundColor: "var(--surface)",
            }}
          >
            {autoScroll ? "Автопрокрутка" : "Пауза"}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 text-xs font-mono-tech">
        {STREAMS.map((s) => {
          const active = s === stream;
          return (
            <button
              key={s}
              type="button"
              onClick={() => setStream(s)}
              className="px-3 py-1.5 rounded-[9px] border cursor-pointer transition-colors"
              style={{
                borderColor: active ? "var(--silver)" : "var(--line)",
                color: active ? "var(--text)" : "var(--muted)",
                backgroundColor: active ? "var(--raised)" : "var(--surface)",
              }}
            >
              {s}.log
            </button>
          );
        })}
      </div>

      <pre
        ref={preRef}
        className="card-mono flex-1 p-4 text-xs font-mono-tech leading-relaxed overflow-auto select-text max-h-[520px] whitespace-pre-wrap break-all"
        style={{ color: "var(--silver)" }}
      >
        {filtered.length ? filtered.join("\n") : "Лог пока пуст."}
      </pre>
    </section>
  );
}
