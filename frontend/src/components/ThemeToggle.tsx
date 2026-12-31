import { Moon, Sun, MonitorCog } from 'lucide-react';
import { useThemeStore } from '../stores/themeStore';

export function ThemeToggle() {
  const theme = useThemeStore((s) => s.theme);
  const setTheme = useThemeStore((s) => s.setTheme);

  return (
    <div
      className="inline-flex items-center rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-1"
      role="group"
      aria-label="Theme toggle"
    >
      <button
        type="button"
        onClick={() => setTheme('light')}
        className={`inline-flex items-center gap-1.5 rounded-[8px] px-2 py-1 text-[11px] transition-colors ${
          theme === 'light'
            ? 'bg-[var(--alias-fill-neutral-neutral)] text-[var(--alias-text---icons-primary)]'
            : 'text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)]'
        }`}
        aria-pressed={theme === 'light'}
      >
        <Sun className="size-4" />
        Light
      </button>
      <button
        type="button"
        onClick={() => setTheme('dark')}
        className={`inline-flex items-center gap-1.5 rounded-[8px] px-2 py-1 text-[11px] transition-colors ${
          theme === 'dark'
            ? 'bg-[var(--alias-fill-neutral-neutral)] text-[var(--alias-text---icons-primary)]'
            : 'text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)]'
        }`}
        aria-pressed={theme === 'dark'}
      >
        <Moon className="size-4" />
        Dark
      </button>
      <button
        type="button"
        onClick={() => setTheme('system')}
        className={`inline-flex items-center gap-1.5 rounded-[8px] px-2 py-1 text-[11px] transition-colors ${
          theme === 'system'
            ? 'bg-[var(--alias-fill-neutral-neutral)] text-[var(--alias-text---icons-primary)]'
            : 'text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)]'
        }`}
        aria-pressed={theme === 'system'}
      >
        <MonitorCog className="size-4" />
        System
      </button>
    </div>
  );
}

