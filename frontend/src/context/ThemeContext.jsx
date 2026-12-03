/**
 * ThemeContext — manages dark / light theme.
 * Persists choice to localStorage (browser) AND %LOCALAPPDATA%\AutoClean\settings.json
 * via PyWebView so theme preference survives restarts of the packaged .exe.
 */
import { createContext, useContext, useState, useEffect, useRef } from 'react'
import { getSettings, saveSettings, isPyWebView } from '../services/pywebview'

const ThemeContext = createContext(null)

const STORAGE_KEY = 'autoclean-theme'

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem(STORAGE_KEY) || 'dark'
    } catch {
      return 'dark'
    }
  })
  const userToggledRef = useRef(false)

  // Apply data-theme to <html> whenever it changes
  useEffect(() => {
    const root = document.documentElement
    if (theme === 'light') {
      root.setAttribute('data-theme', 'light')
    } else {
      root.removeAttribute('data-theme')
    }
    try {
      localStorage.setItem(STORAGE_KEY, theme)
    } catch {
      // ignore
    }
  }, [theme])

  // Sync saved theme from Python settings.json when running in PyWebView
  useEffect(() => {
    const syncFromBackend = () => {
      if (!isPyWebView()) return
      getSettings()
        .then((cfg) => {
          if (userToggledRef.current) return
          if (cfg && !cfg.__stub && (cfg.theme === 'light' || cfg.theme === 'dark')) {
            setTheme(cfg.theme)
          }
        })
        .catch(() => {})
    }

    if (isPyWebView()) {
      syncFromBackend()
    } else {
      window.addEventListener('pywebviewready', syncFromBackend, { once: true })
      return () => window.removeEventListener('pywebviewready', syncFromBackend)
    }
  }, [])

  const toggleTheme = () => {
    userToggledRef.current = true
    const next = theme === 'dark' ? 'light' : 'dark'
    setTheme(next)
    if (isPyWebView()) {
      saveSettings({ theme: next }).catch(() => {})
    }
  }

  return (
    <ThemeContext.Provider value={{ theme, toggleTheme, isDark: theme === 'dark' }}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme must be used within ThemeProvider')
  return ctx
}
