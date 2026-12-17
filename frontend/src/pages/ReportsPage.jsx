import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  FileText,
  Download,
  Eye,
  Clock,
  FileSpreadsheet,
} from 'lucide-react'
import { useDataset } from '../context/DatasetContext'
import styles from './ReportsPage.module.css'

function parseRecordDate(item) {
  if (item.timestamp) {
    const parsed = new Date(item.timestamp)
    if (!Number.isNaN(parsed.getTime())) return parsed
  }
  if (item.date) {
    const parsed = new Date(item.date)
    if (!Number.isNaN(parsed.getTime())) return parsed
  }
  return null
}

function ReportsPage() {
  const navigate = useNavigate()
  const { historyRecords = [], cleaningResults, exportFile, loadHistoryResults } = useDataset()
  const [activeFilter, setActiveFilter] = useState('all')
  const [notice, setNotice] = useState(null)

  const handleDownloadCurrentReport = async () => {
    setNotice(null)
    try {
      const res = await exportFile('report', null, cleaningResults?.run_id || null)
      if (res?.status === 'success') {
        setNotice({ type: 'success', text: `Report saved to: ${res.saved_path}` })
        setTimeout(() => setNotice(null), 5000)
      } else if (res?.status === 'error') {
        setNotice({ type: 'error', text: res.message || 'Export failed.' })
      }
    } catch (err) {
      setNotice({ type: 'error', text: err.message })
    }
  }

  const handleDownloadArchived = async (report, exportType, fileFormat = 'csv') => {
    setNotice(null)
    try {
      const res = await exportFile(exportType, null, report.runId, fileFormat)
      if (res?.status === 'success') {
        setNotice({ type: 'success', text: `Saved to: ${res.saved_path}` })
        setTimeout(() => setNotice(null), 5000)
      } else if (res?.status === 'error') {
        setNotice({ type: 'error', text: res.message || 'Archived artifact not available for this older run.' })
      }
    } catch (err) {
      setNotice({ type: 'error', text: err.message })
    }
  }

  const handleViewDetails = async (report) => {
    setNotice(null)
    const targetId = report.runId || report.key
    if (targetId) {
      const res = await loadHistoryResults(targetId)
      if (res?.status === 'success') {
        navigate('/results')
        return
      }
    }
    setNotice({
      type: 'error',
      text: 'Could not load details for this run.',
    })
  }

  const now = new Date()
  const filteredHistory = historyRecords.filter((item) => {
    if (activeFilter === 'all') return true
    const dt = parseRecordDate(item)
    if (!dt) return false
    const diffDays = (now - dt) / (1000 * 60 * 60 * 24)
    if (activeFilter === 'this-week') return diffDays <= 7
    if (activeFilter === 'this-month') return diffDays <= 30
    return true
  })

  // Derive reports from filtered history
  const reports = filteredHistory.map((item, idx) => ({
    key: item.run_id || `${item.id}-${idx}`,
    runId: item.run_id || null,
    title: `Cleaning Audit: ${item.name}`,
    dataset: item.name,
    date: item.date || 'Recently generated',
    size: item.report_size_kb ? `${item.report_size_kb} KB` : (item.has_report ? 'Archived' : 'Legacy'),
    status: item.status || 'Verified',
    hasReport: Boolean(item.has_report),
    hasCleanedFile: Boolean(item.has_cleaned_file),
    hasResults: Boolean(item.has_results),
  }))

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div>
          <h1 className={styles.title}>Reports & Audits</h1>
          <p className={styles.subtitle}>
            Exportable compliance documentation, transformation summaries, and data quality matrices.
          </p>
        </div>

        {cleaningResults && (
          <button className="btn btn-primary" onClick={handleDownloadCurrentReport}>
            <Download size={15} strokeWidth={1.75} />
            Export Current Report
          </button>
        )}
      </header>

      {notice && (
        <div
          className="card"
          style={{
            padding: '10px 14px',
            fontSize: 13,
            color: notice.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
            borderColor: notice.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
          }}
        >
          {notice.text}
        </div>
      )}

      {/* Filter Row */}
      <div className={styles.filterRow}>
        <div className={styles.filterGroup}>
          {['all', 'this-week', 'this-month'].map((f) => (
            <button
              key={f}
              onClick={() => setActiveFilter(f)}
              className={[
                styles.filterTab,
                activeFilter === f ? styles.filterTabActive : '',
              ].join(' ')}
            >
              {f === 'all' ? 'All Reports' : f === 'this-week' ? 'This Week' : 'This Month'}
            </button>
          ))}
        </div>
        <span className={styles.countText}>{reports.length} audit records</span>
      </div>

      {/* Grid of Report Cards */}
      <div className={styles.reportsGrid}>
        {reports.length === 0 ? (
          <div className="card" style={{ gridColumn: '1 / -1', padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>
            No cleaning reports found for this filter.{' '}
            <Link to="/upload" style={{ color: 'var(--accent-purple)' }}>
              Execute a cleaning run to produce an audit report.
            </Link>
          </div>
        ) : (
          reports.map((r) => (
            <div key={r.key} className={['card', styles.reportCard].join(' ')}>
              <div className={styles.cardTop}>
                <div className={styles.iconWrap}>
                  <FileText size={20} strokeWidth={1.75} color="var(--accent-purple)" />
                </div>
                <span className="badge badge-purple">{r.size}</span>
              </div>

              <div className={styles.cardContent}>
                <h3 className={styles.reportTitle}>{r.title}</h3>
                <div className={styles.reportMeta}>
                  <div className={styles.metaRow}>
                    <FileSpreadsheet size={13} strokeWidth={1.75} color="var(--text-muted)" />
                    <span>{r.dataset}</span>
                  </div>
                  <div className={styles.metaRow}>
                    <Clock size={13} strokeWidth={1.75} color="var(--text-muted)" />
                    <span>{r.date}</span>
                  </div>
                </div>
              </div>

              <hr className="divider" />

              <div className={styles.cardFooter}>
                <button
                  className="btn btn-ghost"
                  style={{ padding: '6px 10px', fontSize: 12 }}
                  onClick={() => handleViewDetails(r)}
                  title="View run details"
                >
                  <Eye size={14} strokeWidth={1.75} />
                  Details
                </button>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {['csv', 'xlsx', 'json'].map((fmt) => (
                    <button
                      key={fmt}
                      className="btn btn-secondary"
                      style={{ padding: '6px 9px', fontSize: 12 }}
                      onClick={() => handleDownloadArchived(r, 'cleaned', fmt)}
                      disabled={!r.hasCleanedFile}
                      title={r.hasCleanedFile ? `Download cleaned dataset (.${fmt})` : 'Cleaned file not archived for this older run'}
                    >
                      <Download size={13} strokeWidth={1.75} />
                      .{fmt}
                    </button>
                  ))}
                  <button
                    className="btn btn-secondary"
                    style={{ padding: '6px 10px', fontSize: 12 }}
                    onClick={() => handleDownloadArchived(r, 'report', 'md')}
                    disabled={!r.hasReport}
                    title={r.hasReport ? 'Download this Markdown report' : 'Report not archived for this older run'}
                  >
                    <Download size={14} strokeWidth={1.75} />
                    Report
                  </button>
                </div>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  )
}

export default ReportsPage
