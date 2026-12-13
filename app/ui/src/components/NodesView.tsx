import {
  ArrowsClockwise,
  CheckCircle,
  Lightning,
  LinkSimple,
  MagnifyingGlass,
  Plus,
  Pulse,
  Star,
  Trash,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { AnimatePresence, motion } from "motion/react";
import { useMemo, useState } from "react";
import {
  api,
  type NodesResponse,
  type SubscriptionItem,
  type SubscriptionsResponse,
  type VlessNode,
} from "../api";
import { GraphiteDropdown, type DropdownOption } from "./GraphiteDropdown";

interface NodesViewProps {
  data: NodesResponse | null;
  subscriptions: SubscriptionsResponse | null;
  loading: boolean;
  onCheckNodes: (subId?: string, tags?: string[]) => void;
  onSelectNode: (tag: string) => void;
  onConnectFastest: (subId?: string) => void;
  onToggleFavorite: (tag: string, favorite: boolean) => void;
  onReload: () => void;
}

type SortKey = "latency" | "favorites" | "name" | "country";

function fmtTraffic(sub: SubscriptionItem): string {
  const tr = sub.traffic;
  if (!tr || !tr.total || tr.total <= 0) return "";
  const used = (tr.upload || 0) + (tr.download || 0);
  const gb = (b: number) => `${(b / 1024 ** 3).toFixed(1)} GB`;
  return `${gb(used)} / ${gb(tr.total)}`;
}

function getHealthBadge(node: VlessNode): { label: string; color: string } {
  const st = node.health?.status;
  if (st === "checking") return { label: "Проверка...", color: "var(--silver)" };
  if (st === "ok" || node.live) return { label: "Живой", color: "var(--ok)" };
  if (st === "timeout") return { label: "Таймаут", color: "var(--err)" };
  if (st === "error") return { label: "Офлайн", color: "var(--err)" };
  return { label: "Офлайн", color: "var(--faint)" };
}

export function NodesView({
  data,
  subscriptions,
  loading,
  onCheckNodes,
  onSelectNode,
  onConnectFastest,
  onToggleFavorite,
  onReload,
}: NodesViewProps) {
  const [query, setQuery] = useState("");
  const [country, setCountry] = useState("ALL");
  const [sourceFilter, setSourceFilter] = useState("ALL");
  const [sortBy, setSortBy] = useState<SortKey>("latency");

  // Subscription form state
  const [showAddForm, setShowAddForm] = useState(false);
  const [inputMode, setInputMode] = useState<"url" | "raw">("url");
  const [subName, setSubName] = useState("");
  const [subUrl, setSubUrl] = useState("");
  const [subRaw, setSubRaw] = useState("");
  const [checkOnAdd, setCheckOnAdd] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [subError, setSubError] = useState("");
  const [busySubId, setBusySubId] = useState<string | null>(null);

  const subList = subscriptions?.subscriptions ?? [];

  const countryOptions: DropdownOption[] = useMemo(() => {
    const counts = new Map<string, number>();
    (data?.nodes ?? []).forEach((n) => {
      if (n.country && n.country !== "--") {
        counts.set(n.country, (counts.get(n.country) ?? 0) + 1);
      }
    });
    const list: DropdownOption[] = [{ value: "ALL", label: "Все страны", meta: String(data?.total ?? 0) }];
    Array.from(counts.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .forEach(([cc, cnt]) => {
        list.push({ value: cc, label: cc, meta: String(cnt) });
      });
    return list;
  }, [data]);

  const sourceOptions: DropdownOption[] = useMemo(() => {
    const favCount = (data?.nodes ?? []).filter((n) => n.favorite).length;
    const opts: DropdownOption[] = [
      { value: "ALL", label: "Все источники", meta: String(data?.total ?? 0) },
      { value: "FAV", label: "Избранные", meta: String(favCount) },
      { value: "LIVE", label: "Только живые", meta: String(data?.live_count ?? 0) },
    ];
    for (const s of subList) {
      opts.push({ value: `sub:${s.id}`, label: s.name, meta: String(s.node_count) });
    }
    return opts;
  }, [data, subList]);

  const sortOptions: DropdownOption[] = useMemo(
    () => [
      { value: "latency", label: "По задержке" },
      { value: "favorites", label: "Сначала избранные" },
      { value: "name", label: "По имени" },
      { value: "country", label: "По стране" },
    ],
    []
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = (data?.nodes ?? []).filter((n) => {
      if (country !== "ALL" && n.country !== country) return false;
      if (sourceFilter === "FAV" && !n.favorite) return false;
      if (sourceFilter === "LIVE" && !n.live) return false;
      if (sourceFilter.startsWith("sub:") && n.sub_id !== sourceFilter.slice(4)) return false;
      if (!q) return true;
      return (
        n.tag.toLowerCase().includes(q) ||
        n.name.toLowerCase().includes(q) ||
        n.proto.toLowerCase().includes(q) ||
        n.server.toLowerCase().includes(q) ||
        (n.sub_name || "").toLowerCase().includes(q)
      );
    });

    return [...list].sort((a, b) => {
      if (sortBy === "favorites" && a.favorite !== b.favorite) {
        return a.favorite ? -1 : 1;
      }
      if (sortBy === "name") {
        return a.name.localeCompare(b.name);
      }
      if (sortBy === "country") {
        return a.country.localeCompare(b.country) || a.name.localeCompare(b.name);
      }
      // Default: live first, then favorites tie-break, then latency
      if (a.live !== b.live) return a.live ? -1 : 1;
      const la = a.latency > 0 ? a.latency : 99999;
      const lb = b.latency > 0 ? b.latency : 99999;
      if (la !== lb) return la - lb;
      if (a.favorite !== b.favorite) return a.favorite ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
  }, [data, query, country, sourceFilter, sortBy]);

  const handleAddSubscription = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubError("");
    const payload: { name?: string; url?: string; raw_content?: string; check_health?: boolean } = {
      check_health: checkOnAdd,
    };
    if (subName.trim()) payload.name = subName.trim();
    if (inputMode === "url") {
      if (!subUrl.trim()) {
        setSubError("Укажите URL подписки");
        return;
      }
      payload.url = subUrl.trim();
    } else {
      if (!subRaw.trim()) {
        setSubError("Вставьте список узлов или конфигурацию");
        return;
      }
      payload.raw_content = subRaw.trim();
    }

    setSubmitting(true);
    try {
      await api.addSubscription(payload);
      setSubName("");
      setSubUrl("");
      setSubRaw("");
      setShowAddForm(false);
      onReload();
    } catch (err) {
      setSubError(err instanceof Error ? err.message : "Не удалось добавить подписку");
    } finally {
      setSubmitting(false);
    }
  };

  const handleRefreshSub = async (id: string) => {
    setBusySubId(id);
    setSubError("");
    try {
      await api.refreshSubscription(id, false);
      onReload();
    } catch (err) {
      setSubError(err instanceof Error ? err.message : "Ошибка обновления подписки");
    } finally {
      setBusySubId(null);
    }
  };

  const handleToggleSub = async (sub: SubscriptionItem) => {
    setBusySubId(sub.id);
    try {
      await api.updateSubscription(sub.id, { enabled: !sub.enabled });
      onReload();
    } catch {
      /* ignore */
    } finally {
      setBusySubId(null);
    }
  };

  const handleDeleteSub = async (id: string) => {
    setBusySubId(id);
    try {
      await api.deleteSubscription(id);
      if (sourceFilter === `sub:${id}`) setSourceFilter("ALL");
      onReload();
    } catch {
      /* ignore */
    } finally {
      setBusySubId(null);
    }
  };

  const handleRefreshAllSubs = async () => {
    setBusySubId("ALL");
    try {
      await api.refreshAllSubscriptions();
      onReload();
    } catch {
      /* ignore */
    } finally {
      setBusySubId(null);
    }
  };

  const activeSubFilterId = sourceFilter.startsWith("sub:") ? sourceFilter.slice(4) : undefined;

  return (
    <section className="p-4 sm:p-6 space-y-4 max-w-[1160px]">
      {/* Header & Primary Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-lg font-semibold tracking-tight" style={{ color: "var(--text)" }}>
            Серверы и подписки
          </h1>
          <p className="text-xs mt-0.5" style={{ color: "var(--muted)" }}>
            Узлов:{" "}
            <span className="font-mono-tech" style={{ color: "var(--text)" }}>
              {data?.total ?? 0}
            </span>{" "}
            ·{" "}
            <span className="font-mono-tech" style={{ color: "var(--ok)" }}>
              {data?.live_count ?? 0} живых
            </span>{" "}
            · Подписок:{" "}
            <span className="font-mono-tech" style={{ color: "var(--silver)" }}>
              {subList.length}
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setShowAddForm((v) => !v);
              setSubError("");
            }}
            className="btn-tactile px-3 py-1.5 text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            style={{ backgroundColor: "var(--text)", color: "#0A0A0C" }}
          >
            <Plus size={14} weight="bold" />
            <span>Добавить подписку</span>
          </button>

          <button
            type="button"
            disabled={loading || (data?.live_count ?? 0) === 0}
            onClick={() => onConnectFastest(activeSubFilterId)}
            title="Подключить быстрейший живой узел"
            className="btn-tactile px-3 py-1.5 text-xs font-medium border flex items-center gap-1.5 cursor-pointer disabled:opacity-45 hover:bg-[#1B1B21]"
            style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
          >
            <Lightning size={14} weight="bold" />
            <span>Быстрейший</span>
          </button>

          <button
            type="button"
            disabled={loading}
            onClick={() => onCheckNodes(activeSubFilterId)}
            className="btn-tactile px-3 py-1.5 text-xs font-medium border flex items-center gap-2 cursor-pointer disabled:opacity-55 hover:bg-[#1B1B21]"
            style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
          >
            <ArrowsClockwise size={14} className={loading ? "orb-spinner" : ""} />
            <span>Прозвонить</span>
            <kbd className="keycap font-mono-tech" style={{ color: "var(--muted)" }}>U</kbd>
          </button>
        </div>
      </div>

      {/* Add Subscription Collapsible Form */}
      <AnimatePresence>
        {showAddForm && (
          <motion.form
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.16 }}
            onSubmit={handleAddSubscription}
            className="card-mono p-4 sm:p-5 space-y-3.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <LinkSimple size={15} style={{ color: "var(--text)" }} />
                <span className="text-xs font-semibold" style={{ color: "var(--text)" }}>
                  Новая подписка или импорт узлов
                </span>
              </div>

              <div className="flex items-center gap-1.5">
                <div
                  className="inline-flex p-0.5 rounded-[8px] border text-xs"
                  style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)" }}
                >
                  <button
                    type="button"
                    onClick={() => setInputMode("url")}
                    className="px-2.5 py-1 rounded-[6px] cursor-pointer transition-colors"
                    style={{
                      backgroundColor: inputMode === "url" ? "var(--raised)" : "transparent",
                      color: inputMode === "url" ? "var(--text)" : "var(--muted)",
                    }}
                  >
                    По URL
                  </button>
                  <button
                    type="button"
                    onClick={() => setInputMode("raw")}
                    className="px-2.5 py-1 rounded-[6px] cursor-pointer transition-colors"
                    style={{
                      backgroundColor: inputMode === "raw" ? "var(--raised)" : "transparent",
                      color: inputMode === "raw" ? "var(--text)" : "var(--muted)",
                    }}
                  >
                    Вставить текст
                  </button>
                </div>

                <button
                  type="button"
                  aria-label="Закрыть форму"
                  onClick={() => setShowAddForm(false)}
                  className="w-7 h-7 rounded-[8px] flex items-center justify-center hover:bg-[#1B1B21] cursor-pointer"
                  style={{ color: "var(--muted)" }}
                >
                  <X size={14} />
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-[220px_minmax(0,1fr)] gap-2.5">
              <input
                type="text"
                name="name"
                value={subName}
                onChange={(e) => setSubName(e.target.value)}
                placeholder="Название подписки"
                aria-label="Название подписки"
                className="px-3 py-2 text-xs rounded-[10px] border"
                style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--text)" }}
              />

              {inputMode === "url" ? (
                <input
                  type="url"
                  name="url"
                  value={subUrl}
                  onChange={(e) => setSubUrl(e.target.value)}
                  placeholder="https://example.com/subscription"
                  aria-label="URL подписки"
                  className="px-3 py-2 text-xs font-mono-tech rounded-[10px] border"
                  style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--text)" }}
                />
              ) : (
                <textarea
                  name="raw_content"
                  rows={3}
                  value={subRaw}
                  onChange={(e) => setSubRaw(e.target.value)}
                  placeholder="Вставьте vless://, trojan://, ss://, Base64 или YAML/JSON подписки..."
                  aria-label="Содержимое подписки"
                  className="px-3 py-2 text-xs font-mono-tech rounded-[10px] border resize-y"
                  style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--text)" }}
                />
              )}
            </div>

            {subError && (
              <div
                className="px-3 py-2 rounded-[8px] border text-xs flex items-center gap-2"
                style={{
                  borderColor: "rgba(248, 113, 113, 0.35)",
                  backgroundColor: "rgba(248, 113, 113, 0.08)",
                  color: "var(--err)",
                }}
              >
                <WarningCircle size={14} />
                <span>{subError}</span>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
              <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ color: "var(--muted)" }}>
                <input
                  type="checkbox"
                  checked={checkOnAdd}
                  onChange={(e) => setCheckOnAdd(e.target.checked)}
                  className="accent-[#F4F4F6]"
                />
                <span>Проверить работоспособность узлов после добавления</span>
              </label>

              <button
                type="submit"
                disabled={submitting}
                className="btn-tactile px-4 py-1.5 text-xs font-semibold cursor-pointer disabled:opacity-55"
                style={{ backgroundColor: "var(--text)", color: "#0A0A0C" }}
              >
                {submitting ? "Импорт..." : "Добавить"}
              </button>
            </div>
          </motion.form>
        )}
      </AnimatePresence>

      {/* Subscriptions Management Strip */}
      {subList.length > 0 && (
        <div className="card-mono p-3.5 sm:p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
              Подписки ({subList.length})
            </span>
            <button
              type="button"
              disabled={busySubId !== null}
              onClick={handleRefreshAllSubs}
              title="Обновить все подписки"
              className="btn-tactile px-2.5 py-1 text-xs border flex items-center gap-1.5 cursor-pointer disabled:opacity-50 hover:bg-[#1B1B21]"
              style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--silver)" }}
            >
              <ArrowsClockwise size={12} className={busySubId === "ALL" ? "orb-spinner" : ""} />
              <span>Обновить все</span>
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {subList.map((sub) => {
              const isBusy = busySubId === sub.id;
              const trafficStr = fmtTraffic(sub);
              return (
                <div
                  key={sub.id}
                  className="px-3 py-2.5 rounded-[10px] border flex items-center justify-between gap-3"
                  style={{
                    backgroundColor: "var(--bg)",
                    borderColor: sub.last_error ? "rgba(248, 113, 113, 0.35)" : "var(--line)",
                    opacity: sub.enabled ? 1 : 0.6,
                  }}
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <button
                        type="button"
                        role="switch"
                        aria-checked={sub.enabled}
                        aria-label={`Включить подписку ${sub.name}`}
                        onClick={() => handleToggleSub(sub)}
                        className="w-7 h-4 rounded-full p-0.5 border shrink-0 cursor-pointer transition-colors"
                        style={{
                          backgroundColor: sub.enabled ? "var(--text)" : "var(--surface)",
                          borderColor: sub.enabled ? "var(--text)" : "var(--line-strong)",
                        }}
                      >
                        <span
                          className="block rounded-full transition-transform duration-150"
                          style={{
                            width: 10,
                            height: 10,
                            backgroundColor: sub.enabled ? "#0A0A0C" : "var(--muted)",
                            transform: sub.enabled ? "translateX(12px)" : "translateX(0)",
                          }}
                        />
                      </button>
                      <span className="text-xs font-medium truncate" style={{ color: "var(--text)" }}>
                        {sub.name}
                      </span>
                      <span className="text-[11px] font-mono-tech shrink-0" style={{ color: "var(--ok)" }}>
                        {sub.live_count}/{sub.node_count}
                      </span>
                    </div>

                    <div className="text-[11px] font-mono-tech truncate" style={{ color: sub.last_error ? "var(--err)" : "var(--faint)" }}>
                      {sub.last_error
                        ? sub.last_error
                        : trafficStr
                          ? `${trafficStr} · ${sub.url || "ручной импорт"}`
                          : sub.url || "ручной импорт"}
                    </div>
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      disabled={loading}
                      onClick={() => onCheckNodes(sub.id)}
                      title="Проверить узлы подписки"
                      aria-label={`Проверить подписку ${sub.name}`}
                      className="w-7 h-7 rounded-[7px] border flex items-center justify-center cursor-pointer hover:bg-[#1B1B21]"
                      style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--silver)" }}
                    >
                      <Pulse size={13} />
                    </button>
                    {sub.url && (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => handleRefreshSub(sub.id)}
                        title="Обновить подписку"
                        aria-label={`Обновить подписку ${sub.name}`}
                        className="w-7 h-7 rounded-[7px] border flex items-center justify-center cursor-pointer hover:bg-[#1B1B21]"
                        style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--silver)" }}
                      >
                        <ArrowsClockwise size={13} className={isBusy ? "orb-spinner" : ""} />
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleDeleteSub(sub.id)}
                      title="Удалить подписку"
                      aria-label={`Удалить подписку ${sub.name}`}
                      className="w-7 h-7 rounded-[7px] border flex items-center justify-center cursor-pointer hover:bg-[#2E1A1C] hover:text-[#F87171]"
                      style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--muted)" }}
                    >
                      <Trash size={13} />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Filter & Search Bar (Zero Native Selects) */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px] max-w-xs">
          <MagnifyingGlass
            size={14}
            className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
            style={{ color: "var(--faint)" }}
          />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск узла, страны или протокола..."
            aria-label="Поиск узлов"
            className="w-full pl-8 pr-3 py-1.5 text-xs rounded-[10px] border"
            style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
          />
        </div>

        <GraphiteDropdown
          value={country}
          options={countryOptions}
          onChange={setCountry}
          ariaLabel="Фильтр по стране"
          mono
        />

        <GraphiteDropdown
          value={sourceFilter}
          options={sourceOptions}
          onChange={setSourceFilter}
          ariaLabel="Фильтр по источнику"
        />

        <GraphiteDropdown
          value={sortBy}
          options={sortOptions}
          onChange={(v) => setSortBy(v as SortKey)}
          ariaLabel="Сортировка узлов"
        />
      </div>

      {/* Nodes Table */}
      <section className="card-mono overflow-x-auto">
        {!data?.available && (data?.nodes?.length ?? 0) === 0 ? (
          <div className="py-12 px-4 text-center space-y-2 text-xs" style={{ color: "var(--muted)" }}>
            <div className="text-sm font-medium" style={{ color: "var(--text)" }}>
              Нет загруженных серверов
            </div>
            <div style={{ color: "var(--faint)" }}>
              Добавьте URL-подписку или вставьте ссылки VLESS/Trojan/Shadowsocks, либо используйте режим WARP.
            </div>
            <div className="pt-2">
              <button
                type="button"
                onClick={() => setShowAddForm(true)}
                className="btn-tactile px-3.5 py-1.5 text-xs font-semibold cursor-pointer"
                style={{ backgroundColor: "var(--text)", color: "#0A0A0C" }}
              >
                Добавить первую подписку
              </button>
            </div>
          </div>
        ) : filtered.length === 0 ? (
          <div className="py-12 text-center text-xs" style={{ color: "var(--faint)" }}>
            Нет серверов по выбранному фильтру.
          </div>
        ) : (
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b" style={{ borderColor: "#23232A", color: "var(--faint)" }}>
                  <th className="py-2.5 pl-3 pr-1 font-medium w-8" aria-label="Избранное" />
                  <th className="py-2.5 px-3 font-medium">Узел</th>
                  <th className="py-2.5 px-3 font-medium">ISO</th>
                  <th className="py-2.5 px-3 font-medium">Протокол</th>
                  <th className="py-2.5 px-3 font-medium hidden sm:table-cell">Адрес</th>
                  <th className="py-2.5 px-3 font-medium">Задержка</th>
                  <th className="py-2.5 px-4 font-medium text-right">Статус</th>
                </tr>
              </thead>
              <tbody className="divide-graphite font-mono-tech">
                {filtered.map((n) => {
                  const isCur = n.tag === data?.active_tag;
                  const isChecking = n.health?.status === "checking";
                  const badge = getHealthBadge(n);
                  const pingPct = n.latency > 0 ? Math.min(100, Math.round((n.latency / 450) * 100)) : 0;

                  return (
                    <tr
                      key={n.tag}
                      onClick={() => onSelectNode(n.tag)}
                      className="cursor-pointer transition-colors hover:bg-[#1B1B21]"
                      style={isCur ? { backgroundColor: "rgba(244, 244, 246, 0.05)" } : undefined}
                    >
                      <td className="py-2.5 pl-3 pr-1">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggleFavorite(n.tag, !n.favorite);
                          }}
                          title={n.favorite ? "Убрать из избранного" : "Добавить в избранное"}
                          aria-label={n.favorite ? `Убрать ${n.name} из избранного` : `Добавить ${n.name} в избранное`}
                          className="w-6 h-6 rounded-[6px] flex items-center justify-center cursor-pointer hover:bg-[#23232A] transition-colors"
                          style={{ color: n.favorite ? "var(--text)" : "var(--faint)" }}
                        >
                          <Star size={13} weight={n.favorite ? "fill" : "regular"} />
                        </button>
                      </td>
                      <td className="py-2.5 px-3 max-w-[260px]">
                        <div className="flex items-center gap-2 min-w-0">
                          <span
                            className="w-1 h-4 rounded-full shrink-0"
                            style={{ backgroundColor: isCur ? "var(--text)" : "transparent" }}
                          />
                          <div className="min-w-0">
                            <div
                              className="truncate font-sans font-medium"
                              style={{ color: isCur ? "var(--text)" : "var(--silver)" }}
                              title={n.name}
                            >
                              {n.name}
                            </div>
                            <div className="text-[10px] truncate" style={{ color: "var(--faint)" }}>
                              {n.sub_name ? `${n.sub_name} · ${n.tag}` : n.tag}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <span
                          className="px-1.5 py-0.5 rounded border"
                          style={{ borderColor: "var(--line-strong)", color: "var(--text)" }}
                        >
                          {n.country}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap" style={{ color: "var(--muted)" }}>
                        {n.proto}
                      </td>
                      <td className="py-2.5 px-3 hidden sm:table-cell max-w-[170px] truncate" style={{ color: "var(--faint)" }}>
                        {n.server}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        {isChecking ? (
                          <div className="skeleton-box h-3.5 w-16" />
                        ) : n.latency > 0 ? (
                          <div className="flex items-center gap-2">
                            <span style={{ color: "var(--text)" }}>{n.latency} ms</span>
                            <span className="w-10 h-1 rounded overflow-hidden hidden md:block" style={{ backgroundColor: "var(--line)" }}>
                              <span
                                className="block h-full"
                                style={{
                                  width: `${pingPct}%`,
                                  backgroundColor: n.latency < 140 ? "var(--ok)" : "var(--silver)",
                                }}
                              />
                            </span>
                          </div>
                        ) : (
                          <span style={{ color: "var(--faint)" }}>—</span>
                        )}
                      </td>
                      <td className="py-2.5 px-4 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-2">
                          <span style={{ color: badge.color }}>{badge.label}</span>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onCheckNodes(undefined, [n.tag]);
                            }}
                            title="Проверить этот узел"
                            aria-label={`Проверить узел ${n.name}`}
                            className="w-6 h-6 rounded-[6px] border flex items-center justify-center cursor-pointer hover:bg-[#23232A]"
                            style={{ borderColor: "var(--line)", color: "var(--muted)" }}
                          >
                            <CheckCircle size={12} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
        )}
      </section>
    </section>
  );
}
