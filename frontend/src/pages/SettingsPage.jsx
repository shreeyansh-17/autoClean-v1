import { useState, useEffect } from 'react'
import {
  SlidersHorizontal,
  Sparkles,
  FileText,
  Shield,
  Info,
  Eye,
  EyeOff,
  Save,
  CheckCircle2,
  AlertCircle,
  Sun,
  Moon,
} from 'lucide-react'
import PyWebViewTest from '../components/PyWebViewTest/PyWebViewTest'
import { getSettings, saveSettings } from '../services/pywebview'
import { useTheme } from '../context/ThemeContext'
import styles from './SettingsPage.module.css'

function SettingsPage() {
  const { toggleTheme, isDark, accentColor, setAccentColor } = useTheme()
  const [activeTab, setActiveTab] = useState('general')
  const [showApiKey, setShowApiKey] = useState(false)
  const [apiKey, setApiKey] = useState('')
  const [maskedKey, setMaskedKey] = useState('')
  const [hasExistingKey, setHasExistingKey] = useState(false)

  // General state
  const [maxPreviewRows, setMaxPreviewRows] = useState(10)
  const [autoSave, setAutoSave] = useState(false)

  // Privacy state
  const [sendSampleValues, setSendSampleValues] = useState(true)

  // AI settings
  const [selectedModel, setSelectedModel] = useState('openai/gpt-oss-20b')
  const [temperature, setTemperature] = useState(0.1)
  const [confidence, setConfidence] = useState(0.75)
  const [userDataDir, setUserDataDir] = useState('')

  // Save feedback state
  const [saving, setSaving] = useState(false)
  const [saveMessage, setSaveMessage] = useState(null)

  // File defaults
  const [encoding, setEncoding] = useState('UTF-8')
  const [delimiter, setDelimiter] = useState('comma')
  const [hasHeader, setHasHeader] = useState(true)
  const [skipEmpty, setSkipEmpty] = useState(true)

  useEffect(() => {
    getSettings()
      .then((cfg) => {
        if (cfg && !cfg.__stub) {
          if (cfg.has_groq_api_key) {
            setHasExistingKey(true)
            setMaskedKey(cfg.masked_api_key || 'Configured')
          }
          const validModels = ['openai/gpt-oss-20b', 'openai/gpt-oss-120b', 'qwen/qwen3.8-27b']
          if (cfg.groq_model && validModels.includes(cfg.groq_model)) {
            setSelectedModel(cfg.groq_model)
          } else {
            setSelectedModel('openai/gpt-oss-20b')
          }
          if (typeof cfg.llm_temperature === 'number') setTemperature(cfg.llm_temperature)
          if (typeof cfg.confidence_threshold === 'number') setConfidence(cfg.confidence_threshold)
          if (typeof cfg.max_preview_rows === 'number') setMaxPreviewRows(cfg.max_preview_rows)
          if (typeof cfg.auto_save_outputs === 'boolean') setAutoSave(cfg.auto_save_outputs)
          if (typeof cfg.send_sample_values === 'boolean') setSendSampleValues(cfg.send_sample_values)
          if (cfg.accent_color) setAccentColor(cfg.accent_color)
          if (cfg.user_data_dir) setUserDataDir(cfg.user_data_dir)
          if (cfg.csv_encoding) setEncoding(cfg.csv_encoding)
          if (cfg.csv_delimiter) setDelimiter(cfg.csv_delimiter)
          if (typeof cfg.csv_has_header === 'boolean') setHasHeader(cfg.csv_has_header)
          if (typeof cfg.csv_skip_empty === 'boolean') setSkipEmpty(cfg.csv_skip_empty)
        }
      })
      .catch((err) => console.warn('Could not load settings:', err))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleSaveSettings = async () => {
    setSaving(true)
    setSaveMessage(null)
    try {
      const clampedPreview = Math.max(5, Math.min(200, Number(maxPreviewRows) || 10))
      setMaxPreviewRows(clampedPreview)
      const payload = {
        accent_color: accentColor,
        max_preview_rows: clampedPreview,
        auto_save_outputs: autoSave,
        send_sample_values: sendSampleValues,
        groq_model: selectedModel,
        llm_temperature: temperature,
        confidence_threshold: confidence,
        csv_encoding: encoding,
        csv_delimiter: delimiter,
        csv_has_header: hasHeader,
        csv_skip_empty: skipEmpty,
      }
      if (apiKey.trim()) {
        payload.groq_api_key = apiKey.trim()
      }
      const res = await saveSettings(payload)
      if (res && res.status === 'success') {
        setSaveMessage({ type: 'success', text: 'Settings saved successfully to Windows user profile.' })
        if (apiKey.trim()) {
          setHasExistingKey(true)
          setMaskedKey(`${apiKey.trim().slice(0, 4)}...${apiKey.trim().slice(-4)}`)
          setApiKey('')
        }
      } else {
        setSaveMessage({ type: 'error', text: res?.message || 'Failed to save settings.' })
      }
    } catch (err) {
      setSaveMessage({ type: 'error', text: err?.message || 'Error communicating with backend.' })
    } finally {
      setSaving(false)
      setTimeout(() => setSaveMessage(null), 5000)
    }
  }

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <h1 className={styles.title}>Settings</h1>
        <p className={styles.subtitle}>
          Configure pipeline defaults, AI inference parameters, file parsers, and UI preferences.
        </p>
      </header>

      <div className={styles.layout}>
        {/* Left Sub-nav */}
        <aside className={styles.sidebarNav}>
          <div className="card" style={{ padding: 6 }}>
            {[
              { key: 'general', label: 'General', icon: SlidersHorizontal },
              { key: 'ai', label: 'AI Configuration', icon: Sparkles },
              { key: 'files', label: 'File Defaults', icon: FileText },
              { key: 'privacy', label: 'Privacy & Data', icon: Shield },
              { key: 'about', label: 'About', icon: Info },
            ].map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                onClick={() => setActiveTab(key)}
                className={[
                  styles.navItem,
                  activeTab === key ? styles.navItemActive : '',
                ].join(' ')}
              >
                <Icon size={15} strokeWidth={1.75} />
                <span>{label}</span>
              </button>
            ))}
          </div>
        </aside>

        {/* Right Settings Content */}
        <div className={styles.mainContent}>
          {/* GENERAL */}
          {activeTab === 'general' && (
            <div className={styles.sectionStack}>
              {saveMessage && (
                <div
                  className="card"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: '12px 16px',
                    borderColor: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
                    backgroundColor: saveMessage.type === 'success' ? 'rgba(34, 197, 94, 0.1)' : 'rgba(239, 68, 68, 0.1)',
                  }}
                >
                  {saveMessage.type === 'success' ? (
                    <CheckCircle2 size={18} color="var(--accent-green)" />
                  ) : (
                    <AlertCircle size={18} color="var(--accent-red)" />
                  )}
                  <span style={{ fontSize: 13, color: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)' }}>
                    {saveMessage.text}
                  </span>
                </div>
              )}

              <div className="card">
                <h3 className={styles.cardHeading}>Interface Appearance</h3>
                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Desktop Theme</div>
                    <div className={styles.settingDesc}>Select color mode for desktop interface.</div>
                  </div>
                  <div className={styles.themeToggleGroup}>
                    <button
                      className={[styles.themeBtn, !isDark ? styles.themeBtnActive : ''].join(' ')}
                      onClick={() => !isDark ? null : toggleTheme()}
                      title="Switch to Light Mode"
                    >
                      <Sun size={14} strokeWidth={1.75} />
                      Light Mode
                    </button>
                    <button
                      className={[styles.themeBtn, isDark ? styles.themeBtnActive : ''].join(' ')}
                      onClick={() => isDark ? null : toggleTheme()}
                      title="Switch to Dark Mode"
                    >
                      <Moon size={14} strokeWidth={1.75} />
                      Dark Mode
                    </button>
                  </div>
                </div>

                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Accent Color</div>
                    <div className={styles.settingDesc}>Controls focus rings, badges, and primary buttons.</div>
                  </div>
                  <div className={styles.colorSwatches}>
                    {[
                      { key: 'purple', color: '#7c6af7' },
                      { key: 'blue', color: '#5b8af7' },
                      { key: 'green', color: '#34d399' },
                      { key: 'orange', color: '#fb923c' },
                    ].map((c) => (
                      <button
                        key={c.key}
                        onClick={() => setAccentColor(c.key)}
                        className={[
                          styles.swatch,
                          accentColor === c.key ? styles.swatchActive : '',
                        ].join(' ')}
                        style={{ background: c.color }}
                        title={`Use ${c.key} accent`}
                      />
                    ))}
                  </div>
                </div>
              </div>

              <div className="card">
                <h3 className={styles.cardHeading}>Processing & Display</h3>
                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Max Preview Rows</div>
                    <div className={styles.settingDesc}>Number of rows rendered in dataset preview tables (5–200).</div>
                  </div>
                  <input
                    type="number"
                    min="5"
                    max="200"
                    value={maxPreviewRows}
                    onChange={(e) => setMaxPreviewRows(Number(e.target.value))}
                    className={styles.numberInput}
                  />
                </div>

                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Auto-Save Cleaned Outputs</div>
                    <div className={styles.settingDesc}>Automatically write a &lt;name&gt;_cleaned.csv copy when cleaning finishes.</div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={autoSave}
                    onClick={() => setAutoSave(!autoSave)}
                    className={[styles.toggle, autoSave ? styles.toggleOn : ''].join(' ')}
                  >
                    <span className={styles.toggleThumb} />
                  </button>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
                <button
                  className="btn btn-primary"
                  onClick={handleSaveSettings}
                  disabled={saving}
                  style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 20px' }}
                >
                  <Save size={16} strokeWidth={2} />
                  <span>{saving ? 'Saving...' : 'Save Settings'}</span>
                </button>
              </div>
            </div>
          )}

          {/* AI CONFIG */}
          {activeTab === 'ai' && (
            <div className={styles.sectionStack}>
              {saveMessage && (
                <div
                  className="card"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: '12px 16px',
                    borderColor: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
                    backgroundColor: saveMessage.type === 'success' ? 'rgba(34, 197, 94, 0.1)' : 'rgba(239, 68, 68, 0.1)',
                  }}
                >
                  {saveMessage.type === 'success' ? (
                    <CheckCircle2 size={18} color="var(--accent-green)" />
                  ) : (
                    <AlertCircle size={18} color="var(--accent-red)" />
                  )}
                  <span style={{ fontSize: 13, color: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)' }}>
                    {saveMessage.text}
                  </span>
                </div>
              )}

              <div className="card">
                <h3 className={styles.cardHeading}>Model Provider & Credentials</h3>
                <div className={styles.settingRow}>
                  <div style={{ flex: 1 }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 }}>
                      <div className={styles.settingLabel}>Groq API Secret Key</div>
                      {hasExistingKey && (
                        <span className="badge badge-green" style={{ fontSize: 11 }}>
                          Active ({maskedKey})
                        </span>
                      )}
                    </div>
                    <div className={styles.settingDesc}>
                      Configured keys are saved securely to your local Windows user profile (never embedded or shared).
                    </div>
                    <div className={styles.keyInputRow} style={{ marginTop: 8 }}>
                      <input
                        type={showApiKey ? 'text' : 'password'}
                        value={apiKey}
                        placeholder={hasExistingKey ? 'Enter new key to update (starts with gsk_)' : 'Enter Groq API Key (gsk_...)'}
                        onChange={(e) => setApiKey(e.target.value)}
                        className={styles.keyInput}
                      />
                      <button
                        className="btn btn-secondary"
                        onClick={() => setShowApiKey(!showApiKey)}
                        title="Toggle visibility"
                      >
                        {showApiKey ? (
                          <EyeOff size={14} strokeWidth={1.75} />
                        ) : (
                          <Eye size={14} strokeWidth={1.75} />
                        )}
                      </button>
                    </div>
                  </div>
                </div>

                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Active Groq Reasoning Model</div>
                    <div className={styles.settingDesc}>Select the model used for recommendation generation and schema repair.</div>
                  </div>
                  <select
                    value={selectedModel}
                    onChange={(e) => setSelectedModel(e.target.value)}
                    className={styles.selectInput}
                  >
                    <option value="openai/gpt-oss-20b">openai/gpt-oss-20b (Recommended)</option>
                    <option value="openai/gpt-oss-120b">openai/gpt-oss-120b (High Quality)</option>
                    <option value="qwen/qwen3.8-27b">qwen/qwen3.8-27b (Fast Reasoning)</option>
                  </select>
                </div>
              </div>

              <div className="card">
                <h3 className={styles.cardHeading}>Inference Hyperparameters</h3>
                <div className={styles.settingRow}>
                  <div style={{ flex: 1 }}>
                    <div className={styles.labelWithVal}>
                      <span className={styles.settingLabel}>Sampling Temperature</span>
                      <span className="badge badge-purple">
                        {temperature} ({temperature <= 0.2 ? 'Deterministic' : temperature <= 0.6 ? 'Balanced' : 'Creative'})
                      </span>
                    </div>
                    <div className={styles.settingDesc}>
                      Controls output randomness (0.0 = deterministic, 1.0 = creative).
                    </div>
                    <input
                      type="range"
                      min="0"
                      max="1"
                      step="0.05"
                      value={temperature}
                      onChange={(e) => setTemperature(parseFloat(e.target.value))}
                      className={styles.slider}
                    />
                  </div>
                </div>

                <div className={styles.settingRow}>
                  <div style={{ flex: 1 }}>
                    <div className={styles.labelWithVal}>
                      <span className={styles.settingLabel}>Confidence Threshold</span>
                      <span className="badge badge-green">{Math.round(confidence * 100)}%</span>
                    </div>
                    <div className={styles.settingDesc}>
                      Minimum model confidence required to auto-approve proposed cleaning actions.
                    </div>
                    <input
                      type="range"
                      min="0.5"
                      max="0.99"
                      step="0.01"
                      value={confidence}
                      onChange={(e) => setConfidence(parseFloat(e.target.value))}
                      className={styles.slider}
                    />
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
                <button
                  className="btn btn-primary"
                  onClick={handleSaveSettings}
                  disabled={saving}
                  style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 20px' }}
                >
                  <Save size={16} strokeWidth={2} />
                  <span>{saving ? 'Saving...' : 'Save Settings'}</span>
                </button>
              </div>
            </div>
          )}

          {/* FILE DEFAULTS */}
          {activeTab === 'files' && (
            <div className={styles.sectionStack}>
              {saveMessage && (
                <div
                  className="card"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: '12px 16px',
                    borderColor: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
                    backgroundColor: saveMessage.type === 'success' ? 'rgba(34, 197, 94, 0.1)' : 'rgba(239, 68, 68, 0.1)',
                  }}
                >
                  {saveMessage.type === 'success' ? (
                    <CheckCircle2 size={18} color="var(--accent-green)" />
                  ) : (
                    <AlertCircle size={18} color="var(--accent-red)" />
                  )}
                  <span style={{ fontSize: 13, color: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)' }}>
                    {saveMessage.text}
                  </span>
                </div>
              )}

              <div className="card">
                <h3 className={styles.cardHeading}>Parser Defaults</h3>
                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Default Character Encoding</div>
                    <div className={styles.settingDesc}>Fallback charset for plain CSV and text files.</div>
                  </div>
                  <select
                    value={encoding}
                    onChange={(e) => setEncoding(e.target.value)}
                    className={styles.selectInput}
                  >
                    <option value="UTF-8">UTF-8 (Standard)</option>
                    <option value="UTF-16">UTF-16</option>
                    <option value="ISO-8859-1">ISO-8859-1 (Latin-1)</option>
                  </select>
                </div>

                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Default CSV Delimiter</div>
                    <div className={styles.settingDesc}>Column separator when auto-sniff fails.</div>
                  </div>
                  <select
                    value={delimiter}
                    onChange={(e) => setDelimiter(e.target.value)}
                    className={styles.selectInput}
                  >
                    <option value="comma">Comma (,)</option>
                    <option value="semicolon">Semicolon (;)</option>
                    <option value="tab">Tab (\t)</option>
                    <option value="pipe">Pipe (|)</option>
                  </select>
                </div>

                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Treat First Row as Column Headers</div>
                    <div className={styles.settingDesc}>Parse the initial line as schema header names.</div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={hasHeader}
                    onClick={() => setHasHeader(!hasHeader)}
                    className={[styles.toggle, hasHeader ? styles.toggleOn : ''].join(' ')}
                  >
                    <span className={styles.toggleThumb} />
                  </button>
                </div>

                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Automatically Drop Blank Lines</div>
                    <div className={styles.settingDesc}>Omit empty lines from dataset indexing without error.</div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={skipEmpty}
                    onClick={() => setSkipEmpty(!skipEmpty)}
                    className={[styles.toggle, skipEmpty ? styles.toggleOn : ''].join(' ')}
                  >
                    <span className={styles.toggleThumb} />
                  </button>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
                <button
                  className="btn btn-primary"
                  onClick={handleSaveSettings}
                  disabled={saving}
                  style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 20px' }}
                >
                  <Save size={16} strokeWidth={2} />
                  <span>{saving ? 'Saving...' : 'Save Settings'}</span>
                </button>
              </div>
            </div>
          )}

          {/* PRIVACY */}
          {activeTab === 'privacy' && (
            <div className={styles.sectionStack}>
              {saveMessage && (
                <div
                  className="card"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: '12px 16px',
                    borderColor: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
                    backgroundColor: saveMessage.type === 'success' ? 'rgba(34, 197, 94, 0.1)' : 'rgba(239, 68, 68, 0.1)',
                  }}
                >
                  {saveMessage.type === 'success' ? (
                    <CheckCircle2 size={18} color="var(--accent-green)" />
                  ) : (
                    <AlertCircle size={18} color="var(--accent-red)" />
                  )}
                  <span style={{ fontSize: 13, color: saveMessage.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)' }}>
                    {saveMessage.text}
                  </span>
                </div>
              )}

              <div className="card">
                <h3 className={styles.cardHeading}>Data Confidentiality & Privacy</h3>
                <p className={styles.settingDesc} style={{ marginBottom: 16 }}>
                  AutoClean operates on a <strong>local-first architecture</strong>. Full dataset rows are never
                  sent to the LLM — only statistical column profiles leave your machine.
                </p>
                <div className={styles.settingRow}>
                  <div>
                    <div className={styles.settingLabel}>Include Sample Values in AI Prompts</div>
                    <div className={styles.settingDesc}>
                      Disable to send only column stats & issue tags to Groq (hides all real cell values).
                    </div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={sendSampleValues}
                    onClick={() => setSendSampleValues(!sendSampleValues)}
                    className={[styles.toggle, sendSampleValues ? styles.toggleOn : ''].join(' ')}
                  >
                    <span className={styles.toggleThumb} />
                  </button>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
                <button
                  className="btn btn-primary"
                  onClick={handleSaveSettings}
                  disabled={saving}
                  style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 20px' }}
                >
                  <Save size={16} strokeWidth={2} />
                  <span>{saving ? 'Saving...' : 'Save Settings'}</span>
                </button>
              </div>
            </div>
          )}

          {/* ABOUT */}
          {activeTab === 'about' && (
            <div className={styles.sectionStack}>
              <div className="card">
                <h3 className={styles.cardHeading}>AutoClean Desktop Engine</h3>
                <p className={styles.settingDesc}>
                  High-performance automated data cleaning, profiling, and AI-assisted data engineering suite.
                </p>
                <hr className="divider" />
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13 }}>
                  <div><strong>Version:</strong> v0.1.0-alpha</div>
                  <div><strong>Frontend Engine:</strong> React 18 &bull; Vite 5</div>
                  <div><strong>Desktop Bridge:</strong> PyWebView 6.x</div>
                  <div><strong>Iconography:</strong> Lucide React (Clean Outline System)</div>
                  <div><strong>License:</strong> MIT Open Source</div>
                  {userDataDir && (
                    <div style={{ wordBreak: 'break-all' }}>
                      <strong>User Data & Logs:</strong> <code>{userDataDir}</code>
                    </div>
                  )}
                </div>
              </div>

              <div className="card">
                <PyWebViewTest />
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default SettingsPage

