import { useState } from "react";
import type { AppSettings, AppState } from "../api";

interface SettingsViewProps {
  state: AppState;
  onSave: (patch: Partial<AppSettings>) => void;
}

const PATH_LABELS: Record<string, string> = {
  opencode_app: "OpenCode Desktop (AppImage / exe)",
  opencode_cli: "OpenCode CLI",
  throne_db: "Локальная база VLESS-профилей (read-only)",
  drafts_db: "База лимитов drafts.sqlite",
  sing_box: "Бинарник sing-box",
  usque: "Бинарник usque (WARP)",
};

export function SettingsView({ state, onSave }: SettingsViewProps) {
  const [maxTries, setMaxTries] = useState(state.settings.max_tries);
  const [autoLaunch, setAutoLaunch] = useState(state.settings.auto_launch_app);

  return (
    <section className="flex-1 p-6 space-y-8 max-w-4xl">
      <div className="space-y-4">
        <h2 className="text-sm font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
          Пути окружения
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {Object.entries(state.paths).map(([key, info]) => (
            <div key={key} className="space-y-1.5">
              <label className="block text-xs font-medium" style={{ color: "var(--muted)" }}>
                {PATH_LABELS[key] || key}
              </label>
              <input
                type="text"
                readOnly
                value={info.path}
                className="w-full px-3 py-2 text-xs font-mono-tech rounded-[10px] border"
                style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
              />
              <span className="block text-xs" style={{ color: info.exists ? "var(--ok)" : "var(--err)" }}>
                {info.exists ? "Найден" : "Не найден по стандартному пути"}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="pt-6 border-t space-y-5" style={{ borderColor: "var(--line)" }}>
        <h2 className="text-sm font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
          Параметры ротации
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="space-y-2">
            <label htmlFor="max-tries" className="block text-xs font-medium" style={{ color: "var(--muted)" }}>
              Максимум попыток на проход (--max-tries)
            </label>
            <div className="flex items-center gap-2">
              <input
                id="max-tries"
                type="number"
                min={1}
                max={50}
                value={maxTries}
                onChange={(e) => setMaxTries(Number(e.target.value) || 15)}
                className="w-28 px-3 py-2 text-xs font-mono-tech rounded-[10px] border"
                style={{ backgroundColor: "var(--surface)", borderColor: "var(--line)", color: "var(--text)" }}
              />
              <button
                type="button"
                onClick={() => onSave({ max_tries: maxTries, auto_launch_app: autoLaunch })}
                className="btn-tactile px-3.5 py-2 text-xs font-semibold cursor-pointer"
                style={{ backgroundColor: "var(--accent)", color: "#0E0F11" }}
              >
                Сохранить
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <span className="block text-xs font-medium" style={{ color: "var(--muted)" }}>
              Исключённые страны (ISO)
            </span>
            <div className="flex flex-wrap gap-1.5 pt-1">
              {state.settings.excluded_countries.map((cc) => (
                <span
                  key={cc}
                  className="px-2 py-1 text-xs font-mono-tech rounded border"
                  style={{ borderColor: "var(--line)", backgroundColor: "var(--surface)", color: "var(--text)" }}
                >
                  {cc}
                </span>
              ))}
            </div>
          </div>
        </div>

        <label className="flex items-center gap-2.5 text-xs cursor-pointer" style={{ color: "var(--muted)" }}>
          <input
            type="checkbox"
            checked={autoLaunch}
            onChange={(e) => {
              setAutoLaunch(e.target.checked);
              onSave({ auto_launch_app: e.target.checked });
            }}
            className="accent-[#E0A458]"
          />
          Автоматически запускать OpenCode Desktop после успешного подключения
        </label>
      </div>
    </section>
  );
}
