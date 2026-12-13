import { DownloadSimple, Plus, UploadSimple, X } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";
import { api, type AppSettings, type AppState } from "../api";

interface SettingsViewProps {
  state: AppState;
  onSave: (patch: Partial<AppSettings>) => void;
  onReload: () => void;
}

const PATH_LABELS: Record<string, string> = {
  opencode_app: "OpenCode Desktop (AppImage / exe)",
  opencode_cli: "OpenCode CLI",
  local_profiles_db: "Локальная база профилей (read-only)",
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
        <div className="text-xs font-medium" style={{ color: "var(--text)" }}>
          {title}
        </div>
        <div className="text-xs mt-0.5" style={{ color: "var(--faint)" }}>
          {desc}
        </div>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className="w-10 rounded-full p-0.5 border shrink-0 transition-colors cursor-pointer"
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

export function SettingsView({ state, onSave, onReload }: SettingsViewProps) {
  const [maxTries, setMaxTries] = useState(state.settings.max_tries);
  const [newCountry, setNewCountry] = useState("");
  const [backupStatus, setBackupStatus] = useState<{ text: string; err?: boolean } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setMaxTries(state.settings.max_tries);
  }, [state.settings.max_tries]);

  const handleAddCountry = (e: React.FormEvent) => {
    e.preventDefault();
    const cc = newCountry.trim().toUpperCase();
    if (!/^[A-Z]{2}$/.test(cc)) return;
    if (!state.settings.excluded_countries.includes(cc)) {
      onSave({ excluded_countries: [...state.settings.excluded_countries, cc] });
    }
    setNewCountry("");
  };

  const handleRemoveCountry = (cc: string) => {
    onSave({
      excluded_countries: state.settings.excluded_countries.filter((c) => c !== cc),
    });
  };

  const handleExportBackup = async () => {
    setBackupStatus(null);
    try {
      const data = await api.exportBackup();
      const json = JSON.stringify(data, null, 2);
      const blob = new Blob([json], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `shluz-backup-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
      setBackupStatus({ text: "Резервная копия сохранена в JSON" });
    } catch (err) {
      setBackupStatus({
        text: err instanceof Error ? err.message : "Не удалось экспортировать резервную копию",
        err: true,
      });
    }
  };

  const handleImportFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBackupStatus(null);
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as Record<string, unknown>;
      await api.importBackup(parsed);
      onReload();
      setBackupStatus({ text: "Резервная копия успешно восстановлена" });
    } catch (err) {
      setBackupStatus({
        text: err instanceof Error ? err.message : "Некорректный файл резервной копии",
        err: true,
      });
    }
  };

  return (
    <section className="p-4 sm:p-6 space-y-5 max-w-[960px]">
      <div>
        <h1 className="text-lg font-semibold tracking-tight" style={{ color: "var(--text)" }}>
          Настройки Shluz
        </h1>
        <p className="text-xs mt-0.5" style={{ color: "var(--muted)" }}>
          Поведение десктоп-приложения, автоподключение, резервные копии и параметры ротации
        </p>
      </div>

      {/* Desktop Integration & Automation */}
      <div className="card-mono px-5 py-2 divide-graphite">
        <ToggleRow
          title="Автоподключение при запуске"
          desc="Автоматически поднимает туннель в последнем выбранном режиме при открытии приложения"
          checked={Boolean(state.settings.auto_connect)}
          onChange={(v) => onSave({ auto_connect: v })}
        />
        <ToggleRow
          title="Автосброс флага free-limit"
          desc="Очищает локальный флаг лимита в базе OpenCode после успешной смены IP"
          checked={Boolean(state.settings.auto_reset_quota)}
          onChange={(v) => onSave({ auto_reset_quota: v })}
        />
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

      {/* Rotation & Excluded Countries */}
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
              onChange={(e) => setMaxTries(Math.max(1, Math.min(50, Number(e.target.value) || 15)))}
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
          <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
            {state.settings.excluded_countries.map((cc) => (
              <span
                key={cc}
                className="inline-flex items-center gap-1 px-2 py-1 text-xs font-mono-tech rounded-[7px] border"
                style={{ borderColor: "var(--line-strong)", backgroundColor: "var(--bg)", color: "var(--silver)" }}
              >
                <span>{cc}</span>
                <button
                  type="button"
                  onClick={() => handleRemoveCountry(cc)}
                  aria-label={`Убрать страну ${cc}`}
                  className="hover:text-[#F87171] cursor-pointer"
                  style={{ color: "var(--faint)" }}
                >
                  <X size={11} />
                </button>
              </span>
            ))}
            <form onSubmit={handleAddCountry} className="inline-flex items-center gap-1">
              <input
                type="text"
                maxLength={2}
                value={newCountry}
                onChange={(e) => setNewCountry(e.target.value.toUpperCase())}
                placeholder="ISO"
                aria-label="Добавить код страны"
                className="w-14 px-2 py-1 text-xs font-mono-tech uppercase rounded-[7px] border"
                style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--text)" }}
              />
              <button
                type="submit"
                aria-label="Добавить исключение"
                className="w-7 h-7 rounded-[7px] border flex items-center justify-center cursor-pointer hover:bg-[#1B1B21]"
                style={{ backgroundColor: "var(--bg)", borderColor: "var(--line)", color: "var(--silver)" }}
              >
                <Plus size={12} />
              </button>
            </form>
          </div>
        </div>
      </div>

      {/* Backup Export / Import */}
      <div className="card-mono p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1">
          <h2 className="text-xs font-medium uppercase tracking-wider" style={{ color: "var(--muted)" }}>
            Резервное копирование
          </h2>
          <p className="text-xs" style={{ color: "var(--faint)" }}>
            Экспорт и восстановление настроек, подписок и списка избранных узлов в формате JSON
          </p>
          {backupStatus && (
            <p className="text-xs pt-0.5" style={{ color: backupStatus.err ? "var(--err)" : "var(--ok)" }}>
              {backupStatus.text}
            </p>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={handleExportBackup}
            className="btn-tactile px-3 py-1.5 text-xs font-medium border flex items-center gap-1.5 cursor-pointer hover:bg-[#1B1B21]"
            style={{ backgroundColor: "var(--bg)", borderColor: "var(--line-strong)", color: "var(--text)" }}
          >
            <DownloadSimple size={14} />
            <span>Экспорт</span>
          </button>

          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="btn-tactile px-3 py-1.5 text-xs font-medium border flex items-center gap-1.5 cursor-pointer hover:bg-[#1B1B21]"
            style={{ backgroundColor: "var(--bg)", borderColor: "var(--line-strong)", color: "var(--silver)" }}
          >
            <UploadSimple size={14} />
            <span>Импорт</span>
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept="application/json,.json"
            onChange={handleImportFile}
            className="hidden"
          />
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
