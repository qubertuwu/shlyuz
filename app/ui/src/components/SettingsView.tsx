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

function ToggleRow({
  title,
  desc,
  checked,
  onChange,
}: {
  title: string;
  desc: string;
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <div>
        <div className="text-xs font-medium" style={{ color: "var(--text)" }}>{title}</div>
        <div className="text-xs mt-0.5" style={{ color: "var(--faint)" }}>{desc}</div>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className="w-10 h-5.5 rounded-full p-0.5 border shrink-0 transition-colors cursor-pointer"
        style={{
          height: 22,
          backgroundColor: checked ? "var(--text)" : "var(--bg)",
          borderColor: checked ? "var(--text)" : "var(--line-strong)",
        }}
      >
        <span
          className="block rounded-full transition-transform duration-150"
          style={{
            width: 16,
            height: 16,
            backgroundColor: checked ? "#0A0A0C" : "var(--muted)",
            transform: checked ? "translateX(18px)" : "translateX(0)",
          }}
        />
      </button>
    </div>
  );
}

export function SettingsView({ state, onSave }: SettingsViewProps) {
  const [maxTries, setMaxTries] = useState(state.settings.max_tries);

  return (
    <section className="p-5 sm:p-6 space-y-6 max-w-[960px]">
      <div>
        <h1 className="text-lg font-semibold tracking-tight" style={{ color: "var(--text)" }}>
          Настройки Shluz
        </h1>
        <p className="text-xs mt-0.5" style={{ color: "var(--muted)" }}>
          Поведение десктоп-приложения, системного трея и параметры ротации
        </p>
      </div>

      {/* Desktop Integration */}
      <div className="card-mono px-5 py-2 divide-y" style={{ borderColor: "var(--line)" }}>
        <ToggleRow
          title="Сворачивать в системный трей при закрытии"
          desc="Окно скрывается в трей, а туннель продолжает работать в фоне"
          checked={state.settings.minimize_to_tray}
          onChange={(v) => onSave({ minimize_to_tray: v })}
        />
        <ToggleRow
          title="Запускать Shluz при входе в систему"
          desc="Создаёт ~/.config/autostart/shluz.desktop с тихим стартом в трей"
          checked={state.settings.autostart}
          onChange={(v) => onSave({ autostart: v })}
        />
        <ToggleRow
          title="Системные уведомления"
          desc="Показывать уведомление при подключении, смене IP или достижении лимита"
          checked={state.settings.notifications}
          onChange={(v) => onSave({ notifications: v })}
        />
        <ToggleRow
          title="Автозапуск OpenCode Desktop после подключения"
          desc="Открывает клиент автоматически с переменными прокси после 200 OK"
          checked={state.settings.auto_launch_app}
          onChange={(v) => onSave({ auto_launch_app: v })}
        />
      </div>

      {/* Rotation Settings */}
      <div className="card-mono p-5 grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="space-y-2">
          <label htmlFor="max-tries" className="block text-xs font-medium" style={{ color: "var(--muted)" }}>
            Максимум попыток ротации (--max-tries)
          </label>
          <div className="flex items-center gap-2">
            <input
              id="max-tries"
              type="number"
              min={1}
              max={50}
              value={maxTries}
              onChange={(e) => setMaxTries(Number(e.target.value) || 15)}
              className="w-28 px-3 py-1.5 text-xs font-mono-tech rounded-[9px] border"
              style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--text)" }}
            />
            <button
              type="button"
              onClick={() => onSave({ max_tries: maxTries })}
              className="btn-tactile px-3.5 py-1.5 text-xs font-semibold cursor-pointer"
              style={{ backgroundColor: "var(--text)", color: "#0A0A0C" }}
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
                className="px-2 py-1 text-xs font-mono-tech rounded-[7px] border"
                style={{ borderColor: "var(--line-strong)", backgroundColor: "var(--bg)", color: "var(--silver)" }}
              >
                {cc}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Environment Paths */}
      <div className="card-mono p-5 space-y-4">
        <h2 className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
          Пути окружения
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {Object.entries(state.paths).map(([key, info]) => (
            <div key={key} className="space-y-1">
              <div className="flex items-center justify-between text-xs">
                <span style={{ color: "var(--muted)" }}>{PATH_LABELS[key] || key}</span>
                <span style={{ color: info.exists ? "var(--ok)" : "var(--err)" }}>
                  {info.exists ? "Найден" : "Нет файла"}
                </span>
              </div>
              <input
                type="text"
                readOnly
                value={info.path}
                className="w-full px-3 py-1.5 text-xs font-mono-tech rounded-[9px] border"
                style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--silver)" }}
              />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
