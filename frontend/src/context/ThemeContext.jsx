/**
 * ThemeContext — manages dark / light theme.
 * Persists choice to localStorage (browser) AND %LOCALAPPDATA%\AutoClean\settings.json
 * via PyWebView so theme preference survives restarts of the packaged .exe.
 */
import { createContext, useContext, useState, useEffect, useRef, useCallback } from 'react'
import { getSettings, saveSettings, isPyWebView } from '../services/pywebview'

const ThemeContext = createContext(null)

const STORAGE_KEY = 'autoclean-theme'
const ACCENT_STORAGE_KEY = 'autoclean-accent'

const ACCENT_PALETTE = {
  purple: { dark: '#7c6af7', darkDim: 'rgba(124, 106, 247, 0.12)', light: '#6c5ce7', lightDim: 'rgba(108, 92, 231, 0.10)' },
  blue:   { dark: '#5b8af7', darkDim: 'rgba(91, 138, 247, 0.12)',  light: '#4a7cf7', lightDim: 'rgba(74, 124, 247, 0.10)' },
  green:  { dark: '#34d399', darkDim: 'rgba(52, 211, 153, 0.12)',  light: '#10b981', lightDim: 'rgba(16, 185, 129, 0.10)' },
  orange: { dark: '#fb923c', darkDim: 'rgba(251, 146, 60, 0.12)',  light: '#f97316', lightDim: 'rgba(249, 115, 22, 0.10)' },
}

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem(STORAGE_KEY) || 'dark'
    } catch {
      return 'dark'
    }
  })
  const [accentColor, setAccentColorState] = useState(() => {
    try {
      return localStorage.getItem(ACCENT_STORAGE_KEY) || 'purple'
    } catch {
      return 'purple'
    }
  })
  const userToggledRef = useRef(false)

  // Apply data-theme and accent CSS variables to <html> whenever they change
  useEffect(() => {
    const root = document.documentElement
    if (theme === 'light') {
      root.setAttribute('data-theme', 'light')
    } else {
      root.removeAttribute('data-theme')
    }
    const palette = ACCENT_PALETTE[accentColor] || ACCENT_PALETTE.purple
    root.style.setProperty('--accent-purple', theme === 'light' ? palette.light : palette.dark)
    root.style.setProperty('--accent-purple-dim', theme === 'light' ? palette.lightDim : palette.darkDim)
    try {
      localStorage.setItem(STORAGE_KEY, theme)
      localStorage.setItem(ACCENT_STORAGE_KEY, accentColor)
    } catch {
      // ignore
    }
  }, [theme, accentColor])

  // Sync saved theme & accent from Python settings.json when running in PyWebView
  useEffect(() => {
    const syncFromBackend = () => {
      if (!isPyWebView()) return
      getSettings()
        .then((cfg) => {
          if (userToggledRef.current) return
          if (cfg && !cfg.__stub) {
            if (cfg.theme === 'light' || cfg.theme === 'dark') {
              setTheme(cfg.theme)
            }
            if (cfg.accent_color && ACCENT_PALETTE[cfg.accent_color]) {
              setAccentColorState(cfg.accent_color)
            }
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

  const toggleTheme = useCallback(() => {
    userToggledRef.current = true
    setTheme((prev) => {
      const next = prev === 'dark' ? 'light' : 'dark'
      if (isPyWebView()) {
        saveSettings({ theme: next }).catch(() => {})
      }
      return next
    })
  }, [])

  const setAccentColor = useCallback((accent) => {
    if (!ACCENT_PALETTE[accent]) return
    userToggledRef.current = true
    setAccentColorState(accent)
    if (isPyWebView()) {
      saveSettings({ accent_color: accent }).catch(() => {})
    }
  }, [])

  return (
    <ThemeContext.Provider value={{ theme, toggleTheme, isDark: theme === 'dark', accentColor, setAccentColor }}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme must be used within ThemeProvider')
  return ctx
}
