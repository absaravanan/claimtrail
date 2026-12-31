import { create } from 'zustand';
import { APP_SLUG } from '../config/appConfig';

export type ThemePreference = 'light' | 'dark' | 'system';
export type ColorMode = 'light' | 'dark';

const STORAGE_KEY = `${APP_SLUG}-theme`;

function getSystemMode(): ColorMode {
  if (typeof window === 'undefined') return 'light';
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function resolveColorMode(theme: ThemePreference): ColorMode {
  return theme === 'system' ? getSystemMode() : theme;
}

function readInitialTheme(): ThemePreference {
  if (typeof window === 'undefined') return 'system';
  const saved = window.localStorage.getItem(STORAGE_KEY);
  if (saved === 'light' || saved === 'dark' || saved === 'system') return saved;
  return 'system';
}

export function syncDocumentTheme(mode: ColorMode) {
  if (typeof document === 'undefined') return;
  document.documentElement.classList.toggle('dark', mode === 'dark');
  document.documentElement.setAttribute('data-color-mode', mode);
}

interface ThemeState {
  theme: ThemePreference;
  colorMode: ColorMode;
  setTheme: (theme: ThemePreference) => void;
  syncWithSystem: () => void;
}

export const useThemeStore = create<ThemeState>((set, get) => ({
  theme: readInitialTheme(),
  colorMode: resolveColorMode(readInitialTheme()),
  setTheme: (theme) => {
    const mode = resolveColorMode(theme);
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(STORAGE_KEY, theme);
    }
    syncDocumentTheme(mode);
    set({ theme, colorMode: mode });
  },
  syncWithSystem: () => {
    if (get().theme !== 'system') return;
    const mode = getSystemMode();
    syncDocumentTheme(mode);
    set({ colorMode: mode });
  },
}));

