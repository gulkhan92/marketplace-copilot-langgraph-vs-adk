import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Mode } from "./charts/theme";

export type Preference = "light" | "dark" | "system";
type ThemeState = { mode: Mode; preference: Preference; setPreference: (p: Preference) => void };

const ThemeContext = createContext<ThemeState | null>(null);
const KEY = "app-theme";

const systemMode = (): Mode => (window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light");

function stored(): Preference {
  try {
    const value = window.localStorage.getItem(KEY);
    if (value === "light" || value === "dark" || value === "system") return value;
  } catch {
    /* storage can be blocked */
  }
  return "dark"; // the application defaults to its dark theme
}

/**
 * The application theme. The public site stays light: the `dark` class is set on the root only while
 * the application is mounted. The choice is a per-person convenience kept in localStorage.
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<Preference>(stored);
  const [system, setSystem] = useState<Mode>(systemMode);
  const mode: Mode = preference === "system" ? system : preference;

  useEffect(() => {
    const query = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!query) return;
    const onChange = () => setSystem(query.matches ? "dark" : "light");
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", mode === "dark");
    root.style.colorScheme = mode;
    return () => {
      root.classList.remove("dark");
      root.style.colorScheme = "";
    };
  }, [mode]);

  const setPreference = useCallback((next: Preference) => {
    setPreferenceState(next);
    try {
      window.localStorage.setItem(KEY, next);
    } catch {
      /* the choice still applies for this visit */
    }
  }, []);

  const value = useMemo(() => ({ mode, preference, setPreference }), [mode, preference, setPreference]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeState {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside ThemeProvider");
  return ctx;
}
